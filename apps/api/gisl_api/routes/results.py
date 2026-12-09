"""Review, approval, release and correction of class reports.

Approval freezes one immutable report per pupil (ReportRelease +
PublishedPupilReport). Guardians only ever read published snapshots.
A correction produces a new revision that supersedes the old one when it
is published; earlier revisions stay readable by staff.
"""
from __future__ import annotations

import csv
import io
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from gisl_api import mailer, outbox, pdf, school_profile
from gisl_api.common import (
    audit,
    cohort,
    conflict,
    invalid,
    pupil_name,
    pupil_summary,
    scoped,
    to_policy,
)
from gisl_api.db import get_db
from gisl_api.models import (
    AcademicYear,
    ClassGroup,
    Enrollment,
    GradePolicyVersion,
    GuardianPupilLink,
    Marksheet,
    PublishedPupilReport,
    Pupil,
    ReportAcknowledgment,
    ReportComment,
    ReportRelease,
    School,
    SchoolMembership,
    Score,
    Subject,
    Term,
    User,
)
from gisl_api.reporting import TEMPLATE_VERSION, SubjectScore, class_reports, cumulative
from gisl_api.routes.attendance import attendance_for
from gisl_api.routes.setup import term_payload
from gisl_api.security import Actor, forbidden, is_class_teacher, not_found, now, require

router = APIRouter(tags=["results"])
reviewers = require("admin", "coordinator", "approver")
approvers = require("admin", "approver")


# Building reports ----------------------------------------------------------


def class_marksheets(db: DbSession, term: Term, class_group_id: uuid.UUID) -> list[Marksheet]:
    return list(
        db.scalars(
            select(Marksheet)
            .join(Subject, Subject.id == Marksheet.subject_id)
            .where(Marksheet.term_id == term.id, Marksheet.class_group_id == class_group_id)
            .order_by(Subject.display_order, Subject.name)
        )
    )


def earlier_terms(db: DbSession, term: Term, pupil_id: uuid.UUID) -> list[dict[str, Any]]:
    """Published subject totals from earlier terms of the same year (Term 3 only)."""
    if term.number != 3:
        return []
    found = []
    for earlier in db.scalars(
        select(Term).where(Term.academic_year_id == term.academic_year_id, Term.number < term.number)
    ):
        payload = db.scalar(
            select(PublishedPupilReport.payload)
            .join(ReportRelease, ReportRelease.id == PublishedPupilReport.release_id)
            .where(
                ReportRelease.term_id == earlier.id,
                ReportRelease.status == "published",
                PublishedPupilReport.pupil_id == pupil_id,
            )
        )
        found.append(
            {
                "term": earlier.name,
                "number": earlier.number,
                "subjects": {s["subject_id"]: s["total"] for s in payload["subjects"]} if payload else {},
            }
        )
    return found


def build_reports(
    db: DbSession, term: Term, group: ClassGroup, sheets: list[Marksheet], policy_row: GradePolicyVersion
) -> tuple[list[Pupil], dict[uuid.UUID, dict[str, Any]]]:
    """Compute every pupil's report for the class from the saved scores."""
    policy = to_policy(policy_row)
    pupils = cohort(db, term, group.id)
    subjects = []
    scores: dict[tuple, SubjectScore] = {}
    for sheet in sheets:
        subject = db.get(Subject, sheet.subject_id)
        subjects.append({"id": subject.id, "name": subject.name})
        for score in db.scalars(select(Score).where(Score.marksheet_id == sheet.id)):
            scores[(score.pupil_id, subject.id)] = SubjectScore(score.status, score.components)
    computed = class_reports(policy, subjects, [{"id": p.id} for p in pupils], scores)

    school = db.get(School, term.school_id)
    year = db.get(AcademicYear, term.academic_year_id)
    comments = {
        c.pupil_id: c
        for c in db.scalars(select(ReportComment).where(ReportComment.term_id == term.id))
    }
    attendance = attendance_for(db, term, group.id)
    reports = {}
    for pupil in pupils:
        academic = computed[pupil.id]
        comment = comments.get(pupil.id)
        reports[pupil.id] = {
            "template_version": TEMPLATE_VERSION,
            "school": school_profile.profile(school),
            "term": {
                "id": str(term.id),
                "name": term.name,
                "number": term.number,
                "academic_year": year.name,
                "next_term_begins": term.next_term_begins.isoformat() if term.next_term_begins else None,
            },
            "attendance": attendance.get(pupil.id),
            "class_group": {"id": str(group.id), "name": group.name},
            "pupil": {
                "id": str(pupil.id),
                "admission_number": pupil.admission_number,
                "name": pupil_name(pupil),
            },
            "policy": policy.as_dict(),
            "subjects": academic["subjects"],
            "summary": academic["summary"],
            "cumulative": cumulative(policy, academic, earlier_terms(db, term, pupil.id)),
            "comments": {
                "class_teacher": comment.class_teacher_comment if comment else None,
                "head": comment.head_comment if comment else None,
            },
        }
    return pupils, reports


def readiness(
    db: DbSession, term: Term, group: ClassGroup, sheets: list[Marksheet]
) -> list[dict[str, Any]]:
    """Reasons the class can't be approved yet. Empty means ready."""
    blockers = []
    if not sheets:
        blockers.append({"kind": "no_marksheets", "message": "No subjects have been set up for this class."})
        return blockers
    pupils = cohort(db, term, group.id)
    if not pupils:
        blockers.append({"kind": "no_pupils", "message": "No pupils are enrolled in this class for the term."})
    pupil_ids = {p.id for p in pupils}
    for sheet in sheets:
        subject = db.get(Subject, sheet.subject_id).name
        if sheet.status in ("draft", "returned"):
            blockers.append(
                {
                    "kind": "not_submitted",
                    "marksheet_id": str(sheet.id),
                    "subject": subject,
                    "message": f"{subject} hasn't been submitted"
                    + (" (returned for correction)." if sheet.status == "returned" else "."),
                }
            )
        scored = set(db.scalars(select(Score.pupil_id).where(Score.marksheet_id == sheet.id)))
        missing = pupil_ids - scored
        if missing:
            blockers.append(
                {
                    "kind": "missing_scores",
                    "marksheet_id": str(sheet.id),
                    "subject": subject,
                    "message": f"{subject} has no entry for {len(missing)} pupil{'s' if len(missing) != 1 else ''}.",
                }
            )
    if len({s.policy_version_id for s in sheets}) > 1:
        blockers.append(
            {
                "kind": "mixed_policy",
                "message": "Subjects use different grading policy versions. Move them to the current policy in setup.",
            }
        )
    return blockers


def release_payload(db: DbSession, release: ReportRelease) -> dict[str, Any]:
    approver = db.get(User, release.approved_by)
    publisher = db.get(User, release.published_by) if release.published_by else None
    count = db.scalar(
        select(func.count()).select_from(PublishedPupilReport).where(PublishedPupilReport.release_id == release.id)
    )
    return {
        "id": str(release.id),
        "revision": release.revision,
        "status": release.status,
        "report_count": count,
        "approved_by": approver.full_name if approver else None,
        "approved_at": release.approved_at.isoformat(),
        "published_by": publisher.full_name if publisher else None,
        "published_at": release.published_at.isoformat() if release.published_at else None,
        "correction_reason": release.correction_reason,
        "supersedes_id": str(release.supersedes_id) if release.supersedes_id else None,
        "template_version": release.template_version,
    }


def releases_for(db: DbSession, term_id: uuid.UUID, class_group_id: uuid.UUID) -> list[ReportRelease]:
    return list(
        db.scalars(
            select(ReportRelease)
            .where(ReportRelease.term_id == term_id, ReportRelease.class_group_id == class_group_id)
            .order_by(ReportRelease.revision.desc())
        )
    )


# Overview and review -------------------------------------------------------


@router.get("/results")
def results_overview(
    term_id: uuid.UUID | None = None, actor: Actor = Depends(reviewers), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    term = (
        scoped(db, Term, term_id, actor.school_id, "Term")
        if term_id
        else db.scalar(select(Term).where(Term.school_id == actor.school_id, Term.is_current.is_(True)))
    )
    if term is None:
        return {"term": None, "classes": []}
    classes = db.scalars(
        select(ClassGroup)
        .where(ClassGroup.school_id == actor.school_id, ClassGroup.is_active.is_(True))
        .order_by(ClassGroup.level_order, ClassGroup.name)
    ).all()
    rows = []
    for group in classes:
        sheets = class_marksheets(db, term, group.id)
        counts = {s: 0 for s in ("draft", "submitted", "returned", "approved")}
        for sheet in sheets:
            counts[sheet.status] += 1
        releases = releases_for(db, term.id, group.id)
        pending = next((r for r in releases if r.status == "approved"), None)
        published = next((r for r in releases if r.status == "published"), None)
        blockers = readiness(db, term, group, sheets)
        if pending:
            next_action, stage = "Confirm release to guardians", "approved"
        elif not sheets:
            next_action, stage = "Set up subjects", "setup"
        elif counts["draft"] or counts["returned"]:
            next_action, stage = "Waiting for teachers", "entry"
        elif counts["submitted"]:
            next_action, stage = ("Review and approve", "review") if not blockers else ("Resolve blockers", "review")
        elif published:
            next_action, stage = "Released", "published"
        else:
            next_action, stage = "Review and approve", "review"
        rows.append(
            {
                "class_group": {"id": str(group.id), "name": group.name},
                "pupil_count": len(cohort(db, term, group.id)),
                "marksheets": counts,
                "subject_count": len(sheets),
                "stage": stage,
                "next_action": next_action,
                "blocker_count": len(blockers),
                "pending_release": release_payload(db, pending) if pending else None,
                "published_release": release_payload(db, published) if published else None,
            }
        )
    return {"term": term_payload(db, term), "classes": rows}


@router.get("/results/{class_group_id}/review")
def review_class(
    class_group_id: uuid.UUID,
    term_id: uuid.UUID,
    actor: Actor = Depends(reviewers),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    term = scoped(db, Term, term_id, actor.school_id, "Term")
    group = scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    sheets = class_marksheets(db, term, group.id)
    blockers = readiness(db, term, group, sheets)
    reports: dict = {}
    pupils: list[Pupil] = []
    if sheets:
        policy_row = db.get(GradePolicyVersion, sheets[0].policy_version_id)
        pupils, reports = build_reports(db, term, group, sheets, policy_row)
    releases = releases_for(db, term.id, group.id)
    published = next((r for r in releases if r.status == "published"), None)
    return {
        "term": term_payload(db, term),
        "class_group": {"id": str(group.id), "name": group.name},
        "blockers": blockers,
        "can_approve": actor.has("admin", "approver")
        and not blockers
        and any(s.status == "submitted" for s in sheets)
        and not any(r.status == "approved" for r in releases),
        "needs_correction_reason": published is not None,
        "marksheets": [
            {
                "id": str(s.id),
                "subject": db.get(Subject, s.subject_id).name,
                "status": s.status,
                "return_reason": s.return_reason,
                "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
            }
            for s in sheets
        ],
        "broadsheet": [
            {"pupil": pupil_summary(p), "subjects": reports[p.id]["subjects"], "summary": reports[p.id]["summary"]}
            for p in pupils
        ],
        "releases": [release_payload(db, r) for r in releases],
    }


class ReturnBody(BaseModel):
    reason: str = Field(min_length=3, max_length=1000)


@router.post("/marksheets/{marksheet_id}/return")
def return_marksheet(
    marksheet_id: uuid.UUID, body: ReturnBody, actor: Actor = Depends(approvers), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    sheet = scoped(db, Marksheet, marksheet_id, actor.school_id, "Marksheet")
    sheet = db.scalar(select(Marksheet).where(Marksheet.id == sheet.id).with_for_update())
    if sheet.status != "submitted":
        raise conflict("Only submitted marksheets can be returned. Use a correction for released reports.")
    sheet.status = "returned"
    sheet.return_reason = body.reason.strip()
    sheet.version += 1
    audit(db, actor, actor.school_id, "marksheet.returned", "marksheet", sheet.id, reason=sheet.return_reason)
    return {"status": sheet.status}


# Approval ------------------------------------------------------------------


class ApproveBody(BaseModel):
    term_id: uuid.UUID
    correction_reason: str | None = Field(default=None, max_length=1000)


@router.post("/results/{class_group_id}/approve", status_code=201)
def approve_class(
    class_group_id: uuid.UUID, body: ApproveBody, actor: Actor = Depends(approvers), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    term = scoped(db, Term, body.term_id, actor.school_id, "Term")
    group = scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    # Lock the class's marksheets so approvals for one class and term run one at a time.
    db.scalars(
        select(Marksheet.id)
        .where(Marksheet.term_id == term.id, Marksheet.class_group_id == group.id)
        .with_for_update()
    ).all()
    sheets = class_marksheets(db, term, group.id)
    blockers = readiness(db, term, group, sheets)
    if blockers:
        raise invalid("Resolve the blockers before approving.", blockers=blockers)
    if not any(s.status == "submitted" for s in sheets):
        raise conflict("There are no submitted changes to approve.")
    releases = releases_for(db, term.id, group.id)
    if any(r.status == "approved" for r in releases):
        raise conflict("An approved set is already waiting for release. Release or withdraw it first.")
    published = next((r for r in releases if r.status == "published"), None)
    reason = (body.correction_reason or "").strip() or None
    if published and not reason:
        raise invalid("Give a reason for the correction. Guardians' current reports will be replaced when you release it.")

    policy_row = db.get(GradePolicyVersion, sheets[0].policy_version_id)
    pupils, reports = build_reports(db, term, group, sheets, policy_row)
    release = ReportRelease(
        school_id=actor.school_id,
        term_id=term.id,
        class_group_id=group.id,
        revision=(releases[0].revision + 1) if releases else 1,
        status="approved",
        policy_version_id=policy_row.id,
        template_version=TEMPLATE_VERSION,
        approved_by=actor.id,
        approved_at=now(),
        supersedes_id=published.id if published else None,
        correction_reason=reason,
    )
    db.add(release)
    db.flush()
    for pupil in pupils:
        db.add(PublishedPupilReport(release_id=release.id, pupil_id=pupil.id, payload=reports[pupil.id]))
    for sheet in sheets:
        if sheet.status == "submitted":
            sheet.status = "approved"
            sheet.return_reason = None
            sheet.version += 1
    audit(
        db,
        actor,
        actor.school_id,
        "reports.approved",
        "report_release",
        release.id,
        class_group=group.name,
        term_id=term.id,
        revision=release.revision,
        reports=len(pupils),
        correction_reason=reason,
    )
    db.flush()
    return release_payload(db, release)


def _guardian_coverage(db: DbSession, pupil_ids: list[uuid.UUID]) -> tuple[int, list[dict]]:
    linked = set(
        db.scalars(
            select(GuardianPupilLink.pupil_id).where(
                GuardianPupilLink.pupil_id.in_(pupil_ids), GuardianPupilLink.revoked_at.is_(None)
            )
        )
    )
    unlinked = [pupil_summary(db.get(Pupil, pid)) for pid in pupil_ids if pid not in linked]
    return len(linked), unlinked


@router.get("/releases/{release_id}")
def get_release(release_id: uuid.UUID, actor: Actor = Depends(reviewers), db: DbSession = Depends(get_db, scope="function")) -> dict:
    release = scoped(db, ReportRelease, release_id, actor.school_id, "Release")
    pupil_ids = list(
        db.scalars(select(PublishedPupilReport.pupil_id).where(PublishedPupilReport.release_id == release.id))
    )
    with_guardian, unlinked = _guardian_coverage(db, pupil_ids)
    term = db.get(Term, release.term_id)
    group = db.get(ClassGroup, release.class_group_id)
    return {
        **release_payload(db, release),
        "term": term_payload(db, term),
        "class_group": {"id": str(group.id), "name": group.name},
        "pupils_with_guardian": with_guardian,
        "pupils_needing_print": unlinked,
    }


class PublishBody(BaseModel):
    expected_reports: int


@router.post("/releases/{release_id}/publish")
def publish_release(
    release_id: uuid.UUID, body: PublishBody, actor: Actor = Depends(approvers), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    release = scoped(db, ReportRelease, release_id, actor.school_id, "Release")
    release = db.scalar(select(ReportRelease).where(ReportRelease.id == release.id).with_for_update())
    if release.status != "approved":
        raise conflict("Only an approved set that hasn't been released can be released.")
    pupil_ids = list(
        db.scalars(select(PublishedPupilReport.pupil_id).where(PublishedPupilReport.release_id == release.id))
    )
    if body.expected_reports != len(pupil_ids):
        raise conflict("The number of reports changed. Review the release again.", report_count=len(pupil_ids))
    previous = db.scalar(
        select(ReportRelease)
        .where(
            ReportRelease.term_id == release.term_id,
            ReportRelease.class_group_id == release.class_group_id,
            ReportRelease.status == "published",
        )
        .with_for_update()
    )
    if previous:
        previous.status = "superseded"
        db.flush()
    release.status = "published"
    release.published_at = now()
    release.published_by = actor.id
    with_guardian, unlinked = _guardian_coverage(db, pupil_ids)
    emailed = _notify_guardians(db, release, pupil_ids, correction=previous is not None)
    audit(
        db,
        actor,
        actor.school_id,
        "reports.published",
        "report_release",
        release.id,
        revision=release.revision,
        reports=len(pupil_ids),
        superseded=previous.id if previous else None,
        guardians_emailed=emailed,
    )
    return {
        **release_payload(db, release),
        "pupils_with_guardian": with_guardian,
        "pupils_needing_print": unlinked,
        "guardians_emailed": emailed,
    }


def _notify_guardians(db: DbSession, release: ReportRelease, pupil_ids: list[uuid.UUID], correction: bool) -> int:
    """Queue one email per verified guardian link. Emails carry no marks."""
    if not mailer.enabled() or not pupil_ids:
        return 0
    term = db.get(Term, release.term_id)
    school = db.get(School, release.school_id)
    rows = db.execute(
        select(User, Pupil)
        .join(GuardianPupilLink, GuardianPupilLink.user_id == User.id)
        .join(Pupil, Pupil.id == GuardianPupilLink.pupil_id)
        .join(
            SchoolMembership,
            (SchoolMembership.user_id == User.id)
            & (SchoolMembership.school_id == release.school_id)
            & (SchoolMembership.role == "guardian")
            & SchoolMembership.revoked_at.is_(None),
        )
        .where(
            GuardianPupilLink.pupil_id.in_(pupil_ids),
            GuardianPupilLink.school_id == release.school_id,
            GuardianPupilLink.revoked_at.is_(None),
            User.is_active.is_(True),
        )
    ).all()
    for user, pupil in rows:
        outbox.enqueue(
            db,
            school_id=release.school_id,
            kind="report_released",
            to=user.email,
            draft=outbox.report_released_draft(
                school=school.name, full_name=user.full_name, child=pupil.first_name, term=term.name, correction=correction
            ),
            related_type="report_release",
            related_id=release.id,
        )
    return len(rows)


@router.post("/releases/{release_id}/withdraw")
def withdraw_release(
    release_id: uuid.UUID, body: ReturnBody, actor: Actor = Depends(approvers), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    """Cancel an approved set before release; its marksheets go back to review."""
    release = scoped(db, ReportRelease, release_id, actor.school_id, "Release")
    if release.status != "approved":
        raise conflict("Only an approved set that hasn't been released can be withdrawn.")
    release.status = "withdrawn"
    for sheet in db.scalars(
        select(Marksheet).where(
            Marksheet.term_id == release.term_id,
            Marksheet.class_group_id == release.class_group_id,
            Marksheet.status == "approved",
        )
    ):
        sheet.status = "submitted"
        sheet.version += 1
    audit(db, actor, actor.school_id, "reports.withdrawn", "report_release", release.id, reason=body.reason.strip())
    return release_payload(db, release)


class CorrectionBody(BaseModel):
    term_id: uuid.UUID
    marksheet_ids: list[uuid.UUID] = Field(min_length=1)
    reason: str = Field(min_length=3, max_length=1000)


@router.post("/results/{class_group_id}/corrections")
def open_correction(
    class_group_id: uuid.UUID, body: CorrectionBody, actor: Actor = Depends(approvers), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    term = scoped(db, Term, body.term_id, actor.school_id, "Term")
    group = scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    releases = releases_for(db, term.id, group.id)
    if not any(r.status == "published" for r in releases):
        raise conflict("Corrections apply to released reports. Return the marksheet instead.")
    if any(r.status == "approved" for r in releases):
        raise conflict("An approved set is waiting for release. Release or withdraw it first.")
    reopened = []
    for marksheet_id in body.marksheet_ids:
        sheet = scoped(db, Marksheet, marksheet_id, actor.school_id, "Marksheet")
        if sheet.term_id != term.id or sheet.class_group_id != group.id:
            raise invalid("Choose marksheets from this class and term.")
        if sheet.status != "approved":
            raise conflict("Only approved marksheets can be reopened for correction.")
        sheet.status = "returned"
        sheet.return_reason = body.reason.strip()
        sheet.version += 1
        reopened.append(str(sheet.id))
    audit(db, actor, actor.school_id, "correction.opened", "class_group", group.id, term_id=term.id, marksheets=reopened, reason=body.reason.strip())
    return {"reopened": reopened}


# Report views for staff ----------------------------------------------------


def _staff_can_view_class(db: DbSession, actor: Actor, term_id: uuid.UUID, class_group_id: uuid.UUID) -> bool:
    return actor.has("admin", "coordinator", "approver") or is_class_teacher(db, actor, term_id, class_group_id)


@router.get("/reports/preview")
def preview_report(
    term_id: uuid.UUID,
    pupil_id: uuid.UUID,
    actor: Actor = Depends(require("admin", "coordinator", "approver", "teacher")),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    """Live, unpublished report computed from the current saved marks."""
    term = scoped(db, Term, term_id, actor.school_id, "Term")
    pupil = scoped(db, Pupil, pupil_id, actor.school_id, "Pupil")
    enrollment = db.scalar(
        select(Enrollment).where(Enrollment.pupil_id == pupil.id, Enrollment.academic_year_id == term.academic_year_id)
    )
    if enrollment is None:
        raise invalid("The pupil isn't enrolled for this term.")
    if not _staff_can_view_class(db, actor, term.id, enrollment.class_group_id):
        raise forbidden()
    group = db.get(ClassGroup, enrollment.class_group_id)
    sheets = class_marksheets(db, term, group.id)
    if not sheets:
        raise invalid("No subjects have been set up for this class.")
    policy_row = db.get(GradePolicyVersion, sheets[0].policy_version_id)
    _, reports = build_reports(db, term, group, sheets, policy_row)
    if pupil.id not in reports:
        raise invalid("The pupil isn't active in this class for the term.")
    return {"preview": True, "report": reports[pupil.id], "release": None}


@router.get("/releases/{release_id}/reports")
def release_reports(
    release_id: uuid.UUID,
    actor: Actor = Depends(require("admin", "coordinator", "approver", "teacher")),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    release = scoped(db, ReportRelease, release_id, actor.school_id, "Release")
    if not _staff_can_view_class(db, actor, release.term_id, release.class_group_id):
        raise forbidden()
    rows = db.scalars(
        select(PublishedPupilReport).where(PublishedPupilReport.release_id == release.id)
    ).all()
    rows = sorted(rows, key=lambda r: r.payload["pupil"]["name"])
    return {
        "release": release_payload(db, release),
        "reports": [{"id": str(r.id), "report": r.payload} for r in rows],
    }


@router.get("/releases/{release_id}/export.csv")
def export_release(
    release_id: uuid.UUID, actor: Actor = Depends(reviewers), db: DbSession = Depends(get_db, scope="function")
) -> Response:
    release = scoped(db, ReportRelease, release_id, actor.school_id, "Release")
    rows = sorted(
        db.scalars(select(PublishedPupilReport).where(PublishedPupilReport.release_id == release.id)),
        key=lambda r: r.payload["pupil"]["name"],
    )
    out = io.StringIO()
    writer = csv.writer(out)
    subjects = [s["subject"] for s in rows[0].payload["subjects"]] if rows else []
    writer.writerow(
        ["admission_number", "name"]
        + [f"{s} total" for s in subjects]
        + [f"{s} grade" for s in subjects]
        + ["total", "average", "grade", "position", "cohort_size"]
    )
    for row in rows:
        p = row.payload
        writer.writerow(
            [p["pupil"]["admission_number"], p["pupil"]["name"]]
            + [s["total"] if s["total"] is not None else s["status"].upper() for s in p["subjects"]]
            + [s["grade"] or "" for s in p["subjects"]]
            + [p["summary"][k] or "" for k in ("total", "average", "grade", "position")]
            + [p["summary"]["cohort_size"]]
        )
    audit(db, actor, actor.school_id, "reports.exported", "report_release", release.id)
    group = db.get(ClassGroup, release.class_group_id).name.replace(" ", "-")
    return Response(
        out.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{group}-r{release.revision}.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/pupils/{pupil_id}/history")
def pupil_history(pupil_id: uuid.UUID, actor: Actor = Depends(reviewers), db: DbSession = Depends(get_db, scope="function")) -> dict:
    """Every report revision ever approved for the pupil, newest first."""
    pupil = scoped(db, Pupil, pupil_id, actor.school_id, "Pupil")
    rows = db.execute(
        select(PublishedPupilReport, ReportRelease)
        .join(ReportRelease, ReportRelease.id == PublishedPupilReport.release_id)
        .where(PublishedPupilReport.pupil_id == pupil.id)
        .order_by(ReportRelease.approved_at.desc())
    ).all()
    enrollments = db.execute(
        select(AcademicYear.name, ClassGroup.name, Enrollment.status)
        .join(AcademicYear, AcademicYear.id == Enrollment.academic_year_id)
        .join(ClassGroup, ClassGroup.id == Enrollment.class_group_id)
        .where(Enrollment.pupil_id == pupil.id)
        .order_by(AcademicYear.starts_on.desc())
    ).all()
    history = []
    for report, release in rows:
        acks = db.scalar(
            select(func.count()).select_from(ReportAcknowledgment).where(ReportAcknowledgment.pupil_report_id == report.id)
        )
        history.append(
            {
                "report_id": str(report.id),
                "term": report.payload["term"],
                "class_group": report.payload["class_group"],
                "summary": report.payload["summary"],
                "release": release_payload(db, release),
                "acknowledgments": acks,
            }
        )
    return {
        "pupil": pupil_summary(pupil),
        "enrollments": [{"year": y, "class_group": c, "status": s} for y, c, s in enrollments],
        "reports": history,
    }


@router.get("/pupil-reports/{report_id}")
def staff_pupil_report(
    report_id: uuid.UUID, actor: Actor = Depends(reviewers), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    report = db.get(PublishedPupilReport, report_id)
    release = db.get(ReportRelease, report.release_id) if report else None
    if report is None or release.school_id != actor.school_id:
        raise not_found("Report")
    return {"preview": False, "report": report.payload, "release": release_payload(db, release)}


def _meta(release: ReportRelease) -> pdf.ReportMeta:
    return pdf.ReportMeta(status=release.status, revision=release.revision, issued_at=release.published_at)


@router.get("/pupil-reports/{report_id}/pdf")
def staff_pupil_report_pdf(
    report_id: uuid.UUID, actor: Actor = Depends(reviewers), db: DbSession = Depends(get_db, scope="function")
) -> Response:
    report = db.get(PublishedPupilReport, report_id)
    release = db.get(ReportRelease, report.release_id) if report else None
    if report is None or release.school_id != actor.school_id:
        raise not_found("Report")
    p = report.payload
    content = pdf.render(
        [(p, _meta(release))], school_profile.logo_bytes(db, actor.school_id), f"{p['pupil']['name']} report"
    )
    name = pdf.filename(p["pupil"]["name"], p["term"]["name"], p["term"]["academic_year"], f"v{release.revision}")
    return Response(content, media_type="application/pdf", headers=pdf.pdf_response_headers(name))


@router.get("/releases/{release_id}/pdf")
def release_pdf(
    release_id: uuid.UUID,
    actor: Actor = Depends(require("admin", "coordinator", "approver", "teacher")),
    db: DbSession = Depends(get_db, scope="function"),
) -> Response:
    """Every report in a release as one printable PDF, a page per pupil."""
    release = scoped(db, ReportRelease, release_id, actor.school_id, "Release")
    if not _staff_can_view_class(db, actor, release.term_id, release.class_group_id):
        raise forbidden()
    rows = sorted(
        db.scalars(select(PublishedPupilReport).where(PublishedPupilReport.release_id == release.id)),
        key=lambda r: r.payload["pupil"]["name"],
    )
    group = db.get(ClassGroup, release.class_group_id)
    term = db.get(Term, release.term_id)
    year = db.get(AcademicYear, term.academic_year_id)
    content = pdf.render(
        [(r.payload, _meta(release)) for r in rows],
        school_profile.logo_bytes(db, actor.school_id),
        f"{group.name} reports, {term.name} {year.name}",
    )
    audit(db, actor, actor.school_id, "reports.pdf_exported", "report_release", release.id, reports=len(rows))
    name = pdf.filename(group.name, term.name, year.name, f"v{release.revision}")
    return Response(content, media_type="application/pdf", headers=pdf.pdf_response_headers(name))
