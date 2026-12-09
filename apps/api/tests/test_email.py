"""Email outbox: invitations, password recovery, release notices, retries."""
from __future__ import annotations

import email
import re
from datetime import timedelta
from email import policy

import pytest
from sqlalchemy import select, update

from gisl_api import mailer, outbox
from gisl_api.db import _sessionmaker_for
from gisl_api.main import app
from gisl_api.models import OutboxMessage
from gisl_api.security import now
from tests.conftest import Browser
from tests.journey import PASSWORD, accept, complete_class


@pytest.fixture
def mail(monkeypatch, tmp_path, database):
    monkeypatch.setenv("GISL_MAIL_BACKEND", "file")
    monkeypatch.setenv("GISL_MAIL_DIR", str(tmp_path))
    monkeypatch.setenv("GISL_MAIL_FROM", "GISL Schools <results@gisl.test>")
    monkeypatch.setenv("GISL_PUBLIC_URL", "https://results.gisl.test/")
    return tmp_path


def deliver(database_url: str) -> dict:
    with _sessionmaker_for(database_url)() as db:
        counts = outbox.deliver_due(db)
        db.commit()
    return counts


def inbox(folder) -> list[email.message.EmailMessage]:
    return [
        email.message_from_bytes(path.read_bytes(), policy=policy.default)
        for path in sorted(folder.glob("*.eml"), key=lambda p: p.stat().st_mtime)
    ]


def body(message) -> str:
    return message.get_body(preferencelist=("plain",)).get_content()


def rows(database_url: str) -> list[OutboxMessage]:
    with _sessionmaker_for(database_url)() as db:
        return list(db.scalars(select(OutboxMessage).order_by(OutboxMessage.created_at)))


def test_invitation_is_emailed_and_link_erased_after_sending(school, mail, database):
    admin = school["admin"]
    created = admin.ok(
        "post", "/staff/invitations", {"email": "new@gisl.test", "full_name": "New Teacher", "role": "teacher"}
    )
    assert created["emailed"] is True

    pending = admin.ok("get", "/setup")["pending_invitations"]
    assert pending[0]["delivery"]["status"] == "pending"

    assert deliver(database) == {"sent": 1, "retrying": 0, "failed": 0}
    [message] = inbox(mail)
    assert message["To"] == "new@gisl.test"
    assert message["Subject"] == "Your invitation to GISL Schools"
    link = f"https://results.gisl.test/invite/{created['token']}"
    assert link in body(message)
    assert "Mrs Admin has invited you" in body(message)
    assert link in message.get_body(preferencelist=("html",)).get_content()

    [row] = rows(database)
    assert row.status == "sent" and row.body_text is None and row.body_html is None
    assert admin.ok("get", "/setup")["pending_invitations"][0]["delivery"]["status"] == "sent"

    # The emailed link works once.
    accept(created["token"])
    assert Browser(app).post(f"/invitations/{created['token']}/accept", {"password": PASSWORD}).status_code == 404


def test_guardian_invitation_names_the_child(school, mail, database):
    pupil = school["pupils"]["GISL/001"]
    school["admin"].ok("post", f"/pupils/{pupil}/guardian-invitations", {"email": "mum@home.test", "full_name": "Mrs Okafor"})
    deliver(database)
    [message] = inbox(mail)
    assert "to see Ada's school reports" in body(message)
    guardians = school["admin"].ok("get", f"/pupils/{pupil}/guardians")
    assert guardians["email_enabled"] is True
    assert guardians["pending_invitations"][0]["delivery"]["status"] == "sent"


def test_failed_delivery_backs_off_then_gives_up_and_resend_rotates_link(school, mail, database, monkeypatch):
    admin = school["admin"]
    first = admin.ok("post", "/staff/invitations", {"email": "x@gisl.test", "full_name": "X", "role": "teacher"})

    def broken(_):
        raise ConnectionRefusedError("SMTP down")

    with monkeypatch.context() as patched:
        patched.setattr(mailer, "send", broken)
        for attempt in range(1, outbox.MAX_ATTEMPTS + 1):
            counts = deliver(database)
            [row] = rows(database)
            assert row.attempts == attempt
            if attempt < outbox.MAX_ATTEMPTS:
                assert counts["retrying"] == 1 and row.status == "pending"
                assert row.next_attempt_at > now() + outbox.RETRY_DELAYS[attempt - 1] - timedelta(seconds=5)
                assert deliver(database) == {"sent": 0, "retrying": 0, "failed": 0}  # not due yet
                with _sessionmaker_for(database)() as db:
                    db.execute(update(OutboxMessage).values(next_attempt_at=now()))
                    db.commit()
            else:
                assert counts["failed"] == 1
    [row] = rows(database)
    assert row.status == "failed" and row.body_text is None
    assert "SMTP down" in row.last_error

    listing = admin.ok("get", "/outbox?status=failed")
    assert listing["messages"][0]["can_retry"] is False
    assert admin.post(f"/outbox/{row.id}/retry").status_code == 409

    resent = admin.ok("post", f"/invitations/{first['id']}/resend")
    assert resent["token"] != first["token"] and resent["emailed"] is True
    deliver(database)
    [message] = inbox(mail)
    assert resent["token"] in body(message)
    assert Browser(app).get(f"/invitations/{first['token']}").status_code == 404
    accept(resent["token"])


def test_revoking_an_invitation_cancels_its_unsent_email(school, mail, database):
    admin = school["admin"]
    created = admin.ok("post", "/staff/invitations", {"email": "y@gisl.test", "full_name": "Y", "role": "teacher"})
    admin.ok("post", f"/invitations/{created['id']}/revoke")
    assert deliver(database)["sent"] == 0
    [row] = rows(database)
    assert row.status == "cancelled" and row.body_text is None
    assert inbox(mail) == []


def test_retry_of_failed_notice_without_secret(school, mail, database):
    admin = school["admin"]
    with _sessionmaker_for(database)() as db:
        message = outbox.enqueue(
            db,
            school_id=_school_id(db),
            kind="report_released",
            to="parent@home.test",
            draft=outbox.Draft("Subject", "Body", "<p>Body</p>"),
        )
        message.status = "failed"
        message_id = message.id
        db.commit()
    assert admin.ok("get", "/outbox")["messages"][0]["can_retry"] is True
    admin.ok("post", f"/outbox/{message_id}/retry")
    assert deliver(database)["sent"] == 1
    assert school["teacher"].get("/outbox").status_code == 403


def _school_id(db):
    from gisl_api.models import School

    return db.scalar(select(School.id).where(School.slug == "gisl"))


def test_password_reset_by_email(school, mail, database):
    browser = Browser(app)
    assert browser.ok("post", "/auth/password-reset", {"email": "nobody@gisl.test"}, status=202)["status"] == "sent_if_known"
    assert browser.ok("post", "/auth/password-reset", {"email": "Teacher@gisl.test"}, status=202)["status"] == "sent_if_known"
    deliver(database)
    [message] = inbox(mail)
    assert message["To"] == "teacher@gisl.test"
    token = re.search(r"/reset-password/([\w-]+)", body(message)).group(1)

    assert browser.ok("get", f"/auth/password-reset/{token}")["email"] == "teacher@gisl.test"
    assert browser.post(f"/auth/password-reset/{token}", {"password": "short"}).status_code == 422
    browser.ok("post", f"/auth/password-reset/{token}", {"password": "a brand new passphrase"})
    # Single use, old sessions signed out, new password works.
    assert browser.post(f"/auth/password-reset/{token}", {"password": "another new passphrase"}).status_code == 404
    assert school["teacher"].get("/auth/me").status_code == 401
    browser.ok("post", "/auth/login", {"email": "teacher@gisl.test", "password": "a brand new passphrase"})

    # At most three requests an hour per account.
    for _ in range(5):
        Browser(app).post("/auth/password-reset", {"email": "head@gisl.test"})
    assert deliver(database)["sent"] == 3


def test_password_reset_reports_when_email_is_off(school):
    assert Browser(app).ok("post", "/auth/password-reset", {"email": "teacher@gisl.test"}, status=202)["status"] == "unavailable"


def test_release_emails_verified_guardians_only(school, mail, database):
    admin, head = school["admin"], school["head"]
    ada, bola = school["pupils"]["GISL/001"], school["pupils"]["GISL/002"]
    token = admin.ok("post", f"/pupils/{ada}/guardian-invitations", {"email": "mum@home.test", "full_name": "Mrs Okafor"})["token"]
    accept(token)
    revoked = admin.ok("post", f"/pupils/{bola}/guardian-invitations", {"email": "dad@home.test", "full_name": "Mr Adeyemi"})["token"]
    accept(revoked)
    link = admin.ok("get", f"/pupils/{bola}/guardians")["guardians"][0]["link_id"]
    admin.ok("post", f"/guardian-links/{link}/revoke")
    deliver(database)
    for path in mail.glob("*.eml"):
        path.unlink()

    complete_class(school)
    release = head.ok("post", f"/results/{school['p4']}/approve", {"term_id": school["term"]})
    published = head.ok("post", f"/releases/{release['id']}/publish", {"expected_reports": release["report_count"]})
    assert published["guardians_emailed"] == 1
    deliver(database)
    [message] = inbox(mail)
    assert message["To"] == "mum@home.test"
    assert message["Subject"] == "Ada's First term report is ready"
    assert "https://results.gisl.test/family" in body(message)
    # No marks in the email.
    assert not re.search(r"\b\d{2}(\.\d)?\b", body(message))
