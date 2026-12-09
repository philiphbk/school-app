"""Invoices, payments, reversals, receipts and Paystack in test mode."""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import re

import pytest
from pypdf import PdfReader

from gisl_api import paystack
from gisl_api.common import school_today
from tests.journey import accept, invite_staff

TEST_KEY = "sk_test_gisl_local_only"
TODAY = school_today().isoformat()


def text_of(pdf: bytes) -> str:
    return re.sub(r"\s+", " ", " ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages))


def invoice_body(s, title="School fees", lines=((("Tuition", 45_000_00)), ("Books", 5_000_00))):
    return {"term_id": s["term"], "title": title, "lines": [{"description": d, "amount_kobo": a} for d, a in lines]}


@pytest.fixture
def money(school):
    """The school with a bursar and the Primary 4A fees invoiced."""
    bursar = invite_staff(school["admin"], "bursar@gisl.test", "Mrs Bursar", "bursar")
    issued = bursar.ok("post", "/fees/invoices/bulk", {**invoice_body(school), "class_group_id": school["p4"]})
    assert issued == {"created": 4, "skipped": 0}
    return {**school, "bursar": bursar}


def account(s, adm):
    return s["bursar"].ok("get", f"/fees/pupils/{s['pupils'][adm]}")


def pay(s, adm, amount, method="cash", status=201, **extra):
    response = s["bursar"].post(
        f"/fees/pupils/{s['pupils'][adm]}/payments",
        {"amount_kobo": amount, "method": method, "received_on": TODAY, **extra},
    )
    assert response.status_code == status, response.text
    return response.json()


def test_bulk_invoices_are_numbered_once_per_pupil(money):
    bursar = money["bursar"]
    again = bursar.ok("post", "/fees/invoices/bulk", {**invoice_body(money), "class_group_id": money["p4"]})
    assert again == {"created": 0, "skipped": 4}

    ada = account(money, "GISL/001")
    [invoice] = ada["invoices"]
    assert re.fullmatch(r"INV-0000\d\d", invoice["number"])
    assert invoice["total_kobo"] == 50_000_00 and invoice["balance_kobo"] == 50_000_00
    assert [line["description"] for line in invoice["lines"]] == ["Tuition", "Books"]

    overview = bursar.ok("get", "/fees")
    p4 = next(c for c in overview["classes"] if c["name"] == "Primary 4A")
    assert (p4["invoices"], p4["invoiced_kobo"], p4["outstanding_kobo"]) == (4, 200_000_00, 200_000_00)
    assert overview["online"] == "off"

    numbers = {account(money, adm)["invoices"][0]["number"] for adm in ("GISL/001", "GISL/002", "GISL/003", "GISL/004")}
    assert numbers == {f"INV-{n:06d}" for n in range(1, 5)}
    # The same title twice for one pupil is refused.
    duplicate = bursar.post(f"/fees/pupils/{money['pupils']['GISL/001']}/invoices", invoice_body(money))
    assert duplicate.status_code == 409


def test_payments_allocate_reverse_and_carry_credit(money):
    bursar = money["bursar"]
    # A reference is needed for anything but cash, and online is never typed in.
    pay(money, "GISL/001", 10_000_00, "transfer", status=422)
    pay(money, "GISL/001", 10_000_00, "paystack", status=422)
    pay(money, "GISL/001", 10_000_00, received_on="2999-01-01", status=422)

    first = pay(money, "GISL/001", 20_000_00, "transfer", reference="GTB-1234")
    assert first["receipt_number"] == "RCT-000001" and first["credit_kobo"] == 0
    pay(money, "GISL/001", 5_000_00, "transfer", reference="GTB-1234", status=409)  # the same transfer twice

    # Overpaying leaves credit, which the next invoice uses up.
    second = pay(money, "GISL/001", 40_000_00)
    assert second["credit_kobo"] == 10_000_00
    ada = account(money, "GISL/001")
    assert ada["balance_kobo"] == 0 and ada["credit_kobo"] == 10_000_00
    bursar.ok(
        "post",
        f"/fees/pupils/{money['pupils']['GISL/001']}/invoices",
        invoice_body(money, "Excursion", [("Zoo trip", 4_000_00)]),
    )
    ada = account(money, "GISL/001")
    assert ada["balance_kobo"] == 0 and ada["credit_kobo"] == 6_000_00

    # A paid invoice can't be voided; an unpaid one can.
    paid_invoice = next(i for i in ada["invoices"] if i["title"] == "School fees")
    assert bursar.post(f"/fees/invoices/{paid_invoice['id']}/void", {"reason": "mistake"}).status_code == 409
    bola_invoice = account(money, "GISL/002")["invoices"][0]
    bursar.ok("post", f"/fees/invoices/{bola_invoice['id']}/void", {"reason": "Scholarship pupil"})
    assert account(money, "GISL/002")["balance_kobo"] == 0

    # Reversing adds a negative receipt; the original stays, and the money is owed again.
    reversal = bursar.ok("post", f"/fees/payments/{first['id']}/reverse", {"reason": "Transfer bounced"})
    assert reversal["receipt_number"] == "RCT-000003"
    assert bursar.post(f"/fees/payments/{first['id']}/reverse", {"reason": "again"}).status_code == 409
    assert bursar.post(f"/fees/payments/{reversal['id']}/reverse", {"reason": "undo"}).status_code == 409
    ada = account(money, "GISL/001")
    assert ada["balance_kobo"] == 20_000_00
    assert {p["receipt_number"]: (p["reversed"], p["is_reversal"]) for p in ada["payments"]} == {
        "RCT-000001": (True, False),
        "RCT-000002": (False, False),
        "RCT-000003": (False, True),
    }

    receipt = bursar.get(f"/fees/payments/{second['id']}/receipt.pdf")
    assert receipt.status_code == 200 and receipt.headers["content-type"] == "application/pdf"
    text = text_of(receipt.content)
    assert "OFFICIAL RECEIPT" in text and "RCT-000002" in text and "₦40,000.00" in text and "Okafor" in text
    reversed_text = text_of(bursar.get(f"/fees/payments/{reversal['id']}/receipt.pdf").content)
    assert "REVERSAL OF PAYMENT" in reversed_text and "RCT-000001" in reversed_text

    listing = bursar.ok("get", "/fees/payments")
    assert listing["total_kobo"] == 40_000_00  # 20,000 + 40,000 − 20,000
    assert listing["by_method"] == {"transfer": 0, "cash": 40_000_00}


def test_only_admins_and_bursars_see_fees(money):
    for who in ("teacher", "head"):
        assert money[who].get("/fees").status_code == 403
        assert money[who].get(f"/fees/pupils/{money['pupils']['GISL/001']}").status_code == 403
    assert money["admin"].get("/fees").status_code == 200
    assert len(money["bursar"].ok("get", "/terms")) == 1  # for the term picker
    me = money["bursar"].ok("get", "/auth/me")
    assert me["roles"] == ["bursar"]
    # A bursar isn't a teacher: no marksheets or registers.
    assert money["bursar"].get("/attendance").status_code == 403
    assert money["bursar"].get(f"/marksheets/{money['maths']}").status_code == 403


# Paystack ------------------------------------------------------------------


@pytest.fixture
def online(money, monkeypatch):
    """Paystack in test mode with a guardian linked to Ada, and a fake Paystack."""
    monkeypatch.setenv("GISL_PAYSTACK_SECRET_KEY", TEST_KEY)
    monkeypatch.setenv("GISL_PUBLIC_URL", "http://localhost:3000")
    ada = money["pupils"]["GISL/001"]
    token = money["admin"].ok("post", f"/pupils/{ada}/guardian-invitations", {"email": "mum@home.test", "full_name": "Mrs Okafor"})["token"]
    guardian = accept(token)
    started: list[dict] = []
    remote: dict[str, dict] = {}

    def initialize(**kw):
        started.append(kw)
        return {"authorization_url": f"https://checkout.paystack.test/{kw['reference']}", "reference": kw["reference"]}

    def verify(reference):
        if reference not in remote:
            raise paystack.PaystackError("Transaction reference not found")
        return remote[reference]

    monkeypatch.setattr(paystack, "initialize", initialize)
    monkeypatch.setattr(paystack, "verify", verify)
    return {**money, "guardian": guardian, "ada": ada, "started": started, "remote": remote}


def start(s, amount=None, status=201):
    invoice = s["guardian"].ok("get", f"/family/children/{s['ada']}/fees")["invoices"][0]
    response = s["guardian"].post(f"/family/invoices/{invoice['id']}/pay", {"amount_kobo": amount})
    assert response.status_code == status, response.text
    return response.json()


def webhook(s, payload: dict, key: str = TEST_KEY):
    raw = json.dumps(payload).encode()
    signature = hmac.new(key.encode(), raw, hashlib.sha512).hexdigest()
    return s["bursar"].client.post(
        "/v1/webhooks/paystack", content=raw, headers={"x-paystack-signature": signature, "content-type": "application/json"}
    )


def success(reference, amount, currency="NGN"):
    return {"status": "success", "reference": reference, "amount": amount, "currency": currency, "paid_at": f"{TODAY}T10:00:00Z"}


def test_online_payment_is_recorded_once_from_return_and_webhook(online):
    fees_view = online["guardian"].ok("get", f"/family/children/{online['ada']}/fees")
    assert fees_view["online"] is True and fees_view["balance_kobo"] == 50_000_00
    assert "recorded_by" not in (fees_view["payments"] or [{}])[0]

    start(online, 60_000_00, status=422)  # more than is owed
    started = start(online, 30_000_00)
    assert started["authorization_url"].startswith("https://checkout.paystack.test/")
    assert online["started"][0]["amount_kobo"] == 30_000_00
    assert online["started"][0]["callback_url"] == f"http://localhost:3000/family/payments/{started['reference']}"
    reference = started["reference"]

    # Before Paystack confirms, the return page shows it as still pending.
    online["remote"][reference] = {"status": "ongoing", "reference": reference, "amount": 30_000_00, "currency": "NGN"}
    assert online["guardian"].ok("get", f"/family/payments/{reference}")["status"] == "initialized"

    online["remote"][reference] = success(reference, 30_000_00)
    returned = online["guardian"].ok("get", f"/family/payments/{reference}")
    assert returned["status"] == "succeeded" and returned["payment"]["receipt_number"] == "RCT-000001"

    # The webhook arriving later, or twice, makes no second receipt.
    for _ in range(2):
        response = webhook(online, {"event": "charge.success", "data": success(reference, 30_000_00)})
        assert response.status_code == 200, response.text
    ada = account(online, "GISL/001")
    assert [p["receipt_number"] for p in ada["payments"]] == ["RCT-000001"]
    assert ada["payments"][0]["method"] == "paystack" and ada["balance_kobo"] == 20_000_00

    receipt = online["guardian"].get(f"/family/payments/{returned['payment']['id']}/receipt.pdf")
    assert receipt.status_code == 200 and "Paystack" in text_of(receipt.content)
    # Another family's guardian can't see it.
    bola = online["pupils"]["GISL/002"]
    token = online["admin"].ok("post", f"/pupils/{bola}/guardian-invitations", {"email": "dad@home.test", "full_name": "Mr Adeyemi"})["token"]
    stranger = accept(token)
    assert stranger.get(f"/family/payments/{returned['payment']['id']}/receipt.pdf").status_code == 404
    assert stranger.get(f"/family/payments/{reference}").status_code == 404
    assert stranger.get(f"/family/children/{online['ada']}/fees").status_code == 404


def test_webhook_alone_settles_and_rejects_bad_signatures(online):
    reference = start(online)["reference"]  # the whole balance
    online["remote"][reference] = success(reference, 50_000_00)

    forged = webhook(online, {"event": "charge.success", "data": success(reference, 50_000_00)}, key="sk_test_wrong")
    assert forged.status_code == 401
    assert account(online, "GISL/001")["payments"] == []

    assert webhook(online, {"event": "charge.success", "data": success(reference, 50_000_00)}).status_code == 200
    assert account(online, "GISL/001")["balance_kobo"] == 0
    start(online, status=409)  # nothing left to pay

    report = online["bursar"].ok("get", "/fees/reconciliation")
    assert report["mode"] == "test" and report["counts"] == {"succeeded": 1}
    assert [e["outcome"] for e in report["events"]] == ["bad_signature"]


def test_amount_or_currency_mismatch_is_held_for_review(online):
    reference = start(online, 10_000_00)["reference"]
    # The webhook claims the right amount but Paystack, asked directly, says otherwise.
    online["remote"][reference] = success(reference, 100_00)
    assert webhook(online, {"event": "charge.success", "data": success(reference, 10_000_00)}).status_code == 200
    assert account(online, "GISL/001")["payments"] == []
    report = online["bursar"].ok("get", "/fees/reconciliation")
    [held] = report["needs_attention"]
    assert held["status"] == "mismatch" and "expected NGN 1000000" in held["detail"]

    other = start(online, 10_000_00)["reference"]
    online["remote"][other] = success(other, 10_000_00, currency="USD")
    assert online["guardian"].ok("get", f"/family/payments/{other}")["status"] == "mismatch"
    assert account(online, "GISL/001")["payments"] == []


def test_unreachable_paystack_asks_for_the_webhook_again(online):
    reference = start(online, 10_000_00)["reference"]
    # verify() raises: the reference isn't known to the fake Paystack yet.
    assert webhook(online, {"event": "charge.success", "data": success(reference, 10_000_00)}).status_code == 503
    online["remote"][reference] = success(reference, 10_000_00)
    assert online["bursar"].ok("post", f"/fees/online/{reference}/check")["status"] == "succeeded"


def test_live_keys_are_refused_unless_allowed(monkeypatch):
    monkeypatch.setenv("GISL_PAYSTACK_SECRET_KEY", "sk_live_real")
    monkeypatch.delenv("GISL_PAYSTACK_ALLOW_LIVE", raising=False)
    assert paystack.mode() == "off" and not paystack.enabled()
    assert not paystack.signature_valid(b"{}", "anything")
    monkeypatch.setenv("GISL_PAYSTACK_ALLOW_LIVE", "true")
    assert paystack.mode() == "live"
    monkeypatch.setenv("GISL_PAYSTACK_SECRET_KEY", TEST_KEY)
    assert paystack.mode() == "test"


def test_online_payment_is_off_without_a_key(money, monkeypatch):
    monkeypatch.delenv("GISL_PAYSTACK_SECRET_KEY", raising=False)
    ada = money["pupils"]["GISL/001"]
    token = money["admin"].ok("post", f"/pupils/{ada}/guardian-invitations", {"email": "mum@home.test", "full_name": "Mrs Okafor"})["token"]
    guardian = accept(token)
    view = guardian.ok("get", f"/family/children/{ada}/fees")
    assert view["online"] is False
    assert guardian.post(f"/family/invoices/{view['invoices'][0]['id']}/pay", {}).status_code == 409
