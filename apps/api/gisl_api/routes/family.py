"""Guardian access: only verified links, only published reports."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from gisl_api import mailer, outbox, pdf, school_profile
from gisl_api.common import audit, invalid, pupil_summary, scoped
from gisl_api.db import get_db
from gisl_api.models import (
    AcademicYear,
    ClassGroup,
    Enrollment,
    GuardianPupilLink,
    Invitation,
    PublishedPupilReport,
    Pupil,
    ReportAcknowledgment,
    ReportRelease,
    School,
    Term,
    User,
)
from gisl_api.routes.auth import create_invitation, invitation_payload
from gisl_api.security import Actor, guardian_pupil_ids, not_found, now, require, revoke_user_sessions

router = APIRouter(tags=["family"])
guardian = require("guardian")
guardian_managers = require("admin", "coordinator", "approver")


def _published_reports(db: DbSession, pupil_id: uuid.UUID) -> list[tuple[PublishedPupilReport, ReportRelease]]:
    return list(
        db.execute(
            select(PublishedPupilReport, ReportRelease)
            .join(ReportRelease, ReportRelease.id == PublishedPupilReport.release_id)
            .join(Term, Term.id == ReportRelease.term_id)
            .join(AcademicYear, AcademicYear.id == Term.academic_year_id)
            .where(PublishedPupilReport.pupil_id == pupil_id, ReportRelease.status == "published")
            .order_by(AcademicYear.starts_on.desc(), Term.number.desc())
        ).all()
    )


def _linked_pupil(db: DbSession, actor: Actor, pupil_id: uuid.UUID) -> Pupil:
    if pupil_id not in guardian_pupil_ids(db, actor):
        raise not_found("Child")
    return db.get(Pupil, pupil_id)


def _term_entry(report: PublishedPupilReport, release: ReportRelease) -> dict:
    term = report.payload["term"]
    return {
        "term_id": term["id"],
        "term": f"{term['name']}, {term['academic_year']}",
        "class_group": report.payload["class_group"]["name"],
        "published_at": release.published_at.isoformat(),
        "average": report.payload["summary"]["average"],
    }


@router.get("/family/children")
def children(actor: Actor = Depends(guardian), db: DbSession = Depends(get_db, scope="function")) -> dict:
    current = db.scalar(select(Term).where(Term.school_id == actor.school_id, Term.is_current.is_(True)))
    school = db.get(School, actor.school_id)
    result = []
    for pupil_id in guardian_pupil_ids(db, actor):
        pupil = db.get(Pupil, pupil_id)
        reports = _published_reports(db, pupil.id)
        class_name = None
        if current:
            class_name = db.scalar(
                select(ClassGroup.name)
                .join(Enrollment, Enrollment.class_group_id == ClassGroup.id)
                .where(Enrollment.pupil_id == pupil.id, Enrollment.academic_year_id == current.academic_year_id)
            )
        current_released = bool(current and any(r.payload["term"]["id"] == str(current.id) for r, _ in reports))
        result.append(
            {
                "pupil": {"id": str(pupil.id), "name": f"{pupil.first_name} {pupil.last_name}", "first_name": pupil.first_name},
                "class_group": class_name,
                "latest": _term_entry(*reports[0]) if reports else None,
                "terms": [_term_entry(r, rel) for r, rel in reports],
                "current_term": {"id": str(current.id), "name": current.name} if current else None,
                "current_term_released": current_released,
            }
        )
    result.sort(key=lambda c: c["pupil"]["name"])
    return {"school": school.name, "children": result}


@router.get("/family/children/{pupil_id}/reports/{term_id}")
def child_report(
    pupil_id: uuid.UUID, term_id: uuid.UUID, actor: Actor = Depends(guardian), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    pupil = _linked_pupil(db, actor, pupil_id)
    for report, release in _published_reports(db, pupil.id):
        if report.payload["term"]["id"] == str(term_id):
            ack = db.scalar(
                select(ReportAcknowledgment).where(
                    ReportAcknowledgment.pupil_report_id == report.id, ReportAcknowledgment.user_id == actor.id
                )
            )
            return {
                "report_id": str(report.id),
                "report": report.payload,
                "release": {
                    "revision": release.revision,
                    "published_at": release.published_at.isoformat(),
                    "is_correction": release.supersedes_id is not None,
                },
                "acknowledged_at": ack.acknowledged_at.isoformat() if ack else None,
            }
    raise not_found("Report")


@router.get("/family/children/{pupil_id}/reports/{term_id}/pdf")
def child_report_pdf(
    pupil_id: uuid.UUID, term_id: uuid.UUID, actor: Actor = Depends(guardian), db: DbSession = Depends(get_db, scope="function")
) -> Response:
    """The official PDF of a released report. Only the current released version."""
    pupil = _linked_pupil(db, actor, pupil_id)
    for report, release in _published_reports(db, pupil.id):
        if report.payload["term"]["id"] == str(term_id):
            p = report.payload
            content = pdf.render(
                [(p, pdf.ReportMeta(status=release.status, revision=release.revision, issued_at=release.published_at))],
                school_profile.logo_bytes(db, actor.school_id),
                f"{p['pupil']['name']} report",
            )
            name = pdf.filename(p["pupil"]["name"], p["term"]["name"], p["term"]["academic_year"])
            return Response(content, media_type="application/pdf", headers=pdf.pdf_response_headers(name))
    raise not_found("Report")


@router.post("/family/reports/{report_id}/acknowledge")
def acknowledge(report_id: uuid.UUID, actor: Actor = Depends(guardian), db: DbSession = Depends(get_db, scope="function")) -> dict:
    report = db.get(PublishedPupilReport, report_id)
    release = db.get(ReportRelease, report.release_id) if report else None
    if (
        report is None
        or release.status != "published"
        or release.school_id != actor.school_id
        or report.pupil_id not in guardian_pupil_ids(db, actor)
    ):
        raise not_found("Report")
    ack = db.scalar(
        select(ReportAcknowledgment).where(
            ReportAcknowledgment.pupil_report_id == report.id, ReportAcknowledgment.user_id == actor.id
        )
    )
    if ack is None:
        ack = ReportAcknowledgment(pupil_report_id=report.id, user_id=actor.id, acknowledged_at=now())
        db.add(ack)
        audit(db, actor, actor.school_id, "report.acknowledged", "pupil_report", report.id)
    return {"acknowledged_at": ack.acknowledged_at.isoformat()}


# Staff management of guardian links ----------------------------------------


@router.get("/pupils/{pupil_id}/guardians")
def list_guardians(
    pupil_id: uuid.UUID, actor: Actor = Depends(guardian_managers), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    pupil = scoped(db, Pupil, pupil_id, actor.school_id, "Pupil")
    links = db.execute(
        select(GuardianPupilLink, User)
        .join(User, User.id == GuardianPupilLink.user_id)
        .where(GuardianPupilLink.pupil_id == pupil.id, GuardianPupilLink.revoked_at.is_(None))
    ).all()
    invitations = db.scalars(
        select(Invitation).where(
            Invitation.pupil_id == pupil.id,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
            Invitation.expires_at > now(),
        )
    ).all()
    deliveries = outbox.latest_for(db, [i.id for i in invitations])
    return {
        "email_enabled": mailer.enabled(),
        "pupil": pupil_summary(pupil),
        "guardians": [
            {
                "link_id": str(link.id),
                "full_name": user.full_name,
                "email": user.email,
                "relationship": link.relationship,
                "verified_at": link.verified_at.isoformat(),
            }
            for link, user in links
        ],
        "pending_invitations": [
            {
                "id": str(i.id),
                "email": i.email,
                "full_name": i.full_name,
                "expires_at": i.expires_at.isoformat(),
                "delivery": outbox.delivery_summary(deliveries.get(i.id)),
            }
            for i in invitations
        ],
    }


class GuardianInviteBody(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    full_name: str = Field(min_length=1, max_length=200)


@router.post("/pupils/{pupil_id}/guardian-invitations", status_code=201)
def invite_guardian(
    pupil_id: uuid.UUID,
    body: GuardianInviteBody,
    actor: Actor = Depends(guardian_managers),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    pupil = scoped(db, Pupil, pupil_id, actor.school_id, "Pupil")
    if "@" not in body.email:
        raise invalid("Enter a valid email address.")
    invitation, token, emailed = create_invitation(
        db, actor, email=body.email, full_name=body.full_name, role="guardian", pupil=pupil
    )
    return invitation_payload(invitation, token, emailed)


@router.post("/guardian-links/{link_id}/revoke")
def revoke_guardian_link(
    link_id: uuid.UUID, actor: Actor = Depends(guardian_managers), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    link = scoped(db, GuardianPupilLink, link_id, actor.school_id, "Guardian link")
    if link.revoked_at is None:
        link.revoked_at = now()
        still_linked = db.scalar(
            select(GuardianPupilLink.id).where(
                GuardianPupilLink.user_id == link.user_id,
                GuardianPupilLink.school_id == actor.school_id,
                GuardianPupilLink.revoked_at.is_(None),
                GuardianPupilLink.id != link.id,
            )
        )
        if not still_linked:
            revoke_user_sessions(db, link.user_id)
        audit(db, actor, actor.school_id, "guardian.revoked", "pupil", link.pupil_id, user_id=link.user_id)
    return {"status": "revoked"}
