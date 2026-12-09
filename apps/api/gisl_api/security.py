"""Passwords, sessions, CSRF and the role checks every route uses.

Identity comes only from the server-side session named by an HttpOnly
cookie. Each session is bound to one school; every query is scoped to it.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from gisl_api.db import get_db
from gisl_api.models import (
    GuardianPupilLink,
    SchoolMembership,
    Session,
    TeacherAssignment,
    User,
)

SESSION_COOKIE = "gisl_session"
CSRF_COOKIE = "gisl_csrf"
CSRF_HEADER = "x-csrf-token"
SESSION_LIFETIME = timedelta(hours=12)
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

STAFF_ROLES = {"admin", "coordinator", "approver", "teacher", "bursar"}


def now() -> datetime:
    return datetime.now(UTC)


# Passwords -----------------------------------------------------------------

_SCRYPT = {"n": 2**15, "r": 8, "p": 1, "maxmem": 64 * 1024 * 1024}
MIN_PASSWORD_LENGTH = 10


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        # Spend comparable time so missing accounts are not obvious.
        hashlib.scrypt(password.encode(), salt=b"0" * 16, dklen=32, **_SCRYPT)
        return False
    _, salt_b64, digest_b64 = stored.split("$")
    digest = hashlib.scrypt(
        password.encode(), salt=base64.b64decode(salt_b64), dklen=32, **_SCRYPT
    )
    return hmac.compare_digest(digest, base64.b64decode(digest_b64))


def validate_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Use a password of at least {MIN_PASSWORD_LENGTH} characters.",
        )


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# Sessions ------------------------------------------------------------------


def cookie_secure() -> bool:
    return os.getenv("GISL_COOKIE_SECURE", "true").lower() != "false"


def start_session(db: DbSession, response: Response, user: User, school_id: uuid.UUID) -> None:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    db.add(
        Session(
            token_hash=token_hash(token),
            user_id=user.id,
            school_id=school_id,
            csrf_token=csrf,
            expires_at=now() + SESSION_LIFETIME,
        )
    )
    max_age = int(SESSION_LIFETIME.total_seconds())
    secure = cookie_secure()
    response.set_cookie(
        SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=secure, samesite="lax", path="/"
    )
    response.set_cookie(
        CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=secure, samesite="lax", path="/"
    )


def end_session(db: DbSession, request: Request, response: Response) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        row = db.get(Session, token_hash(token))
        if row and row.revoked_at is None:
            row.revoked_at = now()
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def revoke_user_sessions(db: DbSession, user_id: uuid.UUID) -> None:
    for row in db.scalars(
        select(Session).where(Session.user_id == user_id, Session.revoked_at.is_(None))
    ):
        row.revoked_at = now()


# Login throttling ----------------------------------------------------------

LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_MAX_FAILURES = 5


def login_blocked(db: DbSession, email: str) -> bool:
    from gisl_api.models import LoginAttempt

    failures = db.scalar(
        select(func.count())
        .select_from(LoginAttempt)
        .where(
            LoginAttempt.email == email,
            LoginAttempt.succeeded.is_(False),
            LoginAttempt.attempted_at > now() - LOGIN_WINDOW,
        )
    )
    return (failures or 0) >= LOGIN_MAX_FAILURES


# Current user --------------------------------------------------------------


@dataclass
class Actor:
    user: User
    school_id: uuid.UUID
    roles: set[str] = field(default_factory=set)

    @property
    def id(self) -> uuid.UUID:
        return self.user.id

    def has(self, *roles: str) -> bool:
        return bool(self.roles.intersection(roles))

    @property
    def is_staff(self) -> bool:
        return bool(self.roles & STAFF_ROLES)


def _unauthorized() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.")


def current_actor(request: Request, db: DbSession = Depends(get_db, scope="function")) -> Actor:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise _unauthorized()
    session = db.get(Session, token_hash(token))
    if session is None or session.revoked_at is not None or session.expires_at <= now():
        raise _unauthorized()
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        raise _unauthorized()

    if request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not hmac.compare_digest(sent, session.csrf_token):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "The request could not be verified.")

    roles = set(
        db.scalars(
            select(SchoolMembership.role).where(
                SchoolMembership.user_id == user.id,
                SchoolMembership.school_id == session.school_id,
                SchoolMembership.revoked_at.is_(None),
            )
        )
    )
    if not roles:
        raise _unauthorized()
    return Actor(user=user, school_id=session.school_id, roles=roles)


def require(*roles: str):
    """Dependency: the actor holds at least one of the given roles."""

    def check(actor: Actor = Depends(current_actor)) -> Actor:
        if not actor.has(*roles):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You don't have access to this.")
        return actor

    return check


def forbidden() -> HTTPException:
    return HTTPException(status.HTTP_403_FORBIDDEN, "You don't have access to this.")


def not_found(what: str = "Record") -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found.")


# Resource checks -----------------------------------------------------------


def teacher_can_edit(
    db: DbSession,
    actor: Actor,
    term_id: uuid.UUID,
    class_group_id: uuid.UUID,
    subject_id: uuid.UUID,
) -> bool:
    if actor.has("admin", "coordinator"):
        return True
    if not actor.has("teacher"):
        return False
    return (
        db.scalar(
            select(TeacherAssignment.id).where(
                TeacherAssignment.school_id == actor.school_id,
                TeacherAssignment.term_id == term_id,
                TeacherAssignment.class_group_id == class_group_id,
                TeacherAssignment.user_id == actor.id,
                (TeacherAssignment.subject_id == subject_id)
                | TeacherAssignment.subject_id.is_(None),
            )
        )
        is not None
    )


def is_class_teacher(
    db: DbSession, actor: Actor, term_id: uuid.UUID, class_group_id: uuid.UUID
) -> bool:
    return (
        db.scalar(
            select(TeacherAssignment.id).where(
                TeacherAssignment.school_id == actor.school_id,
                TeacherAssignment.term_id == term_id,
                TeacherAssignment.class_group_id == class_group_id,
                TeacherAssignment.user_id == actor.id,
                TeacherAssignment.is_class_teacher.is_(True),
            )
        )
        is not None
    )


def guardian_pupil_ids(db: DbSession, actor: Actor) -> list[uuid.UUID]:
    if not actor.has("guardian"):
        return []
    return list(
        db.scalars(
            select(GuardianPupilLink.pupil_id).where(
                GuardianPupilLink.user_id == actor.id,
                GuardianPupilLink.school_id == actor.school_id,
                GuardianPupilLink.revoked_at.is_(None),
            )
        )
    )
