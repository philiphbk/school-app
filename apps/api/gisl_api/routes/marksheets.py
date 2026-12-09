"""Teacher marksheets: load, save drafts, import, submit and comment."""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from gisl_api.common import (
    audit,
    cohort,
    conflict,
    current_policy_row,
    invalid,
    pupil_summary,
    scoped,
    to_policy,
)
from gisl_api.csv_import import parse_csv
from gisl_api.db import get_db
from gisl_api.models import (
    ClassGroup,
    GradePolicyVersion,
    ImportBatch,
    Marksheet,
    Pupil,
    ReportComment,
    Score,
    Subject,
    TeacherAssignment,
    Term,
    User,
)
from gisl_api.reporting import (
    Policy,
    ScoreError,
    SubjectScore,
    fmt,
    grade_for_total,
    normalize_score,
    subject_total,
)
from gisl_api.routes.setup import term_payload
from gisl_api.security import (
    Actor,
    forbidden,
    is_class_teacher,
    now,
    require,
    teacher_can_edit,
)

router = APIRouter(tags=["marksheets"])
staff = require("admin", "coordinator", "approver", "teacher")

EDITABLE = {"draft", "returned"}


def load_marksheet(db: DbSession, actor: Actor, marksheet_id: uuid.UUID) -> Marksheet:
    sheet = scoped(db, Marksheet, marksheet_id, actor.school_id, "Marksheet")
    if actor.has("admin", "coordinator", "approver"):
        return sheet
    if teacher_can_edit(db, actor, sheet.term_id, sheet.class_group_id, sheet.subject_id):
        return sheet
    raise forbidden()


def can_edit(db: DbSession, actor: Actor, sheet: Marksheet) -> bool:
    return sheet.status in EDITABLE and teacher_can_edit(
        db, actor, sheet.term_id, sheet.class_group_id, sheet.subject_id
    )


def _scores(db: DbSession, sheet_id: uuid.UUID) -> dict[uuid.UUID, Score]:
    return {s.pupil_id: s for s in db.scalars(select(Score).where(Score.marksheet_id == sheet_id))}


def progress(db: DbSession, sheet: Marksheet, term: Term) -> dict[str, int]:
    pupils = cohort(db, term, sheet.class_group_id)
    scores = _scores(db, sheet.id)
    done = sum(1 for p in pupils if p.id in scores)
    return {"pupils": len(pupils), "completed": done, "missing": len(pupils) - done}


def sheet_summary(db: DbSession, sheet: Marksheet, actor: Actor) -> dict[str, Any]:
    term = db.get(Term, sheet.term_id)
    group = db.get(ClassGroup, sheet.class_group_id)
    subject = db.get(Subject, sheet.subject_id)
    return {
        "id": str(sheet.id),
        "term": term_payload(db, term),
        "class_group": {"id": str(group.id), "name": group.name},
        "subject": {"id": str(subject.id), "name": subject.name},
        "status": sheet.status,
        "version": sheet.version,
        "return_reason": sheet.return_reason,
        "submitted_at": sheet.submitted_at.isoformat() if sheet.submitted_at else None,
        "updated_at": sheet.updated_at.isoformat() if sheet.updated_at else None,
        "progress": progress(db, sheet, term),
        "can_edit": can_edit(db, actor, sheet),
    }


@router.get("/marksheets")
def list_marksheets(
    term_id: uuid.UUID | None = None,
    actor: Actor = Depends(staff),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    term = (
        scoped(db, Term, term_id, actor.school_id, "Term")
        if term_id
        else db.scalar(select(Term).where(Term.school_id == actor.school_id, Term.is_current.is_(True)))
    )
    if term is None:
        return {"term": None, "marksheets": []}
    query = select(Marksheet).where(Marksheet.term_id == term.id)
    if not actor.has("admin", "coordinator", "approver"):
        assignments = db.scalars(
            select(TeacherAssignment).where(
                TeacherAssignment.term_id == term.id, TeacherAssignment.user_id == actor.id
            )
        ).all()
        if not assignments:
            return {"term": term_payload(db, term), "marksheets": []}
        sheets = [
            s
            for s in db.scalars(query)
            if any(
                a.class_group_id == s.class_group_id and (a.subject_id in (None, s.subject_id))
                for a in assignments
            )
        ]
    else:
        sheets = list(db.scalars(query))
    summaries = [sheet_summary(db, s, actor) for s in sheets]
    summaries.sort(key=lambda s: (s["class_group"]["name"], s["subject"]["name"]))
    return {"term": term_payload(db, term), "marksheets": summaries}


@router.get("/marksheets/{marksheet_id}")
def get_marksheet(
    marksheet_id: uuid.UUID, actor: Actor = Depends(staff), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    sheet = load_marksheet(db, actor, marksheet_id)
    term = db.get(Term, sheet.term_id)
    policy_row = db.get(GradePolicyVersion, sheet.policy_version_id)
    policy = to_policy(policy_row)
    scores = _scores(db, sheet.id)
    rows = []
    for pupil in cohort(db, term, sheet.class_group_id):
        score = scores.get(pupil.id)
        entry = SubjectScore(score.status, score.components) if score else None
        total = subject_total(policy, entry) if entry else None
        rows.append(
            {
                "pupil": pupil_summary(pupil),
                "status": score.status if score else None,
                "components": score.components if score else {},
                "total": fmt(total),
                "grade": grade_for_total(policy, total)[0] if total is not None else None,
            }
        )
    updated_by = db.get(User, sheet.updated_by) if sheet.updated_by else None
    return {
        **sheet_summary(db, sheet, actor),
        "updated_by": updated_by.full_name if updated_by else None,
        "policy": {**policy.as_dict(), "max_total": fmt(policy.max_total), "id": str(policy_row.id)},
        "rows": rows,
    }


class ScoreRow(BaseModel):
    pupil_id: uuid.UUID
    status: str | None = None  # None clears the saved score
    components: dict[str, Any] = Field(default_factory=dict)


class SaveBody(BaseModel):
    version: int
    rows: list[ScoreRow] = Field(max_length=500)


def _apply_rows(
    db: DbSession, sheet: Marksheet, policy: Policy, pupil_ids: set[uuid.UUID], rows: list[ScoreRow]
) -> tuple[list[dict], int]:
    """Validate every row first; write only when all are valid."""
    errors = []
    prepared = []
    for row in rows:
        if row.pupil_id not in pupil_ids:
            errors.append({"pupil_id": str(row.pupil_id), "message": "This pupil isn't in the class for this term."})
            continue
        if row.status in (None, "", "missing"):
            prepared.append((row.pupil_id, None, {}))
            continue
        try:
            status, values = normalize_score(policy, row.status, row.components)
        except ScoreError as error:
            errors.append({"pupil_id": str(row.pupil_id), "message": str(error)})
            continue
        prepared.append((row.pupil_id, status, values))
    if errors:
        return errors, 0

    existing = _scores(db, sheet.id)
    changed = 0
    for pupil_id, status, values in prepared:
        current = existing.get(pupil_id)
        if status is None:
            if current is not None:
                db.delete(current)
                changed += 1
        elif current is None:
            db.add(Score(marksheet_id=sheet.id, pupil_id=pupil_id, status=status, components=values))
            changed += 1
        elif (current.status, current.components) != (status, values):
            current.status, current.components = status, values
            changed += 1
    return [], changed


def _check_version(sheet: Marksheet, version: int) -> None:
    if version != sheet.version:
        raise conflict(
            "This marksheet changed since you opened it. Review the latest saved values before applying your edits.",
            current_version=sheet.version,
        )


def _lock(db: DbSession, sheet_id: uuid.UUID) -> Marksheet:
    return db.scalar(select(Marksheet).where(Marksheet.id == sheet_id).with_for_update())


@router.put("/marksheets/{marksheet_id}/scores")
def save_scores(
    marksheet_id: uuid.UUID,
    body: SaveBody,
    actor: Actor = Depends(staff),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    sheet = load_marksheet(db, actor, marksheet_id)
    sheet = _lock(db, sheet.id)
    if not can_edit(db, actor, sheet):
        raise conflict("This marksheet can't be edited now.", status=sheet.status)
    _check_version(sheet, body.version)
    term = db.get(Term, sheet.term_id)
    policy = to_policy(db.get(GradePolicyVersion, sheet.policy_version_id))
    pupil_ids = {p.id for p in cohort(db, term, sheet.class_group_id)}
    errors, changed = _apply_rows(db, sheet, policy, pupil_ids, body.rows)
    if errors:
        raise invalid("Some scores need correcting. Nothing was saved.", errors=errors)
    if changed:
        sheet.version += 1
        sheet.updated_at = now()
        sheet.updated_by = actor.id
        audit(db, actor, actor.school_id, "marksheet.saved", "marksheet", sheet.id, changed=changed, version=sheet.version)
    db.flush()
    return {"version": sheet.version, "changed": changed, "saved_at": sheet.updated_at.isoformat()}


# Import --------------------------------------------------------------------


class ImportBody(BaseModel):
    csv: str
    file_name: str | None = Field(default=None, max_length=200)
    version: int | None = None


def _plan_import(db: DbSession, sheet: Marksheet, policy: Policy, text: str) -> list[dict]:
    rows = parse_csv(text, ["admission_number"])
    term = db.get(Term, sheet.term_id)
    pupils = {p.admission_number.lower(): p for p in cohort(db, term, sheet.class_group_id)}
    keys = {c["key"]: c for c in policy.components}
    labels = {c["label"].strip().lower().replace(" ", "_"): c["key"] for c in policy.components}
    seen: dict[str, int] = {}
    plan = []
    for line, row in rows:
        admission = row.get("admission_number", "")
        raw = {}
        for column, value in row.items():
            key = column if column in keys else labels.get(column)
            if key:
                raw[key] = value
        status = (row.get("status") or "").strip().lower()
        entry: dict[str, Any] = {
            "line": line,
            "admission_number": admission,
            "pupil_id": None,
            "name": None,
            "status": None,
            "components": raw,
            "error": None,
        }
        pupil = pupils.get(admission.lower())
        if row.get("__extra__"):
            entry["error"] = "The row has more values than the header has columns."
        elif not admission:
            entry["error"] = "Admission number is required."
        elif admission.lower() in seen:
            entry["error"] = f"Duplicate row for this pupil; first used on line {seen[admission.lower()]}."
        elif pupil is None:
            entry["error"] = "No pupil with this admission number is in the class for this term."
        if entry["error"] is None:
            seen[admission.lower()] = line
            entry["pupil_id"] = str(pupil.id)
            entry["name"] = pupil_summary(pupil)["name"]
            if status in ("absent", "abs", "exempt", "ex"):
                status = "absent" if status.startswith("ab") else "exempt"
            elif status in ("", "entered"):
                status = "entered"
            else:
                entry["error"] = "Status must be blank, absent or exempt."
            if entry["error"] is None:
                try:
                    entry["status"], entry["components"] = normalize_score(policy, status, raw)
                except ScoreError as error:
                    entry["error"] = str(error)
        plan.append(entry)
    present = {col if col in keys else labels.get(col) for _, r in rows for col in r}
    missing_columns = [c["label"] for c in policy.components if c["key"] not in present]
    if rows and missing_columns:
        raise invalid(
            "The file is missing score columns: " + ", ".join(missing_columns) + ".",
            required_columns=["admission_number"] + [c["key"] for c in policy.components] + ["status (optional)"],
        )
    return plan


def _import_summary(plan: list[dict]) -> dict[str, int]:
    return {
        "total": len(plan),
        "valid": sum(1 for p in plan if not p["error"]),
        "rejected": sum(1 for p in plan if p["error"]),
    }


@router.post("/marksheets/{marksheet_id}/import/preview")
def preview_import(
    marksheet_id: uuid.UUID, body: ImportBody, actor: Actor = Depends(staff), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    sheet = load_marksheet(db, actor, marksheet_id)
    policy = to_policy(db.get(GradePolicyVersion, sheet.policy_version_id))
    plan = _plan_import(db, sheet, policy, body.csv)
    return {"rows": plan, "summary": _import_summary(plan)}


@router.post("/marksheets/{marksheet_id}/import/apply")
def apply_import(
    marksheet_id: uuid.UUID, body: ImportBody, actor: Actor = Depends(staff), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    sheet = load_marksheet(db, actor, marksheet_id)
    sheet = _lock(db, sheet.id)
    if not can_edit(db, actor, sheet):
        raise conflict("This marksheet can't be edited now.", status=sheet.status)
    if body.version is None:
        raise invalid("Reload the marksheet and try the import again.")
    _check_version(sheet, body.version)
    policy = to_policy(db.get(GradePolicyVersion, sheet.policy_version_id))
    plan = _plan_import(db, sheet, policy, body.csv)
    valid = [
        ScoreRow(pupil_id=uuid.UUID(p["pupil_id"]), status=p["status"], components=p["components"])
        for p in plan
        if not p["error"]
    ]
    term = db.get(Term, sheet.term_id)
    pupil_ids = {p.id for p in cohort(db, term, sheet.class_group_id)}
    errors, changed = _apply_rows(db, sheet, policy, pupil_ids, valid)
    assert not errors  # rows were validated by the plan
    summary = _import_summary(plan)
    batch = ImportBatch(
        school_id=actor.school_id,
        kind="scores",
        file_name=body.file_name,
        summary={**summary, "marksheet_id": str(sheet.id), "changed": changed},
        created_by=actor.id,
    )
    db.add(batch)
    if changed:
        sheet.version += 1
        sheet.updated_at = now()
        sheet.updated_by = actor.id
    db.flush()
    audit(db, actor, actor.school_id, "marksheet.imported", "marksheet", sheet.id, batch_id=batch.id, changed=changed, **summary)
    return {"rows": plan, "summary": summary, "version": sheet.version, "changed": changed}


# Submission ----------------------------------------------------------------


class VersionBody(BaseModel):
    version: int


@router.post("/marksheets/{marksheet_id}/submit")
def submit_marksheet(
    marksheet_id: uuid.UUID, body: VersionBody, actor: Actor = Depends(staff), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    sheet = load_marksheet(db, actor, marksheet_id)
    sheet = _lock(db, sheet.id)
    if not can_edit(db, actor, sheet):
        raise conflict("This marksheet can't be submitted now.", status=sheet.status)
    _check_version(sheet, body.version)
    term = db.get(Term, sheet.term_id)
    pupils = cohort(db, term, sheet.class_group_id)
    if not pupils:
        raise invalid("There are no pupils in this class for the term.")
    scores = _scores(db, sheet.id)
    missing = [pupil_summary(p) for p in pupils if p.id not in scores]
    if missing:
        raise invalid(
            f"Enter a score or choose a status for {len(missing)} pupil{'s' if len(missing) != 1 else ''} before submitting.",
            missing=missing,
        )
    sheet.status = "submitted"
    sheet.submitted_at = now()
    sheet.submitted_by = actor.id
    sheet.version += 1
    audit(db, actor, actor.school_id, "marksheet.submitted", "marksheet", sheet.id, version=sheet.version)
    return {"status": sheet.status, "submitted_at": sheet.submitted_at.isoformat(), "version": sheet.version}


@router.post("/marksheets/{marksheet_id}/adopt-policy")
def adopt_current_policy(
    marksheet_id: uuid.UUID,
    actor: Actor = Depends(require("admin", "coordinator")),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    """Move an unapproved marksheet to the school's latest grading policy."""
    sheet = _lock(db, scoped(db, Marksheet, marksheet_id, actor.school_id, "Marksheet").id)
    if sheet.status == "approved":
        raise conflict("Approved marksheets keep the policy they were approved with.")
    latest = current_policy_row(db, actor.school_id)
    if latest.id == sheet.policy_version_id:
        return {"status": "unchanged", "version": sheet.version}
    policy = to_policy(latest)
    problems = []
    for score in db.scalars(select(Score).where(Score.marksheet_id == sheet.id)):
        try:
            normalize_score(policy, score.status, score.components)
        except ScoreError as error:
            pupil = db.get(Pupil, score.pupil_id)
            problems.append({"pupil": pupil_summary(pupil), "message": str(error)})
    if problems:
        raise invalid("Some saved scores don't fit the new policy.", errors=problems)
    sheet.policy_version_id = latest.id
    sheet.version += 1
    audit(db, actor, actor.school_id, "marksheet.policy_adopted", "marksheet", sheet.id, policy_version=latest.version)
    return {"status": "updated", "version": sheet.version}


# Comments ------------------------------------------------------------------


@router.get("/comments")
def get_comments(
    term_id: uuid.UUID,
    class_group_id: uuid.UUID,
    actor: Actor = Depends(staff),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    term = scoped(db, Term, term_id, actor.school_id, "Term")
    scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    class_teacher = is_class_teacher(db, actor, term.id, class_group_id)
    if not (class_teacher or actor.has("admin", "coordinator", "approver")):
        raise forbidden()
    pupils = cohort(db, term, class_group_id)
    comments = {
        c.pupil_id: c
        for c in db.scalars(
            select(ReportComment).where(
                ReportComment.term_id == term.id, ReportComment.pupil_id.in_([p.id for p in pupils])
            )
        )
    }
    return {
        "can_edit_class_teacher": class_teacher or actor.has("admin", "coordinator"),
        "can_edit_head": actor.has("admin", "approver"),
        "rows": [
            {
                "pupil": pupil_summary(p),
                "class_teacher_comment": comments[p.id].class_teacher_comment if p.id in comments else None,
                "head_comment": comments[p.id].head_comment if p.id in comments else None,
            }
            for p in pupils
        ],
    }


class CommentRow(BaseModel):
    pupil_id: uuid.UUID
    class_teacher_comment: str | None = Field(default=None, max_length=600)
    head_comment: str | None = Field(default=None, max_length=600)


class CommentsBody(BaseModel):
    term_id: uuid.UUID
    class_group_id: uuid.UUID
    rows: list[CommentRow] = Field(max_length=500)


@router.put("/comments")
def save_comments(body: CommentsBody, actor: Actor = Depends(staff), db: DbSession = Depends(get_db, scope="function")) -> dict:
    term = scoped(db, Term, body.term_id, actor.school_id, "Term")
    scoped(db, ClassGroup, body.class_group_id, actor.school_id, "Class")
    teacher_ok = actor.has("admin", "coordinator") or is_class_teacher(db, actor, term.id, body.class_group_id)
    head_ok = actor.has("admin", "approver")
    if not (teacher_ok or head_ok):
        raise forbidden()
    pupil_ids = {p.id for p in cohort(db, term, body.class_group_id)}
    changed = 0
    for row in body.rows:
        if row.pupil_id not in pupil_ids:
            raise invalid("A pupil isn't in this class for the term.")
        comment = db.scalar(
            select(ReportComment).where(ReportComment.term_id == term.id, ReportComment.pupil_id == row.pupil_id)
        )
        if comment is None:
            comment = ReportComment(school_id=actor.school_id, term_id=term.id, pupil_id=row.pupil_id)
            db.add(comment)
        fields = row.model_fields_set
        if "class_teacher_comment" in fields and teacher_ok:
            comment.class_teacher_comment = (row.class_teacher_comment or "").strip() or None
            changed += 1
        elif "class_teacher_comment" in fields:
            raise forbidden()
        if "head_comment" in fields and head_ok:
            comment.head_comment = (row.head_comment or "").strip() or None
            changed += 1
        elif "head_comment" in fields:
            raise forbidden()
    if changed:
        audit(db, actor, actor.school_id, "comments.saved", "class_group", body.class_group_id, term_id=term.id, changed=changed)
    return {"changed": changed}

