"""Guardian fee views, online payment through Paystack, and the webhook.

A payment becomes a receipt only after the API itself asks Paystack about
the transaction and the amount, currency and reference match. The browser
return and the signed webhook both lead to settle(), which holds a row lock
on the attempt; the unique provider reference on payments makes a second
receipt impossible either way.
"""
from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from gisl_api import fees, mailer, paystack
from gisl_api.common import audit, conflict, invalid
from gisl_api.db import get_db
from gisl_api.models import Invoice, OnlinePayment, Payment, ProviderEvent, Pupil
from gisl_api.routes.fees import account, receipt_response
from gisl_api.security import Actor, guardian_pupil_ids, not_found, require

router = APIRouter(tags=["payments"])
guardian = require("guardian")
logger = logging.getLogger(__name__)
MIN_ONLINE_KOBO = 100_00  # ₦100
MAX_WEBHOOK_BYTES = 64 * 1024


def settle(db: DbSession, attempt: OnlinePayment) -> str:
    """Verify an attempt with Paystack and record it. Caller holds the row lock."""
    if attempt.status != "initialized":
        return "duplicate" if attempt.payment_id else attempt.status
    try:
        verified = paystack.verify(attempt.reference)
    except paystack.PaystackError as error:
        logger.warning("Paystack verify failed for %s (%s)", attempt.reference, error)
        return "unreachable"
    return fees.apply_verified(db, attempt, verified)


# Guardian views ------------------------------------------------------------


def _linked(db: DbSession, actor: Actor, pupil_id: uuid.UUID) -> Pupil:
    if pupil_id not in guardian_pupil_ids(db, actor):
        raise not_found("Child")
    return db.get(Pupil, pupil_id)


@router.get("/family/children/{pupil_id}/fees")
def child_fees(pupil_id: uuid.UUID, actor: Actor = Depends(guardian), db: DbSession = Depends(get_db, scope="function")) -> dict:
    pupil = _linked(db, actor, pupil_id)
    data = account(db, pupil)
    for payment in data["payments"]:
        payment.pop("recorded_by", None)
    return {
        "pupil": {"id": str(pupil.id), "name": f"{pupil.first_name} {pupil.last_name}", "first_name": pupil.first_name},
        "online": paystack.enabled() and mailer.public_url() is not None,
        **data,
    }


class PayBody(BaseModel):
    amount_kobo: int | None = Field(default=None, gt=0)


@router.post("/family/invoices/{invoice_id}/pay", status_code=201)
def start_payment(
    invoice_id: uuid.UUID, body: PayBody, actor: Actor = Depends(guardian), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    invoice = db.get(Invoice, invoice_id)
    if invoice is None or invoice.school_id != actor.school_id or invoice.pupil_id not in guardian_pupil_ids(db, actor):
        raise not_found("Invoice")
    if not paystack.enabled() or not mailer.public_url():
        raise conflict("The school hasn't set up online payment. Pay at the school office.")
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice.id).with_for_update())
    if invoice.voided_at:
        raise conflict("This invoice has been cancelled.")
    balance = invoice.total_kobo - fees.paid_by_invoice(db, [invoice.id]).get(invoice.id, 0)
    if balance <= 0:
        raise conflict("This invoice is already paid.")
    amount = body.amount_kobo or balance
    if amount > balance:
        raise invalid(f"You can pay at most {fees.naira(balance)} on this invoice.")
    if amount < min(MIN_ONLINE_KOBO, balance):
        raise invalid(f"Pay at least {fees.naira(MIN_ONLINE_KOBO)} online.")
    attempt = OnlinePayment(
        school_id=actor.school_id,
        invoice_id=invoice.id,
        user_id=actor.id,
        reference=f"GISL-{uuid.uuid4().hex[:24].upper()}",
        amount_kobo=amount,
    )
    db.add(attempt)
    db.flush()
    try:
        started = paystack.initialize(
            email=actor.user.email,
            amount_kobo=amount,
            reference=attempt.reference,
            callback_url=mailer.link(f"/family/payments/{attempt.reference}"),
            metadata={"invoice": invoice.number, "school": str(actor.school_id)},
        )
    except paystack.PaystackError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"Paystack couldn't start the payment: {error}") from error
    attempt.authorization_url = started.get("authorization_url")
    if not attempt.authorization_url:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Paystack didn't return a payment page. Try again.")
    audit(db, actor, actor.school_id, "payment.online_started", "online_payment", attempt.id, invoice=invoice.number, amount_kobo=amount)
    return {"reference": attempt.reference, "authorization_url": attempt.authorization_url}


@router.get("/family/payments/{reference}")
def payment_status(reference: str, actor: Actor = Depends(guardian), db: DbSession = Depends(get_db, scope="function")) -> dict:
    """Called when Paystack sends the guardian back. Verifies before showing success."""
    attempt = db.scalar(
        select(OnlinePayment)
        .where(OnlinePayment.reference == reference, OnlinePayment.school_id == actor.school_id)
        .with_for_update()
    )
    if attempt is None or attempt.user_id != actor.id:
        raise not_found("Payment")
    settle(db, attempt)
    invoice = db.get(Invoice, attempt.invoice_id)
    payment = db.get(Payment, attempt.payment_id) if attempt.payment_id else None
    return {
        "reference": attempt.reference,
        "status": attempt.status,
        "amount_kobo": attempt.amount_kobo,
        "invoice": {"number": invoice.number, "title": invoice.title},
        "pupil_id": str(invoice.pupil_id),
        "payment": {"id": str(payment.id), "receipt_number": payment.receipt_number} if payment else None,
    }


@router.get("/family/payments/{payment_id}/receipt.pdf")
def family_receipt(payment_id: uuid.UUID, actor: Actor = Depends(guardian), db: DbSession = Depends(get_db, scope="function")) -> Response:
    payment = db.get(Payment, payment_id)
    if payment is None or payment.school_id != actor.school_id or payment.pupil_id not in guardian_pupil_ids(db, actor):
        raise not_found("Receipt")
    return receipt_response(db, payment)


# Webhook -------------------------------------------------------------------


@router.post("/webhooks/paystack")
async def paystack_webhook(request: Request, db: DbSession = Depends(get_db, scope="function")) -> dict:
    raw = await request.body()
    if len(raw) > MAX_WEBHOOK_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Too large")
    valid = paystack.signature_valid(raw, request.headers.get("x-paystack-signature"))
    try:
        body = json.loads(raw)
    except ValueError:
        body = {}
    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    reference = data.get("reference") if isinstance(data.get("reference"), str) else None
    event = ProviderEvent(
        provider="paystack",
        event=str(body.get("event") or "unknown")[:60],
        reference=reference[:120] if reference else None,
        amount_kobo=data.get("amount") if isinstance(data.get("amount"), int) else None,
        currency=str(data.get("currency"))[:3] if data.get("currency") else None,
        signature_valid=valid,
        outcome="pending",
        # Only what reconciliation needs; no customer or card details.
        payload={k: data.get(k) for k in ("id", "status", "reference", "amount", "currency", "paid_at", "channel", "gateway_response")},
    )
    db.add(event)
    if not valid:
        event.outcome = "bad_signature"
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature")

    attempt = None
    if reference:
        attempt = db.scalar(select(OnlinePayment).where(OnlinePayment.reference == reference).with_for_update())
    if attempt is None:
        event.outcome = "unknown_reference" if event.event == "charge.success" else "ignored"
        return {"status": "ok"}
    event.school_id = attempt.school_id
    if event.event == "charge.success":
        outcome = settle(db, attempt)
        event.outcome = outcome
        event.detail = attempt.detail
        if outcome == "unreachable":
            # Keep the record and ask Paystack to send the webhook again later.
            db.commit()
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Try again later")
    elif event.event.startswith("refund") or event.event.startswith("charge.dispute"):
        event.outcome = "review"
        event.detail = "Refund or dispute: reverse the receipt in Fees once the money has gone back."
    else:
        event.outcome = "ignored"
    return {"status": "ok"}
