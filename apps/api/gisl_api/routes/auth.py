from __future__ import annotations

import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from gisl_api import mailer, outbox, school_profile
from gisl_api.common import audit, normalize_email, pupil_name
from gisl_api.db import get_db
from gisl_api.models import (
    GuardianPupilLink,
    Invitation,
    LoginAttempt,
    PasswordReset,
    Pupil,
    School,
    SchoolMembership,
    User,
)
from gisl_api.security import (
    Actor,
    current_actor,
    end_session,
    hash_password,
    login_blocked,
    now,
    revoke_user_sessions,
    start_session,
    token_hash,
    validate_new_password,
    verify_password,
)

router = APIRouter(tags=["auth"])

INVITATION_LIFETIME = timedelta(days=14)


class LoginBody(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)
    school_slug: str | None = None


def me_payload(db: DbSession, actor: Actor) -> dict:
    school = db.get(School, actor.school_id)
    return {
        "user": {"id": str(actor.id), "email": actor.user.email, "full_name": actor.user.full_name},
        "school": {
            "id": str(school.id),
            "name": school.name,
            "slug": school.slug,
            "logo_version": school_profile.logo_version(school),
        },
        "roles": sorted(actor.roles),
    }


@router.post("/auth/login")
def login(body: LoginBody, response: Response, db: DbSession = Depends(get_db, scope="function")) -> dict:
    email = normalize_email(body.email)
    failed = HTTPException(status.HTTP_401_UNAUTHORIZED, "Check your email and password and try again.")
    if login_blocked(db, email):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many attempts. Wait 15 minutes, or ask your school administrator to reset your access.",
        )

    user = db.scalar(select(User).where(func.lower(User.email) == email))
    ok = verify_password(body.password, user.password_hash if user else None)
    if not ok or user is None or not user.is_active:
        db.add(LoginAttempt(email=email, succeeded=False))
        db.commit()
        raise failed

    memberships = db.execute(
        select(SchoolMembership.school_id, School.slug)
        .join(School, School.id == SchoolMembership.school_id)
        .where(SchoolMembership.user_id == user.id, SchoolMembership.revoked_at.is_(None))
    ).all()
    schools = {slug: school_id for school_id, slug in memberships}
    if not schools:
        db.add(LoginAttempt(email=email, succeeded=False))
        db.commit()
        raise failed
    if body.school_slug:
        if body.school_slug not in schools:
            raise failed
        school_id = schools[body.school_slug]
    elif len(schools) == 1:
        school_id = next(iter(schools.values()))
    else:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"message": "Choose a school.", "schools": sorted(schools)},
        )

    db.add(LoginAttempt(email=email, succeeded=True))
    start_session(db, response, user, school_id)
    audit(db, None, school_id, "auth.login", "user", user.id)
    db.flush()
    roles = set(
        db.scalars(
            select(SchoolMembership.role).where(
                SchoolMembership.user_id == user.id,
                SchoolMembership.school_id == school_id,
                SchoolMembership.revoked_at.is_(None),
            )
        )
    )
    return me_payload(db, Actor(user=user, school_id=school_id, roles=roles))


@router.post("/auth/logout")
def logout(request: Request, response: Response, db: DbSession = Depends(get_db, scope="function")) -> dict:
    end_session(db, request, response)
    return {"status": "signed_out"}


@router.get("/auth/me")
def me(actor: Actor = Depends(current_actor), db: DbSession = Depends(get_db, scope="function")) -> dict:
    return me_payload(db, actor)


class PasswordBody(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


@router.post("/auth/password")
def change_password(
    body: PasswordBody,
    response: Response,
    actor: Actor = Depends(current_actor),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    if not verify_password(body.current_password, actor.user.password_hash):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Your current password is incorrect.")
    validate_new_password(body.new_password)
    actor.user.password_hash = hash_password(body.new_password)
    revoke_user_sessions(db, actor.id)
    start_session(db, response, actor.user, actor.school_id)
    audit(db, actor, actor.school_id, "auth.password_changed", "user", actor.id)
    return {"status": "changed"}


# Invitations ---------------------------------------------------------------


def _open_invitation(db: DbSession, token: str) -> Invitation:
    invitation = db.scalar(select(Invitation).where(Invitation.token_hash == token_hash(token)))
    if (
        invitation is None
        or invitation.accepted_at is not None
        or invitation.revoked_at is not None
        or invitation.expires_at <= now()
    ):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "This invitation is no longer valid. Ask the school to send a new one.",
        )
    return invitation


@router.get("/invitations/{token}")
def read_invitation(token: str, db: DbSession = Depends(get_db, scope="function")) -> dict:
    invitation = _open_invitation(db, token)
    school = db.get(School, invitation.school_id)
    existing = db.scalar(
        select(User).where(User.email == invitation.email, User.password_hash.is_not(None))
    )
    pupil = db.get(Pupil, invitation.pupil_id) if invitation.pupil_id else None
    return {
        "email": invitation.email,
        "full_name": invitation.full_name,
        "role": invitation.role,
        "school": school.name,
        "pupil": pupil.first_name if pupil else None,
        "has_account": existing is not None,
    }


class AcceptBody(BaseModel):
    password: str = Field(max_length=200)


@router.post("/invitations/{token}/accept")
def accept_invitation(
    token: str, body: AcceptBody, response: Response, db: DbSession = Depends(get_db, scope="function")
) -> dict:
    invitation = _open_invitation(db, token)
    user = db.scalar(select(User).where(User.email == invitation.email))
    if user and user.password_hash:
        if not verify_password(body.password, user.password_hash):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "Enter the password you already use with GISL Schools.",
            )
    else:
        validate_new_password(body.password)
        if user is None:
            user = User(email=invitation.email, full_name=invitation.full_name)
            db.add(user)
        user.password_hash = hash_password(body.password)
        user.is_active = True
        db.flush()

    has_role = db.scalar(
        select(SchoolMembership.id).where(
            SchoolMembership.user_id == user.id,
            SchoolMembership.school_id == invitation.school_id,
            SchoolMembership.role == invitation.role,
            SchoolMembership.revoked_at.is_(None),
        )
    )
    if not has_role:
        db.add(SchoolMembership(school_id=invitation.school_id, user_id=user.id, role=invitation.role))

    if invitation.role == "guardian":
        linked = db.scalar(
            select(GuardianPupilLink.id).where(
                GuardianPupilLink.user_id == user.id,
                GuardianPupilLink.pupil_id == invitation.pupil_id,
                GuardianPupilLink.revoked_at.is_(None),
            )
        )
        if not linked:
            db.add(
                GuardianPupilLink(
                    school_id=invitation.school_id,
                    user_id=user.id,
                    pupil_id=invitation.pupil_id,
                    verified_at=now(),
                    created_by=invitation.created_by,
                )
            )

    invitation.accepted_at = now()
    db.flush()
    start_session(db, response, user, invitation.school_id)
    audit(
        db,
        None,
        invitation.school_id,
        "invitation.accepted",
        "invitation",
        invitation.id,
        user_id=user.id,
        role=invitation.role,
    )
    roles = set(
        db.scalars(
            select(SchoolMembership.role).where(
                SchoolMembership.user_id == user.id,
                SchoolMembership.school_id == invitation.school_id,
                SchoolMembership.revoked_at.is_(None),
            )
        )
    )
    return me_payload(db, Actor(user=user, school_id=invitation.school_id, roles=roles))


def _send_invitation_email(db: DbSession, actor: Actor, invitation: Invitation, token: str) -> bool:
    if not mailer.enabled():
        return False
    pupil = db.get(Pupil, invitation.pupil_id) if invitation.pupil_id else None
    school = db.get(School, invitation.school_id)
    message = outbox.enqueue(
        db,
        school_id=invitation.school_id,
        kind="invitation",
        to=invitation.email,
        draft=outbox.invitation_draft(
            school=school.name,
            full_name=invitation.full_name,
            inviter=actor.user.full_name,
            role=invitation.role,
            token=token,
            expires_at=invitation.expires_at,
            child=pupil.first_name if pupil else None,
        ),
        related_type="invitation",
        related_id=invitation.id,
    )
    return message is not None


def create_invitation(
    db: DbSession,
    actor: Actor,
    *,
    email: str,
    full_name: str,
    role: str,
    pupil: Pupil | None = None,
) -> tuple[Invitation, str, bool]:
    """Create a single-use invitation and email it when email is set up.

    Returns the invitation, its token (shown once, for copying) and whether
    an email was queued.
    """
    token = secrets.token_urlsafe(32)
    invitation = Invitation(
        school_id=actor.school_id,
        email=normalize_email(email),
        full_name=full_name.strip(),
        role=role,
        pupil_id=pupil.id if pupil else None,
        token_hash=token_hash(token),
        created_by=actor.id,
        expires_at=now() + INVITATION_LIFETIME,
    )
    db.add(invitation)
    db.flush()
    emailed = _send_invitation_email(db, actor, invitation, token)
    audit(
        db,
        actor,
        actor.school_id,
        "invitation.created",
        "invitation",
        invitation.id,
        role=role,
        pupil=pupil_name(pupil) if pupil else None,
        emailed=emailed,
    )
    return invitation, token, emailed


def resend_invitation(db: DbSession, actor: Actor, invitation: Invitation) -> tuple[str, bool]:
    """Issue a fresh link for an open invitation; the old link stops working."""
    if invitation.accepted_at is not None or invitation.revoked_at is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This invitation has already been used or revoked.")
    token = secrets.token_urlsafe(32)
    invitation.token_hash = token_hash(token)
    invitation.expires_at = now() + INVITATION_LIFETIME
    outbox.cancel_for(db, invitation.id)
    db.flush()
    emailed = _send_invitation_email(db, actor, invitation, token)
    audit(db, actor, actor.school_id, "invitation.resent", "invitation", invitation.id, emailed=emailed)
    return token, emailed


def invitation_payload(invitation: Invitation, token: str, emailed: bool) -> dict:
    return {
        "id": str(invitation.id),
        "token": token,
        "expires_at": invitation.expires_at.isoformat(),
        "emailed": emailed,
        "email": invitation.email,
    }


# Password recovery ---------------------------------------------------------

RESET_LIFETIME = timedelta(hours=1)
RESETS_PER_HOUR = 3


class ResetRequestBody(BaseModel):
    email: str = Field(max_length=320)


@router.post("/auth/password-reset", status_code=202)
def request_password_reset(body: ResetRequestBody, db: DbSession = Depends(get_db, scope="function")) -> dict:
    """Always answers the same way, so it can't reveal who has an account."""
    if not mailer.enabled():
        return {"status": "unavailable"}
    email = normalize_email(body.email)
    user = db.scalar(select(User).where(func.lower(User.email) == email, User.is_active.is_(True)))
    membership = None
    if user is not None:
        membership = db.scalar(
            select(SchoolMembership)
            .where(SchoolMembership.user_id == user.id, SchoolMembership.revoked_at.is_(None))
            .order_by(SchoolMembership.created_at)
            .limit(1)
        )
    if user is None or membership is None or user.password_hash is None:
        return {"status": "sent_if_known"}
    recent = db.scalar(
        select(func.count(PasswordReset.id)).where(
            PasswordReset.user_id == user.id, PasswordReset.created_at > now() - timedelta(hours=1)
        )
    )
    if recent >= RESETS_PER_HOUR:
        return {"status": "sent_if_known"}
    token = secrets.token_urlsafe(32)
    reset = PasswordReset(user_id=user.id, token_hash=token_hash(token), expires_at=now() + RESET_LIFETIME)
    db.add(reset)
    db.flush()
    school = db.get(School, membership.school_id)
    outbox.enqueue(
        db,
        school_id=school.id,
        kind="password_reset",
        to=user.email,
        draft=outbox.password_reset_draft(school=school.name, full_name=user.full_name, token=token),
        related_type="password_reset",
        related_id=reset.id,
    )
    audit(db, None, school.id, "auth.password_reset_requested", "user", user.id)
    return {"status": "sent_if_known"}


def _open_reset(db: DbSession, token: str) -> PasswordReset:
    reset = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == token_hash(token)))
    if reset is None or reset.used_at is not None or reset.expires_at <= now():
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "This reset link has expired or was already used. Ask for a new one."
        )
    return reset


@router.get("/auth/password-reset/{token}")
def read_password_reset(token: str, db: DbSession = Depends(get_db, scope="function")) -> dict:
    reset = _open_reset(db, token)
    return {"email": db.get(User, reset.user_id).email}


class ResetBody(BaseModel):
    password: str = Field(max_length=200)


@router.post("/auth/password-reset/{token}")
def complete_password_reset(token: str, body: ResetBody, db: DbSession = Depends(get_db, scope="function")) -> dict:
    reset = _open_reset(db, token)
    validate_new_password(body.password)
    user = db.get(User, reset.user_id)
    user.password_hash = hash_password(body.password)
    for other in db.scalars(
        select(PasswordReset).where(PasswordReset.user_id == user.id, PasswordReset.used_at.is_(None))
    ):
        other.used_at = now()
    revoke_user_sessions(db, user.id)
    for school_id in set(
        db.scalars(
            select(SchoolMembership.school_id).where(
                SchoolMembership.user_id == user.id, SchoolMembership.revoked_at.is_(None)
            )
        )
    ):
        audit(db, None, school_id, "auth.password_reset", "user", user.id)
    return {"status": "changed", "email": user.email}
