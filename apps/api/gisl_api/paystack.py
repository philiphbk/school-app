"""Paystack: start a payment, verify it server-side, check webhook signatures.

Online payments are off unless GISL_PAYSTACK_SECRET_KEY is set. A live key
(sk_live_…) is refused unless GISL_PAYSTACK_ALLOW_LIVE=true, so a school
reconciles in test mode first. The secret key never leaves the API.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import urllib.error
import urllib.request
from typing import Any

DEFAULT_BASE_URL = "https://api.paystack.co"


class PaystackError(RuntimeError):
    pass


def secret_key() -> str | None:
    key = (os.getenv("GISL_PAYSTACK_SECRET_KEY") or "").strip()
    if not key:
        return None
    if key.startswith("sk_live_") and os.getenv("GISL_PAYSTACK_ALLOW_LIVE", "").lower() != "true":
        return None
    return key


def enabled() -> bool:
    return secret_key() is not None


def mode() -> str:
    key = secret_key()
    if key is None:
        return "off"
    return "live" if key.startswith("sk_live_") else "test"


def _request(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    key = secret_key()
    if key is None:
        raise PaystackError("Online payments aren't set up.")
    base = (os.getenv("GISL_PAYSTACK_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310 - fixed https base URL
            payload = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        try:
            message = json.loads(error.read().decode()).get("message")
        except (ValueError, AttributeError):
            message = None
        raise PaystackError(message or f"Paystack answered {error.code}.") from error
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        raise PaystackError("Couldn't reach Paystack. Try again in a moment.") from error
    if not payload.get("status"):
        raise PaystackError(payload.get("message") or "Paystack refused the request.")
    return payload.get("data") or {}


def initialize(*, email: str, amount_kobo: int, reference: str, callback_url: str, metadata: dict[str, Any]) -> dict:
    """Returns authorization_url, access_code and reference."""
    return _request(
        "POST",
        "/transaction/initialize",
        {
            "email": email,
            "amount": amount_kobo,
            "currency": "NGN",
            "reference": reference,
            "callback_url": callback_url,
            "metadata": metadata,
        },
    )


def verify(reference: str) -> dict:
    """The transaction as Paystack holds it: status, amount (kobo), currency…"""
    from urllib.parse import quote

    return _request("GET", f"/transaction/verify/{quote(reference, safe='')}")


def signature_valid(raw_body: bytes, signature: str | None) -> bool:
    """Paystack signs the raw webhook body with HMAC-SHA512 of the secret key."""
    key = secret_key()
    if not key or not signature:
        return False
    expected = hmac.new(key.encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)
