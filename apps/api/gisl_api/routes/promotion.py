"""Promotion between academic years: preview, then execute exactly once.

Promotion creates enrolments in the new year. It never edits the old year's
enrolments, so earlier reports and class lists stay as they were.
"""
from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from gisl_api.common import audit, conflict, invalid, pupil_summary, scoped
from gisl_api.db import get_db
from gisl_api.models import AcademicYear, ClassGroup, Enrollment, PromotionRun, Pupil, User
from gisl_api.security import Actor, require

router = APIRouter(tags=["promotion"])
promoters = require("admin")
viewers = require("admin", "coordinator", "approver")

SPECIAL = {"repeat", "graduate", "leave"}


class PromotionBody(BaseModel):
    from_year_id: uuid.UUID
    to_year_id: uuid.UUID
    class_mapping: dict[uuid.UUID, str] = Field(default_factory=dict)
    overrides: dict[uuid.UUID, str] = Field(default_factory=dict)


def _plan(db: DbSession, actor: Actor, body: PromotionBody) -> dict[str, Any]:
    source = scoped(db, AcademicYear, body.from_year_id, actor.school_id, "Academic year")
    target = scoped(db, AcademicYear, body.to_year_id, actor.school_id, "Academic year")
    if target.starts_on <= source.starts_on:
        raise invalid("Promote into a later academic year.")
    classes = {
        c.id: c for c in db.scalars(select(ClassGroup).where(ClassGroup.school_id == actor.school_id))
    }

    def destination(value: str | None, current: ClassGroup) -> tuple[str | None, ClassGroup | None, str | None]:
        if value is None:
            return None, None, f"Choose where {current.name} goes."
        if value == "repeat":
            return "repeat", current, None
        if value in ("graduate", "leave"):
            return value, None, None
        try:
            group = classes.get(uuid.UUID(value))
        except ValueError:
            group = None
        if group is None:
            return None, None, "Unknown destination class."
        return "promote", group, None

    already = set(
        db.scalars(select(Enrollment.pupil_id).where(Enrollment.academic_year_id == target.id))
    )
    rows = []
    for enrollment, pupil in db.execute(
        select(Enrollment, Pupil)
        .join(Pupil, Pupil.id == Enrollment.pupil_id)
        .where(Enrollment.academic_year_id == source.id, Enrollment.status == "active")
        .order_by(Pupil.last_name, Pupil.first_name)
    ).all():
        current = classes[enrollment.class_group_id]
        override = body.overrides.get(pupil.id)
        mapped = body.class_mapping.get(current.id)
        action, group, error = destination(override if override is not None else mapped, current)
        if pupil.id in already:
            action, group, error = "skip", None, None
        rows.append(
            {
                "pupil": pupil_summary(pupil),
                "from_class": {"id": str(current.id), "name": current.name, "level_order": current.level_order},
                "action": action,
                "to_class": {"id": str(group.id), "name": group.name} if group else None,
                "overridden": override is not None,
                "error": error,
                "note": "Already enrolled in the new year." if action == "skip" else None,
            }
        )
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["action"] or "unresolved"] = counts.get(row["action"] or "unresolved", 0) + 1
    executed = db.scalar(
        select(PromotionRun).where(PromotionRun.school_id == actor.school_id, PromotionRun.from_year_id == source.id)
    )
    return {
        "from_year": {"id": str(source.id), "name": source.name},
        "to_year": {"id": str(target.id), "name": target.name},
        "rows": rows,
        "counts": counts,
        "errors": sum(1 for r in rows if r["error"]),
        "already_executed": executed is not None,
    }


@router.post("/promotion/preview")
def preview(body: PromotionBody, actor: Actor = Depends(viewers), db: DbSession = Depends(get_db, scope="function")) -> dict:
    return _plan(db, actor, body)


@router.post("/promotion/execute", status_code=201)
def execute(body: PromotionBody, actor: Actor = Depends(promoters), db: DbSession = Depends(get_db, scope="function")) -> dict:
    plan = _plan(db, actor, body)
    if plan["already_executed"]:
        raise conflict(f"Promotion from {plan['from_year']['name']} has already run.")
    if plan["errors"]:
        raise invalid("Resolve every pupil's destination before promoting.", errors=plan["errors"])
    run = PromotionRun(
        school_id=actor.school_id,
        from_year_id=body.from_year_id,
        to_year_id=body.to_year_id,
        plan={
            "class_mapping": {str(k): v for k, v in body.class_mapping.items()},
            "overrides": {str(k): v for k, v in body.overrides.items()},
            "counts": plan["counts"],
        },
        executed_by=actor.id,
    )
    db.add(run)
    try:
        db.flush()
    except IntegrityError:
        raise conflict(f"Promotion from {plan['from_year']['name']} has already run.") from None

    for row in plan["rows"]:
        pupil = db.get(Pupil, uuid.UUID(row["pupil"]["id"]))
        if row["action"] in ("promote", "repeat"):
            db.add(
                Enrollment(
                    school_id=actor.school_id,
                    pupil_id=pupil.id,
                    academic_year_id=body.to_year_id,
                    class_group_id=uuid.UUID(row["to_class"]["id"]),
                )
            )
        elif row["action"] == "graduate":
            pupil.status = "graduated"
        elif row["action"] == "leave":
            pupil.status = "withdrawn"
    audit(db, actor, actor.school_id, "promotion.executed", "promotion_run", run.id, **plan["counts"])
    return {"id": str(run.id), "counts": plan["counts"]}


@router.get("/promotion/runs")
def runs(actor: Actor = Depends(viewers), db: DbSession = Depends(get_db, scope="function")) -> list[dict]:
    rows = db.execute(
        select(PromotionRun, User.full_name)
        .join(User, User.id == PromotionRun.executed_by)
        .where(PromotionRun.school_id == actor.school_id)
        .order_by(PromotionRun.executed_at.desc())
    ).all()
    out = []
    for run, name in rows:
        out.append(
            {
                "id": str(run.id),
                "from_year": db.get(AcademicYear, run.from_year_id).name,
                "to_year": db.get(AcademicYear, run.to_year_id).name,
                "counts": run.plan.get("counts", {}),
                "executed_by": name,
                "executed_at": run.executed_at.isoformat(),
            }
        )
    return out
