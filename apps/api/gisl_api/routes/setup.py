"""Term, roster, staff and policy setup for admins and results coordinators."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from gisl_api import mailer, outbox
from gisl_api.common import (
    audit,
    cohort,
    conflict,
    current_policy_row,
    invalid,
    pupil_summary,
    scoped,
)
from gisl_api.csv_import import parse_csv
from gisl_api.db import get_db
from gisl_api.models import (
    ROLES,
    AcademicYear,
    ClassGroup,
    Enrollment,
    GradePolicyVersion,
    ImportBatch,
    Invitation,
    Marksheet,
    OutboxMessage,
    Pupil,
    SchoolMembership,
    Subject,
    TeacherAssignment,
    Term,
    User,
)
from gisl_api.reporting import validate_policy
from gisl_api.routes.auth import create_invitation, invitation_payload, resend_invitation
from gisl_api.security import Actor, forbidden, now, require, revoke_user_sessions

router = APIRouter(tags=["setup"])
setup_actor = require("admin", "coordinator")


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def current_term(db: DbSession, school_id: uuid.UUID) -> Term | None:
    return db.scalar(select(Term).where(Term.school_id == school_id, Term.is_current.is_(True)))


def term_payload(db: DbSession, term: Term) -> dict[str, Any]:
    year = db.get(AcademicYear, term.academic_year_id)
    return {
        "id": str(term.id),
        "name": term.name,
        "number": term.number,
        "is_current": term.is_current,
        "academic_year_id": str(year.id),
        "academic_year": year.name,
        "label": f"{term.name}, {year.name}",
        "starts_on": _iso(term.starts_on),
        "ends_on": _iso(term.ends_on),
        "next_term_begins": _iso(term.next_term_begins),
    }


# Overview ------------------------------------------------------------------


@router.get("/terms")
def list_terms(
    actor: Actor = Depends(require("admin", "coordinator", "approver", "teacher", "bursar")),
    db: DbSession = Depends(get_db, scope="function"),
) -> list[dict]:
    terms = db.scalars(
        select(Term)
        .join(AcademicYear, AcademicYear.id == Term.academic_year_id)
        .where(Term.school_id == actor.school_id)
        .order_by(AcademicYear.starts_on.desc(), Term.number.desc())
    )
    return [term_payload(db, t) for t in terms]


@router.get("/setup")
def setup_overview(actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    sid = actor.school_id
    years = db.scalars(
        select(AcademicYear).where(AcademicYear.school_id == sid).order_by(AcademicYear.starts_on)
    ).all()
    terms = db.scalars(select(Term).where(Term.school_id == sid)).all()
    classes = db.scalars(
        select(ClassGroup).where(ClassGroup.school_id == sid).order_by(ClassGroup.level_order, ClassGroup.name)
    ).all()
    subjects = db.scalars(
        select(Subject).where(Subject.school_id == sid).order_by(Subject.display_order, Subject.name)
    ).all()
    staff_rows = db.execute(
        select(User, SchoolMembership.role, SchoolMembership.id)
        .join(SchoolMembership, SchoolMembership.user_id == User.id)
        .where(
            SchoolMembership.school_id == sid,
            SchoolMembership.revoked_at.is_(None),
            SchoolMembership.role != "guardian",
        )
        .order_by(User.full_name)
    ).all()
    staff: dict[uuid.UUID, dict] = {}
    for user, role, membership_id in staff_rows:
        entry = staff.setdefault(
            user.id,
            {"id": str(user.id), "full_name": user.full_name, "email": user.email, "roles": []},
        )
        entry["roles"].append({"role": role, "membership_id": str(membership_id)})

    invitations = db.scalars(
        select(Invitation).where(
            Invitation.school_id == sid,
            Invitation.role != "guardian",
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
            Invitation.expires_at > now(),
        )
    ).all()
    deliveries = outbox.latest_for(db, [i.id for i in invitations])

    term = current_term(db, sid)
    assignments = []
    marksheets = []
    if term:
        for a, user in db.execute(
            select(TeacherAssignment, User)
            .join(User, User.id == TeacherAssignment.user_id)
            .where(TeacherAssignment.term_id == term.id)
        ).all():
            assignments.append(
                {
                    "id": str(a.id),
                    "class_group_id": str(a.class_group_id),
                    "subject_id": str(a.subject_id) if a.subject_id else None,
                    "user_id": str(a.user_id),
                    "teacher": user.full_name,
                    "is_class_teacher": a.is_class_teacher,
                }
            )
        for m in db.scalars(select(Marksheet).where(Marksheet.term_id == term.id)):
            marksheets.append(
                {"id": str(m.id), "class_group_id": str(m.class_group_id), "subject_id": str(m.subject_id), "status": m.status}
            )

    enrolled = dict(
        db.execute(
            select(Enrollment.class_group_id, func.count())
            .where(
                Enrollment.school_id == sid,
                Enrollment.status == "active",
                Enrollment.academic_year_id == (term.academic_year_id if term else None),
            )
            .group_by(Enrollment.class_group_id)
        ).all()
    )

    return {
        "years": [
            {
                "id": str(y.id),
                "name": y.name,
                "starts_on": _iso(y.starts_on),
                "ends_on": _iso(y.ends_on),
                "terms": sorted(
                    (term_payload(db, t) for t in terms if t.academic_year_id == y.id),
                    key=lambda t: t["number"],
                ),
            }
            for y in years
        ],
        "current_term": term_payload(db, term) if term else None,
        "classes": [
            {
                "id": str(c.id),
                "name": c.name,
                "level_order": c.level_order,
                "is_active": c.is_active,
                "pupil_count": enrolled.get(c.id, 0),
            }
            for c in classes
        ],
        "subjects": [
            {"id": str(s.id), "name": s.name, "display_order": s.display_order} for s in subjects
        ],
        "staff": list(staff.values()),
        "pending_invitations": [
            {
                "id": str(i.id),
                "email": i.email,
                "full_name": i.full_name,
                "role": i.role,
                "expires_at": i.expires_at.isoformat(),
                "delivery": outbox.delivery_summary(deliveries.get(i.id)),
            }
            for i in invitations
        ],
        "email_enabled": mailer.enabled(),
        "assignments": assignments,
        "marksheets": marksheets,
    }


# Years and terms -----------------------------------------------------------


class YearBody(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    starts_on: date
    ends_on: date


@router.post("/years", status_code=201)
def create_year(body: YearBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    if body.starts_on >= body.ends_on:
        raise invalid("The academic year must end after it starts.")
    if db.scalar(
        select(AcademicYear.id).where(AcademicYear.school_id == actor.school_id, AcademicYear.name == body.name.strip())
    ):
        raise conflict(f"{body.name} already exists.")
    year = AcademicYear(school_id=actor.school_id, name=body.name.strip(), starts_on=body.starts_on, ends_on=body.ends_on)
    db.add(year)
    db.flush()
    audit(db, actor, actor.school_id, "year.created", "academic_year", year.id, name=year.name)
    return {"id": str(year.id)}


class TermBody(BaseModel):
    academic_year_id: uuid.UUID
    number: int = Field(ge=1, le=3)
    name: str | None = Field(default=None, max_length=40)
    make_current: bool = False


@router.post("/terms", status_code=201)
def create_term(body: TermBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    year = scoped(db, AcademicYear, body.academic_year_id, actor.school_id, "Academic year")
    if db.scalar(select(Term.id).where(Term.academic_year_id == year.id, Term.number == body.number)):
        raise conflict(f"Term {body.number} already exists for {year.name}.")
    names = {1: "First term", 2: "Second term", 3: "Third term"}
    term = Term(
        school_id=actor.school_id,
        academic_year_id=year.id,
        number=body.number,
        name=(body.name or names[body.number]).strip(),
    )
    db.add(term)
    db.flush()
    audit(db, actor, actor.school_id, "term.created", "term", term.id, name=term.name, year=year.name)
    if body.make_current:
        _make_current(db, actor, term)
    return {"id": str(term.id)}


class TermDatesBody(BaseModel):
    starts_on: date | None = None
    ends_on: date | None = None
    next_term_begins: date | None = None


@router.put("/terms/{term_id}/dates")
def set_term_dates(
    term_id: uuid.UUID, body: TermDatesBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    term = scoped(db, Term, term_id, actor.school_id, "Term")
    if body.starts_on and body.ends_on and body.starts_on > body.ends_on:
        raise invalid("The term can't end before it starts.")
    if body.next_term_begins and body.ends_on and body.next_term_begins <= body.ends_on:
        raise invalid("The next term should begin after this term ends.")
    term.starts_on, term.ends_on, term.next_term_begins = body.starts_on, body.ends_on, body.next_term_begins
    audit(
        db, actor, actor.school_id, "term.dates_set", "term", term.id,
        starts_on=_iso(body.starts_on), ends_on=_iso(body.ends_on), next_term_begins=_iso(body.next_term_begins),
    )
    return term_payload(db, term)


def _make_current(db: DbSession, actor: Actor, term: Term) -> None:
    db.execute(update(Term).where(Term.school_id == actor.school_id).values(is_current=False))
    db.flush()
    term.is_current = True
    audit(db, actor, actor.school_id, "term.made_current", "term", term.id)


@router.post("/terms/{term_id}/make-current")
def make_current(term_id: uuid.UUID, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    term = scoped(db, Term, term_id, actor.school_id, "Term")
    _make_current(db, actor, term)
    return {"status": "ok"}


# Classes and subjects ------------------------------------------------------


class ClassBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    level_order: int = Field(ge=0, le=100)


@router.post("/classes", status_code=201)
def create_class(body: ClassBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    name = body.name.strip()
    if db.scalar(
        select(ClassGroup.id).where(ClassGroup.school_id == actor.school_id, func.lower(ClassGroup.name) == name.lower())
    ):
        raise conflict(f"{name} already exists.")
    group = ClassGroup(school_id=actor.school_id, name=name, level_order=body.level_order)
    db.add(group)
    db.flush()
    audit(db, actor, actor.school_id, "class.created", "class_group", group.id, name=name)
    return {"id": str(group.id)}


class SubjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    display_order: int = Field(default=0, ge=0, le=1000)


@router.post("/subjects", status_code=201)
def create_subject(body: SubjectBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    name = body.name.strip()
    if db.scalar(
        select(Subject.id).where(Subject.school_id == actor.school_id, func.lower(Subject.name) == name.lower())
    ):
        raise conflict(f"{name} already exists.")
    subject = Subject(school_id=actor.school_id, name=name, display_order=body.display_order)
    db.add(subject)
    db.flush()
    audit(db, actor, actor.school_id, "subject.created", "subject", subject.id, name=name)
    return {"id": str(subject.id)}


# Pupils and roster import --------------------------------------------------


@router.get("/pupils")
def list_pupils(
    term_id: uuid.UUID,
    class_group_id: uuid.UUID,
    actor: Actor = Depends(require("admin", "coordinator", "approver")),
    db: DbSession = Depends(get_db, scope="function"),
) -> list[dict]:
    term = scoped(db, Term, term_id, actor.school_id, "Term")
    scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    return [pupil_summary(p) for p in cohort(db, term, class_group_id)]


class RosterImportBody(BaseModel):
    academic_year_id: uuid.UUID
    csv: str
    file_name: str | None = Field(default=None, max_length=200)


ROSTER_COLUMNS = ["admission_number", "first_name", "last_name", "class"]


def _plan_roster(db: DbSession, actor: Actor, body: RosterImportBody) -> tuple[AcademicYear, list[dict]]:
    year = scoped(db, AcademicYear, body.academic_year_id, actor.school_id, "Academic year")
    rows = parse_csv(body.csv, ROSTER_COLUMNS)
    classes = {
        c.name.lower(): c
        for c in db.scalars(select(ClassGroup).where(ClassGroup.school_id == actor.school_id))
    }
    existing = {
        p.admission_number.lower(): p
        for p in db.scalars(select(Pupil).where(Pupil.school_id == actor.school_id))
    }
    enrollments = {
        e.pupil_id: e
        for e in db.scalars(select(Enrollment).where(Enrollment.academic_year_id == year.id))
    }
    class_names = {c.id: c.name for c in classes.values()}
    seen: dict[str, int] = {}
    plan = []
    for line, row in rows:
        admission = row.get("admission_number", "")
        entry: dict[str, Any] = {
            "line": line,
            "admission_number": admission,
            "first_name": row.get("first_name", ""),
            "last_name": row.get("last_name", ""),
            "other_names": row.get("other_names") or None,
            "class": row.get("class", ""),
            "action": None,
            "error": None,
        }
        group = classes.get(entry["class"].lower())
        if row.get("__extra__"):
            entry["error"] = "The row has more values than the header has columns."
        elif not admission or not entry["first_name"] or not entry["last_name"]:
            entry["error"] = "Admission number, first name and last name are required."
        elif len(admission) > 40 or len(entry["first_name"]) > 100 or len(entry["last_name"]) > 100:
            entry["error"] = "A value is too long."
        elif admission.lower() in seen:
            entry["error"] = f"Duplicate admission number; first used on line {seen[admission.lower()]}."
        elif group is None:
            entry["error"] = f"Unknown class “{entry['class']}”. Create it in setup or correct the name."
        if entry["error"] is None:
            seen[admission.lower()] = line
            pupil = existing.get(admission.lower())
            entry["class_group_id"] = str(group.id)
            if pupil is None:
                entry["action"] = "create"
            else:
                entry["pupil_id"] = str(pupil.id)
                enrollment = enrollments.get(pupil.id)
                if enrollment is None:
                    entry["action"] = "enroll"
                elif enrollment.class_group_id != group.id:
                    entry["action"] = f"move from {class_names.get(enrollment.class_group_id, 'another class')}"
                elif (pupil.first_name, pupil.last_name, pupil.other_names) != (
                    entry["first_name"],
                    entry["last_name"],
                    entry["other_names"],
                ):
                    entry["action"] = "update name"
                else:
                    entry["action"] = "unchanged"
        plan.append(entry)
    return year, plan


def _summary(plan: list[dict]) -> dict[str, int]:
    return {
        "total": len(plan),
        "valid": sum(1 for p in plan if not p["error"]),
        "rejected": sum(1 for p in plan if p["error"]),
    }


@router.post("/roster/import/preview")
def preview_roster(body: RosterImportBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    _, plan = _plan_roster(db, actor, body)
    return {"rows": plan, "summary": _summary(plan)}


@router.post("/roster/import/apply")
def apply_roster(body: RosterImportBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    year, plan = _plan_roster(db, actor, body)
    for entry in plan:
        if entry["error"] or entry["action"] == "unchanged":
            continue
        group_id = uuid.UUID(entry["class_group_id"])
        if entry["action"] == "create":
            pupil = Pupil(
                school_id=actor.school_id,
                admission_number=entry["admission_number"],
                first_name=entry["first_name"],
                last_name=entry["last_name"],
                other_names=entry["other_names"],
            )
            db.add(pupil)
            db.flush()
        else:
            pupil = db.get(Pupil, uuid.UUID(entry["pupil_id"]))
            pupil.first_name = entry["first_name"]
            pupil.last_name = entry["last_name"]
            pupil.other_names = entry["other_names"]
        enrollment = db.scalar(
            select(Enrollment).where(Enrollment.pupil_id == pupil.id, Enrollment.academic_year_id == year.id)
        )
        if enrollment is None:
            db.add(
                Enrollment(
                    school_id=actor.school_id,
                    pupil_id=pupil.id,
                    academic_year_id=year.id,
                    class_group_id=group_id,
                )
            )
        else:
            enrollment.class_group_id = group_id
            enrollment.status = "active"
    summary = _summary(plan)
    batch = ImportBatch(
        school_id=actor.school_id,
        kind="roster",
        file_name=body.file_name,
        summary={**summary, "academic_year": year.name},
        created_by=actor.id,
    )
    db.add(batch)
    db.flush()
    audit(db, actor, actor.school_id, "roster.imported", "import_batch", batch.id, **summary)
    return {"rows": plan, "summary": summary}


class PupilStatusBody(BaseModel):
    academic_year_id: uuid.UUID
    status: str = Field(pattern="^(active|withdrawn)$")


@router.post("/pupils/{pupil_id}/enrollment-status")
def set_enrollment_status(
    pupil_id: uuid.UUID,
    body: PupilStatusBody,
    actor: Actor = Depends(setup_actor),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    pupil = scoped(db, Pupil, pupil_id, actor.school_id, "Pupil")
    enrollment = db.scalar(
        select(Enrollment).where(Enrollment.pupil_id == pupil.id, Enrollment.academic_year_id == body.academic_year_id)
    )
    if enrollment is None:
        raise invalid("The pupil isn't enrolled for that year.")
    enrollment.status = body.status
    audit(db, actor, actor.school_id, "enrollment.status_changed", "pupil", pupil.id, status=body.status)
    return {"status": "ok"}


# Staff ---------------------------------------------------------------------

STAFF_INVITE_ROLES = [r for r in ROLES if r != "guardian"]


class StaffInviteBody(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    full_name: str = Field(min_length=1, max_length=200)
    role: str


@router.post("/staff/invitations", status_code=201)
def invite_staff(
    body: StaffInviteBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    if body.role not in STAFF_INVITE_ROLES:
        raise invalid("Choose admin, coordinator, approver, teacher or bursar.")
    if body.role == "admin" and not actor.has("admin"):
        raise invalid("Only an administrator can invite another administrator.")
    if "@" not in body.email:
        raise invalid("Enter a valid email address.")
    invitation, token, emailed = create_invitation(
        db, actor, email=body.email, full_name=body.full_name, role=body.role
    )
    return invitation_payload(invitation, token, emailed)


@router.post("/invitations/{invitation_id}/revoke")
def revoke_invitation(
    invitation_id: uuid.UUID,
    actor: Actor = Depends(require("admin", "coordinator", "approver")),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    invitation = scoped(db, Invitation, invitation_id, actor.school_id, "Invitation")
    if invitation.accepted_at is None and invitation.revoked_at is None:
        invitation.revoked_at = now()
        outbox.cancel_for(db, invitation.id)
        audit(db, actor, actor.school_id, "invitation.revoked", "invitation", invitation.id)
    return {"status": "revoked"}


@router.post("/invitations/{invitation_id}/resend")
def resend_invitation_route(
    invitation_id: uuid.UUID,
    actor: Actor = Depends(require("admin", "coordinator", "approver")),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    """A fresh link, emailed again when email is set up. The old link stops working."""
    invitation = scoped(db, Invitation, invitation_id, actor.school_id, "Invitation")
    if invitation.role == "admin" and not actor.has("admin"):
        raise forbidden()
    token, emailed = resend_invitation(db, actor, invitation)
    return invitation_payload(invitation, token, emailed)


# Email delivery ------------------------------------------------------------


@router.get("/outbox")
def list_outbox(
    status: str | None = None,
    actor: Actor = Depends(require("admin", "coordinator")),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    query = select(OutboxMessage).where(OutboxMessage.school_id == actor.school_id)
    if status:
        query = query.where(OutboxMessage.status == status)
    rows = db.scalars(query.order_by(OutboxMessage.created_at.desc()).limit(100)).all()
    counts = dict(
        db.execute(
            select(OutboxMessage.status, func.count())
            .where(OutboxMessage.school_id == actor.school_id)
            .group_by(OutboxMessage.status)
        ).all()
    )
    return {
        "enabled": mailer.enabled(),
        "backend": mailer.backend(),
        "counts": counts,
        "messages": [
            {
                "id": str(m.id),
                "kind": m.kind,
                "to": m.to_email,
                "subject": m.subject,
                "created_at": m.created_at.isoformat(),
                "can_retry": m.status == "failed" and m.body_text is not None,
                **outbox.delivery_summary(m),
            }
            for m in rows
        ],
    }


@router.post("/outbox/{message_id}/retry")
def retry_outbox(
    message_id: uuid.UUID,
    actor: Actor = Depends(require("admin", "coordinator")),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    message = scoped(db, OutboxMessage, message_id, actor.school_id, "Email")
    if message.status != "failed":
        raise conflict("Only a failed email can be retried.")
    if message.body_text is None:
        raise conflict("This email held a single-use link. Resend the invitation instead.")
    message.status = "pending"
    message.attempts = 0
    message.next_attempt_at = now()
    audit(db, actor, actor.school_id, "email.retried", "outbox_message", message.id)
    return {"status": "pending"}


@router.post("/memberships/{membership_id}/revoke")
def revoke_membership(
    membership_id: uuid.UUID, actor: Actor = Depends(require("admin")), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    membership = scoped(db, SchoolMembership, membership_id, actor.school_id, "Staff role")
    if membership.user_id == actor.id and membership.role == "admin":
        raise invalid("You can't remove your own administrator role.")
    if membership.revoked_at is None:
        membership.revoked_at = now()
        revoke_user_sessions(db, membership.user_id)
        audit(db, actor, actor.school_id, "membership.revoked", "user", membership.user_id, role=membership.role)
    return {"status": "revoked"}


class StaffRoleBody(BaseModel):
    user_id: uuid.UUID
    role: str


@router.post("/memberships", status_code=201)
def add_role(body: StaffRoleBody, actor: Actor = Depends(require("admin")), db: DbSession = Depends(get_db, scope="function")) -> dict:
    if body.role not in STAFF_INVITE_ROLES:
        raise invalid("Choose admin, coordinator, approver, teacher or bursar.")
    existing = db.scalar(
        select(SchoolMembership.id).where(
            SchoolMembership.school_id == actor.school_id,
            SchoolMembership.user_id == body.user_id,
            SchoolMembership.revoked_at.is_(None),
        )
    )
    if existing is None:
        raise invalid("Add roles only to people who already work at this school.")
    try:
        membership = SchoolMembership(school_id=actor.school_id, user_id=body.user_id, role=body.role)
        db.add(membership)
        db.flush()
    except IntegrityError:
        raise conflict("They already have that role.") from None
    audit(db, actor, actor.school_id, "membership.added", "user", body.user_id, role=body.role)
    return {"id": str(membership.id)}


# Assignments ---------------------------------------------------------------


class AssignmentBody(BaseModel):
    term_id: uuid.UUID
    class_group_id: uuid.UUID
    user_id: uuid.UUID
    subject_id: uuid.UUID | None = None
    is_class_teacher: bool = False


@router.post("/assignments", status_code=201)
def create_assignment(
    body: AssignmentBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    scoped(db, Term, body.term_id, actor.school_id, "Term")
    scoped(db, ClassGroup, body.class_group_id, actor.school_id, "Class")
    if body.subject_id:
        scoped(db, Subject, body.subject_id, actor.school_id, "Subject")
    is_teacher = db.scalar(
        select(SchoolMembership.id).where(
            SchoolMembership.school_id == actor.school_id,
            SchoolMembership.user_id == body.user_id,
            SchoolMembership.role == "teacher",
            SchoolMembership.revoked_at.is_(None),
        )
    )
    if not is_teacher:
        raise invalid("Assign classes only to people with the teacher role.")
    assignment = TeacherAssignment(school_id=actor.school_id, **body.model_dump())
    db.add(assignment)
    try:
        db.flush()
    except IntegrityError:
        raise conflict("That teacher already has this assignment.") from None
    audit(db, actor, actor.school_id, "assignment.created", "teacher_assignment", assignment.id, **body.model_dump())
    return {"id": str(assignment.id)}


@router.delete("/assignments/{assignment_id}")
def delete_assignment(
    assignment_id: uuid.UUID, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    assignment = scoped(db, TeacherAssignment, assignment_id, actor.school_id, "Assignment")
    audit(
        db,
        actor,
        actor.school_id,
        "assignment.removed",
        "teacher_assignment",
        assignment.id,
        user_id=assignment.user_id,
        class_group_id=assignment.class_group_id,
    )
    db.delete(assignment)
    return {"status": "removed"}


# Grade policy --------------------------------------------------------------


def policy_payload(row: GradePolicyVersion) -> dict:
    return {
        "id": str(row.id),
        "version": row.version,
        "components": row.components,
        "bands": row.bands,
        "absent_counts_as_zero": row.absent_counts_as_zero,
        "pass_mark": row.pass_mark,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.get("/policy")
def get_policy(
    actor: Actor = Depends(require("admin", "coordinator", "approver", "teacher")),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    return policy_payload(current_policy_row(db, actor.school_id))


class PolicyBody(BaseModel):
    components: list[dict]
    bands: list[dict]
    absent_counts_as_zero: bool
    pass_mark: int


@router.post("/policy", status_code=201)
def publish_policy(
    body: PolicyBody, actor: Actor = Depends(require("admin", "approver")), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    data = body.model_dump()
    data["components"] = [
        {"key": str(c.get("key", "")).strip(), "label": str(c.get("label", "")).strip(), "max": c.get("max")}
        for c in data["components"]
    ]
    data["bands"] = [
        {"grade": str(b.get("grade", "")).strip(), "min": b.get("min"), "remark": str(b.get("remark", "")).strip()}
        for b in data["bands"]
    ]
    errors = validate_policy(data)
    if errors:
        raise invalid("Correct the grading policy.", errors=errors)
    latest = current_policy_row(db, actor.school_id)
    row = GradePolicyVersion(
        school_id=actor.school_id, version=latest.version + 1, created_by=actor.id, **data
    )
    db.add(row)
    db.flush()
    audit(db, actor, actor.school_id, "policy.published", "grade_policy", row.id, version=row.version)
    return policy_payload(row)


# Marksheet creation --------------------------------------------------------


class MarksheetsBody(BaseModel):
    term_id: uuid.UUID
    class_group_id: uuid.UUID
    subject_ids: list[uuid.UUID]


@router.post("/marksheets", status_code=201)
def create_marksheets(
    body: MarksheetsBody, actor: Actor = Depends(setup_actor), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    term = scoped(db, Term, body.term_id, actor.school_id, "Term")
    group = scoped(db, ClassGroup, body.class_group_id, actor.school_id, "Class")
    policy = current_policy_row(db, actor.school_id)
    created = 0
    for subject_id in dict.fromkeys(body.subject_ids):
        scoped(db, Subject, subject_id, actor.school_id, "Subject")
        exists = db.scalar(
            select(Marksheet.id).where(
                Marksheet.term_id == term.id,
                Marksheet.class_group_id == group.id,
                Marksheet.subject_id == subject_id,
            )
        )
        if exists:
            continue
        sheet = Marksheet(
            school_id=actor.school_id,
            term_id=term.id,
            class_group_id=group.id,
            subject_id=subject_id,
            policy_version_id=policy.id,
            updated_by=actor.id,
        )
        db.add(sheet)
        db.flush()
        created += 1
        audit(db, actor, actor.school_id, "marksheet.created", "marksheet", sheet.id, subject_id=subject_id, class_group_id=group.id)
    return {"created": created}
