"""Email transport.

GISL_MAIL_BACKEND chooses how mail leaves the API:

  disabled (default)  nothing is queued; staff copy invitation links by hand
  smtp                any SMTP provider (Postmark, SES, Resend, Mailgun, Gmail…)
  file                writes each message to GISL_MAIL_DIR as .eml (development)

SMTP settings: GISL_SMTP_HOST, GISL_SMTP_PORT (587), GISL_SMTP_USERNAME,
GISL_SMTP_PASSWORD, GISL_SMTP_SECURITY (starttls | ssl | none) and
GISL_MAIL_FROM, for example "GISL Schools <results@school.example>".
Links in messages start with GISL_PUBLIC_URL, the web app's public address.
"""
from __future__ import annotations

import os
import smtplib
import ssl
import uuid
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

BACKENDS = ("disabled", "smtp", "file")


class MailNotConfigured(RuntimeError):
    pass


@dataclass(frozen=True)
class Mail:
    to: str
    subject: str
    text: str
    html: str | None = None


def backend() -> str:
    value = (os.getenv("GISL_MAIL_BACKEND") or "disabled").strip().lower()
    if value not in BACKENDS:
        raise MailNotConfigured(f"GISL_MAIL_BACKEND must be one of {', '.join(BACKENDS)}")
    return value


def enabled() -> bool:
    return backend() != "disabled" and bool(public_url())


def public_url() -> str | None:
    url = (os.getenv("GISL_PUBLIC_URL") or "").strip().rstrip("/")
    return url or None


def link(path: str) -> str:
    base = public_url()
    if not base:
        raise MailNotConfigured("Set GISL_PUBLIC_URL so emails can link to the school app")
    return base + path


def sender() -> str:
    value = (os.getenv("GISL_MAIL_FROM") or "").strip()
    if not value:
        raise MailNotConfigured("Set GISL_MAIL_FROM")
    return value


def _message(mail: Mail) -> EmailMessage:
    message = EmailMessage()
    message["From"] = sender()
    message["To"] = mail.to
    message["Subject"] = mail.subject
    domain = sender().rsplit("@", 1)[-1].strip(">") or None
    message["Message-ID"] = make_msgid(domain=domain)
    message.set_content(mail.text)
    if mail.html:
        message.add_alternative(mail.html, subtype="html")
    return message


def send(mail: Mail) -> None:
    """Deliver one message or raise. Accepted by SMTP counts as sent."""
    kind = backend()
    if kind == "disabled":
        raise MailNotConfigured("Email is disabled")
    message = _message(mail)
    if kind == "file":
        folder = Path(os.getenv("GISL_MAIL_DIR") or "mail-outbox")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{uuid.uuid4()}.eml").write_bytes(bytes(message))
        return

    host = os.getenv("GISL_SMTP_HOST")
    if not host:
        raise MailNotConfigured("Set GISL_SMTP_HOST")
    security = (os.getenv("GISL_SMTP_SECURITY") or "starttls").lower()
    port = int(os.getenv("GISL_SMTP_PORT") or (465 if security == "ssl" else 587))
    username = os.getenv("GISL_SMTP_USERNAME")
    password = os.getenv("GISL_SMTP_PASSWORD")
    context = ssl.create_default_context()
    if security == "ssl":
        client: smtplib.SMTP = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
    else:
        client = smtplib.SMTP(host, port, timeout=20)
    with client:
        if security == "starttls":
            client.starttls(context=context)
        if username:
            client.login(username, password or "")
        client.send_message(message)
