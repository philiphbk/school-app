from __future__ import annotations

import os
import uuid
from datetime import date, datetime
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from gisl_api.models import (
    AuditEvent,
    Enrollment,
    GradePolicyVersion,
    Pupil,
    Term,
)
from gisl_api.reporting import DEFAULT_POLICY, Policy
from gisl_api.security import Actor, not_found

T = TypeVar("T")


def scoped(db: DbSession, model: type[T], record_id: uuid.UUID, school_id: uuid.UUID, what: str) -> T:
    """Load a school-owned row, treating another school's row as not found."""
    row = db.get(model, record_id)
    if row is None or row.school_id != school_id:
        raise not_found(what)
    return row


def audit(
    db: DbSession,
    actor: Actor | None,
    school_id: uuid.UUID,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None,
    **details: Any,
) -> None:
    """Record an attributable event in the same transaction as the change."""
    db.add(
        AuditEvent(
            school_id=school_id,
            actor_user_id=actor.id if actor else None,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            details={k: (str(v) if isinstance(v, uuid.UUID) else v) for k, v in details.items()},
        )
    )


def conflict(message: str, **extra: Any) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, {"message": message, **extra})


def invalid(message: str, **extra: Any) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, {"message": message, **extra})


def to_policy(row: GradePolicyVersion) -> Policy:
    return Policy(
        version=row.version,
        components=row.components,
        bands=row.bands,
        absent_counts_as_zero=row.absent_counts_as_zero,
        pass_mark=row.pass_mark,
    )


def current_policy_row(db: DbSession, school_id: uuid.UUID) -> GradePolicyVersion:
    row = db.scalar(
        select(GradePolicyVersion)
        .where(GradePolicyVersion.school_id == school_id)
        .order_by(GradePolicyVersion.version.desc())
        .limit(1)
    )
    if row is None:
        row = GradePolicyVersion(school_id=school_id, version=1, **DEFAULT_POLICY)
        db.add(row)
        db.flush()
    return row


def cohort(db: DbSession, term: Term, class_group_id: uuid.UUID) -> list[Pupil]:
    """Pupils enrolled in the class for the term's academic year."""
    return list(
        db.scalars(
            select(Pupil)
            .join(Enrollment, Enrollment.pupil_id == Pupil.id)
            .where(
                Enrollment.school_id == term.school_id,
                Enrollment.academic_year_id == term.academic_year_id,
                Enrollment.class_group_id == class_group_id,
                Enrollment.status == "active",
            )
            .order_by(Pupil.last_name, Pupil.first_name, Pupil.admission_number)
        )
    )


def pupil_name(pupil: Pupil) -> str:
    return " ".join(p for p in (pupil.last_name, pupil.first_name, pupil.other_names) if p)


def pupil_summary(pupil: Pupil) -> dict[str, Any]:
    return {
        "id": str(pupil.id),
        "admission_number": pupil.admission_number,
        "first_name": pupil.first_name,
        "last_name": pupil.last_name,
        "other_names": pupil.other_names,
        "name": pupil_name(pupil),
        "status": pupil.status,
    }


def normalize_email(email: str) -> str:
    return email.strip().lower()


def school_today() -> date:
    """Today's date where the school is (GISL_TIMEZONE, default Africa/Lagos)."""
    return datetime.now(ZoneInfo(os.getenv("GISL_TIMEZONE") or "Africa/Lagos")).date()
