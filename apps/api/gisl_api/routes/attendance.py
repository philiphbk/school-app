"""Daily class registers and term attendance totals.

Class teachers take the register for their class; administrators and the
results coordinator can take or correct any class. Approvers can read.
Totals freeze into each approved report.
"""
from __future__ import annotations

import os
import uuid
from collections import Counter
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from gisl_api.common import audit, cohort, invalid, pupil_summary, scoped
from gisl_api.db import get_db
from gisl_api.models import (
    ATTENDANCE_STATUSES,
    AttendanceMark,
    AttendanceRegister,
    ClassGroup,
    Enrollment,
    TeacherAssignment,
    Term,
    User,
)
from gisl_api.routes.setup import current_term, term_payload
from gisl_api.security import Actor, forbidden, is_class_teacher, not_found, now, require

router = APIRouter(tags=["attendance"])
readers = require("admin", "coordinator", "approver", "teacher")


def school_today() -> date:
    return datetime.now(ZoneInfo(os.getenv("GISL_TIMEZONE") or "Africa/Lagos")).date()


def _term(db: DbSession, actor: Actor, term_id: uuid.UUID | None) -> Term:
    if term_id:
        return scoped(db, Term, term_id, actor.school_id, "Term")
    term = current_term(db, actor.school_id)
    if term is None:
        raise not_found("Current term")
    return term


def can_take(db: DbSession, actor: Actor, term: Term, class_group_id: uuid.UUID) -> bool:
    return actor.has("admin", "coordinator") or is_class_teacher(db, actor, term.id, class_group_id)


def can_view(db: DbSession, actor: Actor, term: Term, class_group_id: uuid.UUID) -> bool:
    return actor.has("approver") or can_take(db, actor, term, class_group_id)


def attendance_for(db: DbSession, term: Term, class_group_id: uuid.UUID) -> dict[uuid.UUID, dict[str, int]]:
    """Per pupil: registers they appear on, days present (incl. late), days absent."""
    rows = db.execute(
        select(AttendanceMark.pupil_id, AttendanceMark.status, func.count())
        .join(AttendanceRegister, AttendanceRegister.id == AttendanceMark.register_id)
        .where(AttendanceRegister.term_id == term.id, AttendanceRegister.class_group_id == class_group_id)
        .group_by(AttendanceMark.pupil_id, AttendanceMark.status)
    ).all()
    totals: dict[uuid.UUID, Counter] = {}
    for pupil_id, status, count in rows:
        totals.setdefault(pupil_id, Counter())[status] += count
    return {
        pupil_id: {
            "days_open": sum(c.values()),
            "days_present": c["present"] + c["late"],
            "days_absent": c["absent"] + c["excused"],
            "late": c["late"],
            "excused": c["excused"],
        }
        for pupil_id, c in totals.items()
    }


@router.get("/attendance")
def attendance_overview(
    term_id: uuid.UUID | None = None, actor: Actor = Depends(readers), db: DbSession = Depends(get_db)
) -> dict:
    term = _term(db, actor, term_id)
    if actor.has("admin", "coordinator", "approver"):
        class_ids = set(
            db.scalars(
                select(Enrollment.class_group_id).where(
                    Enrollment.school_id == actor.school_id,
                    Enrollment.academic_year_id == term.academic_year_id,
                    Enrollment.status == "active",
                )
            )
        )
    else:
        class_ids = set(
            db.scalars(
                select(TeacherAssignment.class_group_id).where(
                    TeacherAssignment.term_id == term.id,
                    TeacherAssignment.user_id == actor.id,
                    TeacherAssignment.is_class_teacher.is_(True),
                )
            )
        )
    today = school_today()
    classes = []
    for group in db.scalars(
        select(ClassGroup).where(ClassGroup.id.in_(class_ids)).order_by(ClassGroup.level_order, ClassGroup.name)
    ):
        registers = db.execute(
            select(func.count(AttendanceRegister.id), func.max(AttendanceRegister.day)).where(
                AttendanceRegister.term_id == term.id, AttendanceRegister.class_group_id == group.id
            )
        ).one()
        taken_today = db.scalar(
            select(AttendanceRegister.id).where(
                AttendanceRegister.class_group_id == group.id, AttendanceRegister.day == today
            )
        )
        classes.append(
            {
                "id": str(group.id),
                "name": group.name,
                "pupil_count": len(cohort(db, term, group.id)),
                "registers_taken": registers[0],
                "last_taken": registers[1].isoformat() if registers[1] else None,
                "taken_today": taken_today is not None,
                "can_take": can_take(db, actor, term, group.id),
            }
        )
    return {"term": term_payload(db, term), "today": today.isoformat(), "classes": classes}


def _check_day(term: Term, day: date) -> None:
    if day > school_today():
        raise invalid("You can't take a register for a future date.")
    if (term.starts_on and day < term.starts_on) or (term.ends_on and day > term.ends_on):
        raise invalid("That date is outside this term's dates.")


@router.get("/attendance/{class_group_id}/registers/{day}")
def read_register(
    class_group_id: uuid.UUID,
    day: date,
    term_id: uuid.UUID | None = None,
    actor: Actor = Depends(readers),
    db: DbSession = Depends(get_db),
) -> dict:
    term = _term(db, actor, term_id)
    group = scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    if not can_view(db, actor, term, group.id):
        raise forbidden()
    register = db.scalar(
        select(AttendanceRegister).where(AttendanceRegister.class_group_id == group.id, AttendanceRegister.day == day)
    )
    marks: dict[uuid.UUID, str] = {}
    taken = None
    if register:
        marks = dict(
            db.execute(
                select(AttendanceMark.pupil_id, AttendanceMark.status).where(AttendanceMark.register_id == register.id)
            ).all()
        )
        taken = {"by": db.get(User, register.taken_by).full_name, "at": register.taken_at.isoformat()}
    return {
        "term": term_payload(db, term),
        "class_group": {"id": str(group.id), "name": group.name},
        "day": day.isoformat(),
        "taken": taken,
        "can_edit": can_take(db, actor, term, group.id),
        "pupils": [{**pupil_summary(p), "mark": marks.get(p.id)} for p in cohort(db, term, group.id)],
    }


class MarkBody(BaseModel):
    pupil_id: uuid.UUID
    status: str


class RegisterBody(BaseModel):
    term_id: uuid.UUID
    marks: list[MarkBody]


@router.put("/attendance/{class_group_id}/registers/{day}")
def save_register(
    class_group_id: uuid.UUID,
    day: date,
    body: RegisterBody,
    actor: Actor = Depends(readers),
    db: DbSession = Depends(get_db),
) -> dict:
    term = scoped(db, Term, body.term_id, actor.school_id, "Term")
    group = scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    if not can_take(db, actor, term, group.id):
        raise forbidden()
    _check_day(term, day)
    roster = {p.id for p in cohort(db, term, group.id)}
    given = {m.pupil_id: m.status for m in body.marks}
    if len(given) != len(body.marks):
        raise invalid("Each pupil can appear only once.")
    if unknown := set(given) - roster:
        raise invalid(f"{len(unknown)} pupil(s) aren't in this class.")
    if missing := roster - set(given):
        raise invalid("Mark every pupil before saving the register.", missing=[str(p) for p in missing])
    if bad := [s for s in given.values() if s not in ATTENDANCE_STATUSES]:
        raise invalid(f"Unknown attendance status: {bad[0]}.")

    register = db.scalar(
        select(AttendanceRegister)
        .where(AttendanceRegister.class_group_id == group.id, AttendanceRegister.day == day)
        .with_for_update()
    )
    corrected = register is not None
    if register is None:
        register = AttendanceRegister(
            school_id=actor.school_id, term_id=term.id, class_group_id=group.id, day=day, taken_by=actor.id, taken_at=now()
        )
        db.add(register)
        db.flush()
    else:
        if register.term_id != term.id:
            raise invalid("That date belongs to another term.")
        register.taken_by = actor.id
        register.taken_at = now()
    existing = {m.pupil_id: m for m in db.scalars(select(AttendanceMark).where(AttendanceMark.register_id == register.id))}
    for pupil_id, status in given.items():
        if pupil_id in existing:
            existing[pupil_id].status = status
        else:
            db.add(AttendanceMark(register_id=register.id, pupil_id=pupil_id, status=status))
    counts = Counter(given.values())
    audit(
        db,
        actor,
        actor.school_id,
        "attendance.corrected" if corrected else "attendance.taken",
        "attendance_register",
        register.id,
        day=day.isoformat(),
        class_group=group.name,
        **{k: counts.get(k, 0) for k in ATTENDANCE_STATUSES},
    )
    return {"day": day.isoformat(), "counts": {k: counts.get(k, 0) for k in ATTENDANCE_STATUSES}, "corrected": corrected}


@router.delete("/attendance/{class_group_id}/registers/{day}")
def delete_register(
    class_group_id: uuid.UUID,
    day: date,
    actor: Actor = Depends(require("admin", "coordinator")),
    db: DbSession = Depends(get_db),
) -> dict:
    """Remove a register taken by mistake, for example on a holiday."""
    group = scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    register = db.scalar(
        select(AttendanceRegister).where(AttendanceRegister.class_group_id == group.id, AttendanceRegister.day == day)
    )
    if register is None:
        raise not_found("Register")
    audit(db, actor, actor.school_id, "attendance.deleted", "attendance_register", register.id, day=day.isoformat())
    db.delete(register)
    return {"status": "deleted"}


@router.get("/attendance/{class_group_id}/summary")
def attendance_summary(
    class_group_id: uuid.UUID,
    term_id: uuid.UUID | None = None,
    actor: Actor = Depends(readers),
    db: DbSession = Depends(get_db),
) -> dict[str, Any]:
    term = _term(db, actor, term_id)
    group = scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    if not can_view(db, actor, term, group.id):
        raise forbidden()
    days = list(
        db.scalars(
            select(AttendanceRegister.day)
            .where(AttendanceRegister.term_id == term.id, AttendanceRegister.class_group_id == group.id)
            .order_by(AttendanceRegister.day)
        )
    )
    totals = attendance_for(db, term, group.id)
    pupils = []
    for pupil in cohort(db, term, group.id):
        t = totals.get(pupil.id, {"days_open": 0, "days_present": 0, "days_absent": 0, "late": 0, "excused": 0})
        percent = round(100 * t["days_present"] / t["days_open"]) if t["days_open"] else None
        pupils.append({**pupil_summary(pupil), **t, "percent": percent})
    return {
        "term": term_payload(db, term),
        "class_group": {"id": str(group.id), "name": group.name},
        "registers": [d.isoformat() for d in days],
        "pupils": pupils,
    }
