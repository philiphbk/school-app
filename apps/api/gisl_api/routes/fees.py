"""Fees for the bursar and administrators: invoices, payments, reversals,
receipts and reconciliation. Teaching roles have no access."""
from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from gisl_api import fees, paystack, pdf, school_profile
from gisl_api.common import audit, cohort, conflict, invalid, pupil_summary, school_today, scoped
from gisl_api.db import get_db
from gisl_api.models import (
    PAYMENT_METHODS,
    ClassGroup,
    Enrollment,
    Invoice,
    InvoiceLine,
    OnlinePayment,
    Payment,
    PaymentAllocation,
    ProviderEvent,
    Pupil,
    Term,
    User,
)
from gisl_api.routes.setup import current_term, term_payload
from gisl_api.security import Actor, now, require

router = APIRouter(tags=["fees"])
money = require("admin", "bursar")
MAX_KOBO = 100_000_000_00  # ₦100 million: well above any school fee, catches typing slips


def _term(db: DbSession, actor: Actor, term_id: uuid.UUID | None) -> Term:
    if term_id:
        return scoped(db, Term, term_id, actor.school_id, "Term")
    term = current_term(db, actor.school_id)
    if term is None:
        raise invalid("Set a current term first.")
    return term


# Overview ------------------------------------------------------------------


@router.get("/fees")
def fees_overview(term_id: uuid.UUID | None = None, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")) -> dict:
    term = _term(db, actor, term_id)
    invoices = db.execute(
        select(Invoice, Enrollment.class_group_id)
        .join(Enrollment, (Enrollment.pupil_id == Invoice.pupil_id) & (Enrollment.academic_year_id == term.academic_year_id))
        .where(Invoice.school_id == actor.school_id, Invoice.term_id == term.id, Invoice.voided_at.is_(None))
    ).all()
    paid = fees.paid_by_invoice(db, [i.id for i, _ in invoices])
    by_class: dict[uuid.UUID, dict] = defaultdict(lambda: {"invoiced": 0, "paid": 0, "invoices": 0, "settled": 0})
    for invoice, class_id in invoices:
        row = by_class[class_id]
        row["invoiced"] += invoice.total_kobo
        row["paid"] += paid.get(invoice.id, 0)
        row["invoices"] += 1
        row["settled"] += int(paid.get(invoice.id, 0) >= invoice.total_kobo)
    classes = []
    for group in db.scalars(
        select(ClassGroup)
        .where(ClassGroup.school_id == actor.school_id, ClassGroup.is_active.is_(True))
        .order_by(ClassGroup.level_order, ClassGroup.name)
    ):
        pupils = len(cohort(db, term, group.id))
        if not pupils and group.id not in by_class:
            continue
        row = by_class.get(group.id, {"invoiced": 0, "paid": 0, "invoices": 0, "settled": 0})
        classes.append(
            {
                "id": str(group.id),
                "name": group.name,
                "pupils": pupils,
                "invoices": row["invoices"],
                "settled": row["settled"],
                "invoiced_kobo": row["invoiced"],
                "paid_kobo": row["paid"],
                "outstanding_kobo": row["invoiced"] - row["paid"],
            }
        )
    totals = {k: sum(c[k] for c in classes) for k in ("invoiced_kobo", "paid_kobo", "outstanding_kobo")}
    return {"term": term_payload(db, term), "classes": classes, "totals": totals, "online": paystack.mode()}


@router.get("/fees/classes/{class_group_id}")
def class_fees(
    class_group_id: uuid.UUID, term_id: uuid.UUID | None = None, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    term = _term(db, actor, term_id)
    group = scoped(db, ClassGroup, class_group_id, actor.school_id, "Class")
    pupils = cohort(db, term, group.id)
    invoices = list(
        db.scalars(
            select(Invoice).where(
                Invoice.term_id == term.id, Invoice.pupil_id.in_([p.id for p in pupils]), Invoice.voided_at.is_(None)
            )
        )
    )
    paid = fees.paid_by_invoice(db, [i.id for i in invoices])
    per_pupil: dict[uuid.UUID, list[Invoice]] = defaultdict(list)
    for invoice in invoices:
        per_pupil[invoice.pupil_id].append(invoice)
    rows = []
    for pupil in pupils:
        own = per_pupil.get(pupil.id, [])
        invoiced = sum(i.total_kobo for i in own)
        received = sum(paid.get(i.id, 0) for i in own)
        rows.append(
            {
                "pupil": pupil_summary(pupil),
                "invoices": [{"id": str(i.id), "number": i.number, "title": i.title} for i in own],
                "invoiced_kobo": invoiced,
                "paid_kobo": received,
                "balance_kobo": invoiced - received,
            }
        )
    titles = sorted({i.title for i in invoices})
    return {"term": term_payload(db, term), "class_group": {"id": str(group.id), "name": group.name}, "pupils": rows, "titles": titles}


@router.get("/fees/pupils/{pupil_id}")
def pupil_account(pupil_id: uuid.UUID, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")) -> dict:
    pupil = scoped(db, Pupil, pupil_id, actor.school_id, "Pupil")
    return {"pupil": pupil_summary(pupil), **account(db, pupil)}


def account(db: DbSession, pupil: Pupil) -> dict:
    """Every invoice and payment for a pupil, with balances and credit."""
    invoices = list(
        db.scalars(select(Invoice).where(Invoice.pupil_id == pupil.id).order_by(Invoice.created_at.desc()))
    )
    paid = fees.paid_by_invoice(db, [i.id for i in invoices])
    lines: dict[uuid.UUID, list] = defaultdict(list)
    for line in db.scalars(
        select(InvoiceLine).where(InvoiceLine.invoice_id.in_([i.id for i in invoices])).order_by(InvoiceLine.position)
    ):
        lines[line.invoice_id].append(line)
    terms = {t.id: t for t in db.scalars(select(Term).where(Term.id.in_({i.term_id for i in invoices})))}
    payments = list(db.scalars(select(Payment).where(Payment.pupil_id == pupil.id).order_by(Payment.recorded_at.desc())))
    reversed_by = {p.reverses_id: p for p in payments if p.reverses_id}
    invoice_numbers = {i.id: i.number for i in invoices}
    allocations: dict[uuid.UUID, list] = defaultdict(list)
    for allocation in db.scalars(
        select(PaymentAllocation).where(PaymentAllocation.payment_id.in_([p.id for p in payments]))
    ):
        allocations[allocation.payment_id].append(allocation)
    recorders = {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_({p.recorded_by for p in payments if p.recorded_by})))}
    payment_rows = []
    credit = 0
    for p in payments:
        allocated = sum(a.amount_kobo for a in allocations[p.id])
        if p.amount_kobo > 0 and p.id not in reversed_by:
            credit += p.amount_kobo - allocated
        payment_rows.append(
            {
                "id": str(p.id),
                "receipt_number": p.receipt_number,
                "amount_kobo": p.amount_kobo,
                "method": p.method,
                "reference": p.reference,
                "received_on": p.received_on.isoformat(),
                "recorded_at": p.recorded_at.isoformat(),
                "recorded_by": recorders.get(p.recorded_by, "Online payment"),
                "note": p.note,
                "is_reversal": p.reverses_id is not None,
                "reversed": p.id in reversed_by,
                "allocations": [
                    {"invoice_number": invoice_numbers.get(a.invoice_id), "amount_kobo": a.amount_kobo} for a in allocations[p.id]
                ],
            }
        )
    invoice_rows = [fees.invoice_payload(i, paid.get(i.id, 0), lines[i.id], terms.get(i.term_id)) for i in invoices]
    return {
        "invoices": invoice_rows,
        "payments": payment_rows,
        "balance_kobo": sum(i["balance_kobo"] for i in invoice_rows),
        "credit_kobo": credit,
    }


# Invoices ------------------------------------------------------------------


class LineBody(BaseModel):
    description: str = Field(min_length=1, max_length=200)
    amount_kobo: int = Field(gt=0, le=MAX_KOBO)


class InvoiceBody(BaseModel):
    term_id: uuid.UUID
    title: str = Field(min_length=2, max_length=120)
    due_on: date | None = None
    lines: list[LineBody] = Field(min_length=1, max_length=30)


class BulkInvoiceBody(InvoiceBody):
    class_group_id: uuid.UUID


def _create_invoice(db: DbSession, actor: Actor, pupil: Pupil, term: Term, body: InvoiceBody) -> Invoice:
    invoice = Invoice(
        school_id=actor.school_id,
        pupil_id=pupil.id,
        term_id=term.id,
        number=fees.next_number(db, actor.school_id, "invoice", "INV"),
        title=body.title.strip(),
        total_kobo=sum(line.amount_kobo for line in body.lines),
        due_on=body.due_on,
        created_by=actor.id,
    )
    db.add(invoice)
    db.flush()
    for position, line in enumerate(body.lines):
        db.add(InvoiceLine(invoice_id=invoice.id, position=position, description=line.description.strip(), amount_kobo=line.amount_kobo))
    db.flush()
    fees.apply_credit(db, pupil.id)
    return invoice


def _has_title(db: DbSession, pupil_id: uuid.UUID, term_id: uuid.UUID, title: str) -> bool:
    return db.scalar(
        select(Invoice.id).where(
            Invoice.pupil_id == pupil_id, Invoice.term_id == term_id, Invoice.title == title, Invoice.voided_at.is_(None)
        )
    ) is not None


@router.post("/fees/invoices/bulk", status_code=201)
def bulk_invoices(body: BulkInvoiceBody, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")) -> dict:
    """Invoice every pupil in a class. Pupils who already have this invoice are skipped."""
    term = scoped(db, Term, body.term_id, actor.school_id, "Term")
    group = scoped(db, ClassGroup, body.class_group_id, actor.school_id, "Class")
    title = body.title.strip()
    created, skipped = 0, 0
    for pupil in cohort(db, term, group.id):
        if _has_title(db, pupil.id, term.id, title):
            skipped += 1
            continue
        _create_invoice(db, actor, pupil, term, body)
        created += 1
    audit(
        db, actor, actor.school_id, "invoices.issued", "class_group", group.id,
        term=term.name, title=title, created=created, skipped=skipped,
        total_kobo=sum(line.amount_kobo for line in body.lines),
    )
    return {"created": created, "skipped": skipped}


@router.post("/fees/pupils/{pupil_id}/invoices", status_code=201)
def pupil_invoice(
    pupil_id: uuid.UUID, body: InvoiceBody, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    pupil = scoped(db, Pupil, pupil_id, actor.school_id, "Pupil")
    term = scoped(db, Term, body.term_id, actor.school_id, "Term")
    if _has_title(db, pupil.id, term.id, body.title.strip()):
        raise conflict(f"{pupil.first_name} already has “{body.title.strip()}” for {term.name}.")
    invoice = _create_invoice(db, actor, pupil, term, body)
    audit(db, actor, actor.school_id, "invoice.issued", "invoice", invoice.id, number=invoice.number, total_kobo=invoice.total_kobo)
    return {"id": str(invoice.id), "number": invoice.number}


class ReasonBody(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/fees/invoices/{invoice_id}/void")
def void_invoice(invoice_id: uuid.UUID, body: ReasonBody, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")) -> dict:
    invoice = scoped(db, Invoice, invoice_id, actor.school_id, "Invoice")
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice.id).with_for_update())
    if invoice.voided_at:
        raise conflict("This invoice is already void.")
    if fees.paid_by_invoice(db, [invoice.id]).get(invoice.id, 0) != 0:
        raise conflict("Payments are allocated to this invoice. Reverse them first, or leave the invoice open.")
    pending = db.scalar(
        select(OnlinePayment.id).where(OnlinePayment.invoice_id == invoice.id, OnlinePayment.status == "initialized")
    )
    if pending:
        raise conflict("A guardian has started paying this invoice online. Wait for it to finish.")
    invoice.voided_at, invoice.voided_by, invoice.void_reason = now(), actor.id, body.reason.strip()
    audit(db, actor, actor.school_id, "invoice.voided", "invoice", invoice.id, number=invoice.number, reason=invoice.void_reason)
    return {"status": "void"}


# Payments ------------------------------------------------------------------


class PaymentBody(BaseModel):
    amount_kobo: int = Field(gt=0, le=MAX_KOBO)
    method: str
    received_on: date
    reference: str | None = Field(default=None, max_length=120)
    invoice_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=500)


@router.post("/fees/pupils/{pupil_id}/payments", status_code=201)
def record_payment(
    pupil_id: uuid.UUID, body: PaymentBody, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")
) -> dict:
    pupil = scoped(db, Pupil, pupil_id, actor.school_id, "Pupil")
    if body.method not in PAYMENT_METHODS or body.method == "paystack":
        raise invalid("Choose cash, bank transfer, POS or cheque. Online payments are recorded automatically.")
    if body.received_on > school_today():
        raise invalid("The payment date can't be in the future.")
    if body.received_on < school_today() - timedelta(days=366):
        raise invalid("The payment date is more than a year ago. Check it.")
    if body.method in ("transfer", "pos", "cheque") and not (body.reference or "").strip():
        raise invalid("Enter the bank, POS or cheque reference so the payment can be reconciled.")
    if body.invoice_id:
        invoice = scoped(db, Invoice, body.invoice_id, actor.school_id, "Invoice")
        if invoice.pupil_id != pupil.id or invoice.voided_at:
            raise invalid("Choose one of this pupil's open invoices.")
    reference = (body.reference or "").strip() or None
    if reference and db.scalar(
        select(Payment.id).where(
            Payment.school_id == actor.school_id,
            Payment.reference == reference,
            Payment.method == body.method,
            Payment.reverses_id.is_(None),
        )
    ):
        raise conflict("A payment with this reference is already recorded. Check it isn't the same payment twice.")
    payment = fees.record_payment(
        db,
        school_id=actor.school_id,
        pupil=pupil,
        amount_kobo=body.amount_kobo,
        method=body.method,
        received_on=body.received_on,
        actor=actor,
        reference=reference,
        invoice_id=body.invoice_id,
        note=(body.note or "").strip() or None,
    )
    return {"id": str(payment.id), "receipt_number": payment.receipt_number, "credit_kobo": fees.unallocated(db, payment)}


@router.post("/fees/payments/{payment_id}/reverse")
def reverse(payment_id: uuid.UUID, body: ReasonBody, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")) -> dict:
    payment = scoped(db, Payment, payment_id, actor.school_id, "Payment")
    payment = db.scalar(select(Payment).where(Payment.id == payment.id).with_for_update())
    if payment.reverses_id:
        raise conflict("A reversal can't itself be reversed. Record a new payment instead.")
    if db.scalar(select(Payment.id).where(Payment.reverses_id == payment.id)):
        raise conflict("This payment has already been reversed.")
    reversal = fees.reverse_payment(db, actor, payment, body.reason.strip())
    return {"id": str(reversal.id), "receipt_number": reversal.receipt_number}


@router.get("/fees/payments/{payment_id}/receipt.pdf")
def receipt_pdf(payment_id: uuid.UUID, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")) -> Response:
    payment = scoped(db, Payment, payment_id, actor.school_id, "Payment")
    return receipt_response(db, payment)


def receipt_response(db: DbSession, payment: Payment) -> Response:
    from gisl_api.models import School

    pupil = db.get(Pupil, payment.pupil_id)
    school = db.get(School, payment.school_id)
    allocations = db.execute(
        select(Invoice.number, Invoice.title, PaymentAllocation.amount_kobo)
        .join(Invoice, Invoice.id == PaymentAllocation.invoice_id)
        .where(PaymentAllocation.payment_id == payment.id)
    ).all()
    reversal = db.scalar(select(Payment).where(Payment.reverses_id == payment.id))
    original = db.get(Payment, payment.reverses_id) if payment.reverses_id else None
    data = {
        "school": school_profile.profile(school),
        "pupil": {"name": fees.pupil_label(pupil), "admission_number": pupil.admission_number},
        "receipt_number": payment.receipt_number,
        "amount": fees.naira(payment.amount_kobo),
        "method": METHOD_LABEL.get(payment.method, payment.method),
        "reference": payment.reference,
        "received_on": payment.received_on.strftime("%-d %B %Y"),
        "note": payment.note,
        "allocations": [(f"{n} · {t}", fees.naira(a)) for n, t, a in allocations],
        "unallocated": fees.naira(left) if (left := payment.amount_kobo - sum(a for _, _, a in allocations)) > 0 else None,
        "reversed_by": reversal.receipt_number if reversal else None,
        "reverses": original.receipt_number if original else None,
    }
    content = pdf.render_receipt(data, school_profile.logo_bytes(db, payment.school_id))
    return Response(content, media_type="application/pdf", headers=pdf.pdf_response_headers(pdf.filename(payment.receipt_number)))


METHOD_LABEL = {"cash": "Cash", "transfer": "Bank transfer", "pos": "POS", "cheque": "Cheque", "paystack": "Paystack (online)"}


@router.get("/fees/payments")
def list_payments(
    start: date | None = None,
    end: date | None = None,
    actor: Actor = Depends(money),
    db: DbSession = Depends(get_db, scope="function"),
) -> dict:
    end = end or school_today()
    start = start or end - timedelta(days=30)
    rows = db.execute(
        select(Payment, Pupil)
        .join(Pupil, Pupil.id == Payment.pupil_id)
        .where(Payment.school_id == actor.school_id, Payment.received_on.between(start, end))
        .order_by(Payment.received_on.desc(), Payment.recorded_at.desc())
    ).all()
    by_method: dict[str, int] = defaultdict(int)
    for p, _ in rows:
        by_method[p.method] += p.amount_kobo
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "total_kobo": sum(p.amount_kobo for p, _ in rows),
        "by_method": dict(by_method),
        "payments": [
            {
                "id": str(p.id),
                "receipt_number": p.receipt_number,
                "pupil": pupil_summary(pupil),
                "amount_kobo": p.amount_kobo,
                "method": p.method,
                "reference": p.reference,
                "received_on": p.received_on.isoformat(),
                "is_reversal": p.reverses_id is not None,
            }
            for p, pupil in rows
        ],
    }


@router.get("/fees/reconciliation")
def reconciliation(actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")) -> dict:
    """Online payments and provider events that need a person to look at them."""
    attempts = db.execute(
        select(OnlinePayment, Invoice, Pupil)
        .join(Invoice, Invoice.id == OnlinePayment.invoice_id)
        .join(Pupil, Pupil.id == Invoice.pupil_id)
        .where(OnlinePayment.school_id == actor.school_id)
        .order_by(OnlinePayment.created_at.desc())
        .limit(200)
    ).all()
    events = db.scalars(
        select(ProviderEvent)
        .where(
            (ProviderEvent.school_id == actor.school_id) | ProviderEvent.school_id.is_(None),
            ProviderEvent.outcome.not_in(("applied", "duplicate", "ignored")),
        )
        .order_by(ProviderEvent.received_at.desc())
        .limit(100)
    ).all()
    counts = dict(
        db.execute(
            select(OnlinePayment.status, func.count())
            .where(OnlinePayment.school_id == actor.school_id)
            .group_by(OnlinePayment.status)
        ).all()
    )
    stale_before = now() - timedelta(hours=1)
    return {
        "mode": paystack.mode(),
        "counts": counts,
        "needs_attention": [
            {
                "id": str(a.id),
                "reference": a.reference,
                "pupil": pupil_summary(p),
                "invoice": i.number,
                "amount_kobo": a.amount_kobo,
                "status": a.status,
                "detail": a.detail,
                "created_at": a.created_at.isoformat(),
            }
            for a, i, p in attempts
            if a.status == "mismatch" or (a.status == "initialized" and a.created_at < stale_before)
        ],
        "attempts": [
            {
                "reference": a.reference,
                "pupil": pupil_summary(p),
                "invoice": i.number,
                "amount_kobo": a.amount_kobo,
                "status": a.status,
                "created_at": a.created_at.isoformat(),
            }
            for a, i, p in attempts[:50]
        ],
        "events": [
            {
                "event": e.event,
                "reference": e.reference,
                "amount_kobo": e.amount_kobo,
                "currency": e.currency,
                "signature_valid": e.signature_valid,
                "outcome": e.outcome,
                "detail": e.detail,
                "received_at": e.received_at.isoformat(),
            }
            for e in events
        ],
    }


@router.post("/fees/online/{reference}/check")
def recheck_online(reference: str, actor: Actor = Depends(money), db: DbSession = Depends(get_db, scope="function")) -> dict:
    """Ask Paystack again about an attempt, for example one stuck as started."""
    from gisl_api.routes.payments import settle

    attempt = db.scalar(
        select(OnlinePayment)
        .where(OnlinePayment.reference == reference, OnlinePayment.school_id == actor.school_id)
        .with_for_update()
    )
    if attempt is None:
        raise invalid("No online payment has that reference.")
    outcome = settle(db, attempt)
    return {"status": attempt.status, "outcome": outcome}
