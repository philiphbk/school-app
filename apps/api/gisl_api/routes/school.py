"""School details: name, contact details, motto and logo."""
from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session as DbSession

from gisl_api.common import audit, invalid
from gisl_api.db import get_db
from gisl_api.models import School
from gisl_api.school_profile import LogoRejected, logo_bytes, logo_version, normalize_logo, profile
from gisl_api.security import Actor, current_actor, not_found, now, require

router = APIRouter(tags=["school"])


def _payload(school: School) -> dict:
    return {**profile(school), "slug": school.slug, "logo_version": logo_version(school)}


@router.get("/school")
def read_school(actor: Actor = Depends(current_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    return _payload(db.get(School, actor.school_id))


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


class SchoolBody(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    tagline: str | None = Field(default=None, max_length=200)
    address: str | None = Field(default=None, max_length=300)
    phone: str | None = Field(default=None, max_length=100)
    email: str | None = Field(default=None, max_length=320)
    motto: str | None = Field(default=None, max_length=300)


@router.put("/school")
def update_school(body: SchoolBody, actor: Actor = Depends(require("admin")), db: DbSession = Depends(get_db, scope="function")) -> dict:
    school = db.get(School, actor.school_id)
    email = _clean(body.email)
    if email and "@" not in email:
        raise invalid("Enter a valid email address, or leave it blank.")
    school.name = body.name.strip()
    school.tagline = _clean(body.tagline)
    school.address = _clean(body.address)
    school.phone = _clean(body.phone)
    school.contact_email = email
    school.motto = _clean(body.motto)
    audit(db, actor, school.id, "school.updated", "school", school.id)
    return _payload(school)


class LogoBody(BaseModel):
    data_base64: str = Field(max_length=3 * 1024 * 1024)


@router.put("/school/logo")
def upload_logo(body: LogoBody, actor: Actor = Depends(require("admin")), db: DbSession = Depends(get_db, scope="function")) -> dict:
    try:
        raw = base64.b64decode(body.data_base64, validate=True)
    except (binascii.Error, ValueError) as error:
        raise invalid("That file couldn't be read. Choose it again.") from error
    try:
        png = normalize_logo(raw)
    except LogoRejected as error:
        raise invalid(str(error)) from error
    school = db.get(School, actor.school_id)
    school.logo_png = png
    school.logo_updated_at = now()
    audit(db, actor, school.id, "school.logo_updated", "school", school.id)
    return _payload(school)


@router.delete("/school/logo")
def remove_logo(actor: Actor = Depends(require("admin")), db: DbSession = Depends(get_db, scope="function")) -> dict:
    school = db.get(School, actor.school_id)
    school.logo_png = None
    school.logo_updated_at = None
    audit(db, actor, school.id, "school.logo_removed", "school", school.id)
    return _payload(school)


@router.get("/school/logo")
def read_logo(actor: Actor = Depends(current_actor), db: DbSession = Depends(get_db, scope="function")) -> Response:
    data = logo_bytes(db, actor.school_id)
    if data is None:
        raise not_found("Logo")
    return Response(data, media_type="image/png", headers={"Cache-Control": "private, max-age=86400"})
