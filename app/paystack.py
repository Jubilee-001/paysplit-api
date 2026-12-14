import os

import httpx

BASE = "https://api.paystack.co"


class ProviderError(Exception):
    def __init__(self, message: str, ambiguous: bool = False):
        super().__init__(message)
        self.ambiguous = ambiguous  # True when we cannot tell whether Paystack received the request


def _call(method: str, path: str, **kwargs):
    headers = {"Authorization": f"Bearer {os.environ['PAYSTACK_SECRET_KEY']}"}
    try:
        r = httpx.request(method, BASE + path, headers=headers, timeout=30, **kwargs)
    except httpx.TransportError as exc:
        raise ProviderError(f"network error: {exc}", ambiguous=True)
    try:
        body = r.json()
    except ValueError:
        raise ProviderError(f"unreadable response ({r.status_code})", ambiguous=True)
    if r.status_code >= 500:
        raise ProviderError(body.get("message", "provider error"), ambiguous=True)
    if not body.get("status"):
        raise ProviderError(body.get("message", "request rejected"), ambiguous=False)
    return body["data"]


def create_recipient(name: str, account_number: str, bank_code: str):
    return _call("POST", "/transferrecipient", json={
        "type": "nuban", "name": name, "account_number": account_number,
        "bank_code": bank_code, "currency": "NGN"})


def initiate_transfer(amount_kobo: int, recipient_code: str, reference: str, reason: str):
    return _call("POST", "/transfer", json={
        "source": "balance", "amount": amount_kobo, "recipient": recipient_code,
        "reference": reference, "reason": reason})


def verify_transfer(reference: str):
    return _call("GET", f"/transfer/verify/{reference}")