"""Transactional outbox for email.

A message is queued in the same database transaction as the change it
describes, so a rolled-back request sends nothing. A worker thread in the
API process delivers due messages with SELECT … FOR UPDATE SKIP LOCKED, so
several API instances never send the same message twice at once. Delivery
is at least once: a crash after the provider accepts a message but before
the commit can repeat it.
"""
from __future__ import annotations

import logging
import os
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from gisl_api import mailer
from gisl_api.database import database_url
from gisl_api.models import OutboxMessage
from gisl_api.security import now

logger = logging.getLogger(__name__)

# Delay after each failed attempt; the attempt after the last delay is final.
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15), timedelta(hours=1), timedelta(hours=4))
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
# Bodies of these kinds carry a single-use link; never keep them after delivery ends.
SECRET_KINDS = {"invitation", "password_reset"}


@dataclass(frozen=True)
class Draft:
    subject: str
    text: str
    html: str


def enqueue(
    db: DbSession,
    *,
    school_id: uuid.UUID,
    kind: str,
    to: str,
    draft: Draft,
    related_type: str | None = None,
    related_id: uuid.UUID | None = None,
) -> OutboxMessage | None:
    """Queue an email in the caller's transaction. Returns None when email is off."""
    if not mailer.enabled():
        return None
    message = OutboxMessage(
        school_id=school_id,
        kind=kind,
        to_email=to,
        subject=draft.subject[:200],
        body_text=draft.text,
        body_html=draft.html,
        related_type=related_type,
        related_id=related_id,
        next_attempt_at=now(),
    )
    db.add(message)
    db.flush()
    return message


def _erase(message: OutboxMessage) -> None:
    message.body_text = None
    message.body_html = None


def _finish(message: OutboxMessage, status: str) -> None:
    message.status = status
    if status == "sent" or message.kind in SECRET_KINDS:
        _erase(message)


def deliver_due(db: DbSession, limit: int = 20) -> dict[str, int]:
    """Send messages that are due. The caller commits."""
    counts = {"sent": 0, "retrying": 0, "failed": 0}
    due = db.scalars(
        select(OutboxMessage)
        .where(OutboxMessage.status == "pending", OutboxMessage.next_attempt_at <= now())
        .order_by(OutboxMessage.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).all()
    for message in due:
        if message.body_text is None:
            message.status = "failed"
            message.last_error = "The message body is no longer available."
            counts["failed"] += 1
            continue
        message.attempts += 1
        try:
            mailer.send(mailer.Mail(message.to_email, message.subject, message.body_text, message.body_html))
        except Exception as error:  # noqa: BLE001 - any provider error is retried
            message.last_error = f"{type(error).__name__}: {str(error)[:400]}"
            if message.attempts >= MAX_ATTEMPTS:
                _finish(message, "failed")
                counts["failed"] += 1
            else:
                message.next_attempt_at = now() + RETRY_DELAYS[message.attempts - 1]
                counts["retrying"] += 1
            logger.warning("Email %s attempt %s failed (%s)", message.id, message.attempts, type(error).__name__)
        else:
            message.sent_at = now()
            message.last_error = None
            _finish(message, "sent")
            counts["sent"] += 1
    return counts


def cancel_for(db: DbSession, related_id: uuid.UUID) -> None:
    """Stop unsent messages about a record, for example a revoked invitation."""
    for message in db.scalars(
        select(OutboxMessage).where(OutboxMessage.related_id == related_id, OutboxMessage.status == "pending")
    ):
        _finish(message, "cancelled")


def latest_for(db: DbSession, related_ids: list[uuid.UUID]) -> dict[uuid.UUID, OutboxMessage]:
    if not related_ids:
        return {}
    rows = db.scalars(
        select(OutboxMessage)
        .where(OutboxMessage.related_id.in_(related_ids))
        .order_by(OutboxMessage.created_at)
    ).all()
    return {row.related_id: row for row in rows}


def delivery_summary(message: OutboxMessage | None) -> dict | None:
    if message is None:
        return None
    return {
        "status": message.status,
        "attempts": message.attempts,
        "sent_at": message.sent_at.isoformat() if message.sent_at else None,
        "next_attempt_at": message.next_attempt_at.isoformat() if message.status == "pending" else None,
        "last_error": message.last_error,
    }


# Worker --------------------------------------------------------------------

_worker: threading.Thread | None = None
_stop = threading.Event()


def _run(interval: float) -> None:
    from gisl_api.db import _sessionmaker_for

    while not _stop.wait(interval):
        url = database_url()
        if not url:
            continue
        try:
            with _sessionmaker_for(url)() as db:
                counts = deliver_due(db)
                db.commit()
            if any(counts.values()):
                logger.info("Email outbox: %s", counts)
        except Exception:  # noqa: BLE001 - keep the worker alive
            logger.exception("Email outbox run failed")


def start_worker() -> None:
    """Start delivery in this process unless email is off or GISL_OUTBOX_WORKER=off."""
    global _worker
    if _worker or not mailer.enabled() or os.getenv("GISL_OUTBOX_WORKER", "on").lower() == "off":
        return
    interval = float(os.getenv("GISL_OUTBOX_INTERVAL_SECONDS") or 10)
    _stop.clear()
    _worker = threading.Thread(target=_run, args=(interval,), name="email-outbox", daemon=True)
    _worker.start()


def stop_worker() -> None:
    global _worker
    _stop.set()
    if _worker:
        _worker.join(timeout=5)
    _worker = None


# Messages ------------------------------------------------------------------

ROLE_LABELS = {
    "admin": "an administrator",
    "coordinator": "the results coordinator",
    "approver": "an approver",
    "teacher": "a teacher",
    "guardian": "a parent or guardian",
}


def _html(paragraphs: list[str], button: tuple[str, str] | None = None, footer: str | None = None) -> str:
    parts = [f"<p>{escape(p)}</p>" for p in paragraphs]
    if button:
        label, url = button
        parts.append(
            f'<p><a href="{escape(url)}" style="display:inline-block;padding:12px 18px;background:#793d3d;'
            f'color:#ffffff;text-decoration:none;border-radius:6px;font-weight:bold">{escape(label)}</a></p>'
            f'<p style="font-size:13px;color:#625a58">Or paste this address into your browser:<br>{escape(url)}</p>'
        )
    if footer:
        parts.append(f'<p style="font-size:13px;color:#625a58">{escape(footer)}</p>')
    return (
        '<!doctype html><html><body style="font-family:Arial,sans-serif;font-size:16px;line-height:1.5;'
        'color:#211b1b;max-width:560px;margin:0 auto;padding:16px">' + "".join(parts) + "</body></html>"
    )


def _date(value: datetime) -> str:
    return value.strftime("%-d %B %Y")


def invitation_draft(
    *, school: str, full_name: str, inviter: str, role: str, token: str, expires_at: datetime, child: str | None
) -> Draft:
    url = mailer.link(f"/invite/{token}")
    purpose = (
        f"to see {child}'s school reports" if role == "guardian" and child else f"as {ROLE_LABELS.get(role, role)}"
    )
    intro = f"{inviter} has invited you to {school}'s results workspace {purpose}."
    action = "Open the link below to choose your password and sign in."
    footer = f"The link works once and expires on {_date(expires_at)}. If you weren't expecting this, ignore this email."
    text = f"Hello {full_name},\n\n{intro}\n\n{action}\n\n{url}\n\n{footer}\n"
    return Draft(
        subject=f"Your invitation to {school}",
        text=text,
        html=_html([f"Hello {full_name},", intro, action], ("Accept invitation", url), footer),
    )


def password_reset_draft(*, school: str, full_name: str, token: str) -> Draft:
    url = mailer.link(f"/reset-password/{token}")
    intro = f"Someone asked to reset the password for your {school} account."
    footer = "The link works once and expires in one hour. If you didn't ask for this, ignore this email; your password stays the same."
    text = f"Hello {full_name},\n\n{intro}\n\nChoose a new password here:\n\n{url}\n\n{footer}\n"
    return Draft(
        subject=f"Reset your {school} password",
        text=text,
        html=_html([f"Hello {full_name},", intro], ("Choose a new password", url), footer),
    )


def report_released_draft(*, school: str, full_name: str, child: str, term: str, correction: bool) -> Draft:
    url = mailer.link("/family")
    if correction:
        intro = f"{school} has released a corrected {term} report for {child}. It replaces the earlier report."
    else:
        intro = f"{child}'s {term} report from {school} is ready."
    action = "Sign in to read it, print it or download a PDF, and to confirm you've received it."
    text = f"Hello {full_name},\n\n{intro}\n\n{action}\n\n{url}\n"
    subject = f"{child}'s corrected {term} report" if correction else f"{child}'s {term} report is ready"
    return Draft(subject=subject, text=text, html=_html([f"Hello {full_name},", intro, action], ("Open report", url)))
