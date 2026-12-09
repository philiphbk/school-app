"""School details shown on reports, receipts and emails."""
from __future__ import annotations

import io
import uuid
from typing import Any

from PIL import Image, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from gisl_api.models import School

MAX_LOGO_BYTES = 2 * 1024 * 1024
MAX_LOGO_PIXELS = 25_000_000
LOGO_SIZE = 600


class LogoRejected(ValueError):
    pass


def profile(school: School) -> dict[str, Any]:
    """The school's details as frozen into a report snapshot."""
    return {
        "name": school.name,
        "tagline": school.tagline,
        "address": school.address,
        "phone": school.phone,
        "email": school.contact_email,
        "motto": school.motto,
        "has_logo": has_logo(school),
    }


def has_logo(school: School) -> bool:
    return school.logo_updated_at is not None


def logo_version(school: School) -> str | None:
    return str(int(school.logo_updated_at.timestamp())) if school.logo_updated_at else None


def normalize_logo(data: bytes) -> bytes:
    """Accept a PNG or JPEG, return a PNG no larger than LOGO_SIZE square."""
    if len(data) > MAX_LOGO_BYTES:
        raise LogoRejected("Use an image smaller than 2 MB.")
    try:
        with Image.open(io.BytesIO(data)) as probe:
            if probe.format not in ("PNG", "JPEG"):
                raise LogoRejected("Use a PNG or JPEG image.")
            width, height = probe.size
            if width * height > MAX_LOGO_PIXELS:
                raise LogoRejected("The image is too large. Use one under 5000 × 5000 pixels.")
            probe.verify()
        with Image.open(io.BytesIO(data)) as image:
            image = image.convert("RGBA")
            image.thumbnail((LOGO_SIZE, LOGO_SIZE))
            out = io.BytesIO()
            image.save(out, format="PNG", optimize=True)
            return out.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise LogoRejected("That file isn't an image we can read. Use a PNG or JPEG.") from error


def logo_bytes(db: DbSession, school_id: uuid.UUID) -> bytes | None:
    return db.scalar(select(School.logo_png).where(School.id == school_id))
