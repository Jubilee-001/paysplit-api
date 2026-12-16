import os

import httpx

BASE = os.getenv("DOJAH_BASE_URL", "https://sandbox.dojah.io")


class NotFound(Exception):
    pass


class ProviderError(Exception):
    pass


def _request(method: str, path: str, **kwargs) -> dict:
    headers = {"Authorization": os.environ["DOJAH_SECRET_KEY"], "AppId": os.environ["DOJAH_APP_ID"]}
    try:
        r = httpx.request(method, BASE + path, headers=headers, timeout=45, **kwargs)
    except httpx.TransportError as exc:
        raise ProviderError(f"network error: {exc}")
    if r.status_code in (400, 404, 422):
        raise NotFound()
    if r.status_code != 200:
        raise ProviderError(f"unexpected status {r.status_code}")
    try:
        return r.json()["entity"]
    except (ValueError, KeyError, TypeError):
        raise ProviderError("unreadable response")


def lookup_names(id_type: str, number: str) -> set[str]:
    if id_type == "nin":
        entity = _request("GET", "/api/v1/kyc/nin", params={"nin": number})
    else:
        entity = _request("GET", "/api/v1/kyc/bvn/full", params={"bvn": number})
    return {str(entity[k]).strip().lower() for k in ("first_name", "middle_name", "last_name") if entity.get(k)}


def check_liveness(image_b64: str) -> dict:
    entity = _request("POST", "/api/v1/ml/liveness", json={"image": image_b64})
    face, live = entity.get("face") or {}, entity.get("liveness") or {}
    return {"face_detected": bool(face.get("face_detected")), "multiface": bool(face.get("multiface_detected")),
            "live": bool(live.get("liveness_check")), "probability": float(live.get("liveness_probability") or 0)}