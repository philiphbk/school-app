"""Invoices, payments, allocation and reversal. All money is whole kobo."""
from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session as DbSession

from gisl_api import mailer, outbox
from gisl_api.common import audit, pupil_name, school_today
from gisl_api.models import (
    GuardianPupilLink,
    Invoice,
    OnlinePayment,
    Payment,
    PaymentAllocation,
    Pupil,
    School,
    SchoolCounter,
    SchoolMembership,
    Term,
    User,
)
from gisl_api.security import Actor, now


def naira(kobo: int) -> str:
    sign = "-" if kobo < 0 else ""
    kobo = abs(kobo)
    return f"{sign}₦{kobo // 100:,}.{kobo % 100:02d}"


def next_number(db: DbSession, school_id: uuid.UUID, name: str, prefix: str) -> str:
    """The next number in a gap-free per-school sequence, under a row lock."""
    db.execute(insert(SchoolCounter).values(school_id=school_id, name=name, value=0).on_conflict_do_nothing())
    counter = db.scalar(
        select(SchoolCounter)
        .where(SchoolCounter.school_id == school_id, SchoolCounter.name == name)
        .with_for_update()
    )
    counter.value += 1
    return f"{prefix}-{counter.value:06d}"


def paid_by_invoice(db: DbSession, invoice_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not invoice_ids:
        return {}
    return dict(
        db.execute(
            select(PaymentAllocation.invoice_id, func.sum(PaymentAllocation.amount_kobo))
            .where(PaymentAllocation.invoice_id.in_(invoice_ids))
            .group_by(PaymentAllocation.invoice_id)
        ).all()
    )


def open_invoices(db: DbSession, pupil_id: uuid.UUID) -> list[tuple[Invoice, int]]:
    """Unvoided invoices with something left to pay, oldest first, with their balances."""
    invoices = list(
        db.scalars(
            select(Invoice)
            .where(Invoice.pupil_id == pupil_id, Invoice.voided_at.is_(None))
            .order_by(Invoice.due_on.asc().nulls_last(), Invoice.created_at)
        )
    )
    paid = paid_by_invoice(db, [i.id for i in invoices])
    return [(i, i.total_kobo - paid.get(i.id, 0)) for i in invoices if i.total_kobo - paid.get(i.id, 0) > 0]


def _add_allocation(db: DbSession, payment_id: uuid.UUID, invoice_id: uuid.UUID, amount: int) -> None:
    existing = db.scalar(
        select(PaymentAllocation).where(
            PaymentAllocation.payment_id == payment_id, PaymentAllocation.invoice_id == invoice_id
        )
    )
    if existing:
        existing.amount_kobo += amount
    else:
        db.add(PaymentAllocation(payment_id=payment_id, invoice_id=invoice_id, amount_kobo=amount))
    db.flush()


def allocate(db: DbSession, payment: Payment, first_invoice_id: uuid.UUID | None = None) -> int:
    """Spread a payment over the pupil's open invoices. Returns kobo left as credit."""
    remaining = payment.amount_kobo
    candidates = open_invoices(db, payment.pupil_id)
    if first_invoice_id:
        candidates.sort(key=lambda pair: pair[0].id != first_invoice_id)
    for invoice, balance in candidates:
        if remaining <= 0:
            break
        share = min(balance, remaining)
        _add_allocation(db, payment.id, invoice.id, share)
        remaining -= share
    return remaining


def unallocated(db: DbSession, payment: Payment) -> int:
    allocated = db.scalar(
        select(func.coalesce(func.sum(PaymentAllocation.amount_kobo), 0)).where(PaymentAllocation.payment_id == payment.id)
    )
    return payment.amount_kobo - allocated


def apply_credit(db: DbSession, pupil_id: uuid.UUID) -> int:
    """Use money already received but not yet allocated against open invoices."""
    reversed_ids = select(Payment.reverses_id).where(Payment.reverses_id.is_not(None))
    applied = 0
    for payment in db.scalars(
        select(Payment)
        .where(Payment.pupil_id == pupil_id, Payment.amount_kobo > 0, Payment.id.not_in(reversed_ids))
        .order_by(Payment.recorded_at)
    ):
        credit = unallocated(db, payment)
        if credit <= 0:
            continue
        remaining = credit
        for invoice, balance in open_invoices(db, pupil_id):
            if remaining <= 0:
                break
            share = min(balance, remaining)
            _add_allocation(db, payment.id, invoice.id, share)
            remaining -= share
        applied += credit - remaining
    return applied


def record_payment(
    db: DbSession,
    *,
    school_id: uuid.UUID,
    pupil: Pupil,
    amount_kobo: int,
    method: str,
    received_on: date,
    actor: Actor | None,
    reference: str | None = None,
    provider_reference: str | None = None,
    invoice_id: uuid.UUID | None = None,
    note: str | None = None,
) -> Payment:
    payment = Payment(
        school_id=school_id,
        pupil_id=pupil.id,
        receipt_number=next_number(db, school_id, "receipt", "RCT"),
        amount_kobo=amount_kobo,
        method=method,
        reference=reference,
        provider_reference=provider_reference,
        received_on=received_on,
        recorded_by=actor.id if actor else None,
        note=note,
    )
    db.add(payment)
    db.flush()
    credit = allocate(db, payment, invoice_id)
    audit(
        db,
        actor,
        school_id,
        "payment.recorded",
        "payment",
        payment.id,
        receipt=payment.receipt_number,
        amount_kobo=amount_kobo,
        method=method,
        credit_kobo=credit,
    )
    _email_receipt(db, payment, pupil)
    return payment


def reverse_payment(db: DbSession, actor: Actor, payment: Payment, reason: str) -> Payment:
    """Cancel a payment with a new negative payment; the original stays as it was."""
    reversal = Payment(
        school_id=payment.school_id,
        pupil_id=payment.pupil_id,
        receipt_number=next_number(db, payment.school_id, "receipt", "RCT"),
        amount_kobo=-payment.amount_kobo,
        method=payment.method,
        reference=payment.reference,
        received_on=school_today(),
        recorded_by=actor.id,
        note=reason,
        reverses_id=payment.id,
    )
    db.add(reversal)
    db.flush()
    for allocation in db.scalars(select(PaymentAllocation).where(PaymentAllocation.payment_id == payment.id)):
        db.add(PaymentAllocation(payment_id=reversal.id, invoice_id=allocation.invoice_id, amount_kobo=-allocation.amount_kobo))
    audit(
        db,
        actor,
        payment.school_id,
        "payment.reversed",
        "payment",
        payment.id,
        reversal=reversal.receipt_number,
        amount_kobo=payment.amount_kobo,
        reason=reason,
    )
    return reversal


def _email_receipt(db: DbSession, payment: Payment, pupil: Pupil) -> None:
    if not mailer.enabled():
        return
    school = db.get(School, payment.school_id)
    guardians = db.scalars(
        select(User)
        .join(GuardianPupilLink, GuardianPupilLink.user_id == User.id)
        .join(
            SchoolMembership,
            (SchoolMembership.user_id == User.id)
            & (SchoolMembership.school_id == payment.school_id)
            & (SchoolMembership.role == "guardian")
            & SchoolMembership.revoked_at.is_(None),
        )
        .where(GuardianPupilLink.pupil_id == pupil.id, GuardianPupilLink.revoked_at.is_(None), User.is_active.is_(True))
    ).all()
    for user in guardians:
        text = (
            f"Hello {user.full_name},\n\n{school.name} has received {naira(payment.amount_kobo)} for {pupil.first_name}'s "
            f"fees (receipt {payment.receipt_number}, {payment.received_on.strftime('%-d %B %Y')}).\n\n"
            f"Sign in to see the balance and download the receipt:\n\n{mailer.link('/family')}\n"
        )
        outbox.enqueue(
            db,
            school_id=payment.school_id,
            kind="payment_receipt",
            to=user.email,
            draft=outbox.Draft(
                subject=f"Payment received for {pupil.first_name}: {payment.receipt_number}",
                text=text,
                html=outbox._html(
                    [
                        f"Hello {user.full_name},",
                        f"{school.name} has received {naira(payment.amount_kobo)} for {pupil.first_name}'s fees "
                        f"(receipt {payment.receipt_number}).",
                    ],
                    ("See fees and receipt", mailer.link("/family")),
                ),
            ),
            related_type="payment",
            related_id=payment.id,
        )


def apply_verified(db: DbSession, attempt: OnlinePayment, verified: dict[str, Any]) -> str:
    """Turn a Paystack-verified transaction into one payment. Safe to call twice.

    The caller holds a row lock on the attempt. Returns the outcome:
    applied, duplicate, failed or mismatch.
    """
    if attempt.payment_id is not None:
        return "duplicate"
    status = verified.get("status")
    if status != "success":
        if status in ("failed", "abandoned", "reversed"):
            attempt.status = "abandoned" if status == "abandoned" else "failed"
            attempt.detail = f"Paystack status: {status}"
            attempt.completed_at = now()
        return "failed"
    amount, currency = verified.get("amount"), verified.get("currency")
    if amount != attempt.amount_kobo or currency != attempt.currency or verified.get("reference") != attempt.reference:
        attempt.status = "mismatch"
        attempt.detail = f"Paystack reported {currency} {amount} kobo for {verified.get('reference')}; expected {attempt.currency} {attempt.amount_kobo}."
        attempt.completed_at = now()
        audit(db, None, attempt.school_id, "payment.mismatch", "online_payment", attempt.id, detail=attempt.detail)
        return "mismatch"
    invoice = db.get(Invoice, attempt.invoice_id)
    pupil = db.get(Pupil, invoice.pupil_id)
    paid_at = verified.get("paid_at") or verified.get("paidAt")
    received_on = date.fromisoformat(paid_at[:10]) if isinstance(paid_at, str) and len(paid_at) >= 10 else school_today()
    payment = record_payment(
        db,
        school_id=attempt.school_id,
        pupil=pupil,
        amount_kobo=amount,
        method="paystack",
        received_on=received_on,
        actor=None,
        reference=attempt.reference,
        provider_reference=attempt.reference,
        invoice_id=invoice.id,
        note=f"Paid online by {db.get(User, attempt.user_id).full_name}",
    )
    attempt.payment_id = payment.id
    attempt.status = "succeeded"
    attempt.completed_at = now()
    return "applied"


def invoice_payload(invoice: Invoice, paid: int, lines: list | None = None, term: Term | None = None) -> dict[str, Any]:
    return {
        "id": str(invoice.id),
        "number": invoice.number,
        "title": invoice.title,
        "term": term.name if term else None,
        "term_id": str(invoice.term_id),
        "total_kobo": invoice.total_kobo,
        "paid_kobo": paid,
        "balance_kobo": 0 if invoice.voided_at else invoice.total_kobo - paid,
        "due_on": invoice.due_on.isoformat() if invoice.due_on else None,
        "created_at": invoice.created_at.isoformat(),
        "voided": invoice.voided_at is not None,
        "void_reason": invoice.void_reason,
        "lines": [{"description": line.description, "amount_kobo": line.amount_kobo} for line in (lines or [])],
    }


def pupil_label(pupil: Pupil) -> str:
    return pupil_name(pupil)
