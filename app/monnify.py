import base64
import os
import time
from decimal import Decimal

import httpx

BASE = os.getenv("MONNIFY_BASE_URL", "https://sandbox.monnify.com")
# Codes where Monnify says the transfer definitely did not happen. Anything else is treated as unknown.
DEFINITE = {"D01", "D02", "D03"}
STATUS_MAP = {"SUCCESS": "success", "COMPLETED": "success",
              "FAILED": "failed", "EXPIRED": "failed", "REVERSED": "reversed"}
_cache = {"token": None, "expires": 0.0}


class ProviderError(Exception):
    def __init__(self, message: str, ambiguous: bool = False, code: str | None = None):
        super().__init__(message)
        self.ambiguous = ambiguous  # True when we cannot tell whether the transfer happened
        self.code = code


def _token() -> str:
    if _cache["token"] and time.monotonic() < _cache["expires"]:
        return _cache["token"]
    key, secret = os.environ["MONNIFY_API_KEY"], os.environ["MONNIFY_SECRET_KEY"]
    basic = base64.b64encode(f"{key}:{secret}".encode()).decode()
    try:
        r = httpx.post(f"{BASE}/api/v1/auth/login", headers={"Authorization": f"Basic {basic}"}, timeout=45)
        body = r.json()["responseBody"]
        token, ttl = body["accessToken"], int(body.get("expiresIn", 300))
    except (httpx.TransportError, ValueError, KeyError, TypeError) as exc:
        raise ProviderError(f"monnify authentication failed: {exc}", ambiguous=True)
    _cache.update(token=token, expires=time.monotonic() + max(ttl - 30, 0))
    return token


def _call(method: str, path: str, **kwargs) -> dict:
    headers = {"Authorization": f"Bearer {_token()}"}
    try:
        r = httpx.request(method, BASE + path, headers=headers, timeout=45, **kwargs)
    except httpx.TransportError as exc:
        raise ProviderError(f"network error: {exc}", ambiguous=True)
    try:
        body = r.json()
    except ValueError:
        raise ProviderError(f"unreadable response ({r.status_code})", ambiguous=True)
    if r.status_code >= 500:
        raise ProviderError(body.get("responseMessage", "provider error"), ambiguous=True)
    if not body.get("requestSuccessful"):
        code = str(body.get("responseCode", ""))
        raise ProviderError(body.get("responseMessage", "request rejected"),
                            ambiguous=code not in DEFINITE, code=code)
    return body["responseBody"]


def _normalize(data: dict) -> dict:
    raw = data.get("status", "")
    return {"status": STATUS_MAP.get(raw, "pending"), "raw_status": raw,
            "transfer_code": data.get("transactionReference"),
            "fee": data.get("totalFee", data.get("fee")),
            "message": data.get("comment") or data.get("transactionDescription")}


def initiate_transfer(amount_kobo: int, bank_code: str, account_number: str, account_name: str,
                      reference: str, narration: str) -> dict:
    body = {
        "amount": float(Decimal(amount_kobo) / 100),  # Monnify takes naira; we keep kobo everywhere else
        "reference": reference,
        "narration": narration,
        "destinationBankCode": bank_code,
        "destinationAccountNumber": account_number,
        "destinationAccountName": account_name,
        "currency": "NGN",
        "sourceAccountNumber": os.environ["MONNIFY_SOURCE_ACCOUNT"],
    }
    return _normalize(_call("POST", "/api/v2/disbursements/single", json=body))


def verify_transfer(reference: str) -> dict:
    return _normalize(_call("GET", "/api/v2/disbursements/single/summary", params={"reference": reference}))


def authorize_transfer(reference: str, otp: str) -> dict:
    return _normalize(_call("POST", "/api/v2/disbursements/single/validate-otp",
                            json={"reference": reference, "authorizationCode": otp}))