import hashlib
import hmac
import json
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from .. import monnify
from ..db import get_db
from ..models import Payout, WebhookEvent
from ..payouts import apply_status

router = APIRouter(tags=["webhooks"])
log = logging.getLogger("paysplit")
EVENTS = {"SUCCESSFUL_DISBURSEMENT", "FAILED_DISBURSEMENT", "REVERSED_DISBURSEMENT"}


def valid_signature(raw: bytes, signature: str | None) -> bool:
    secret = os.environ["MONNIFY_SECRET_KEY"].encode()
    expected = hmac.new(secret, raw, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature or "")


def process(db: Session, raw: bytes, signature: str | None):
    if "sandbox" not in monnify.BASE and not valid_signature(raw, signature):
        raise HTTPException(401, "invalid signature")  # production events are always signed
    try:
        event = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "invalid json")
    event_type, data = event.get("eventType"), event.get("eventData") or {}
    reference = data.get("reference")
    if event_type not in EVENTS or not reference:
        return {"received": True, "ignored": True}

    event_id = f"{event_type}:{data.get('transactionReference') or reference}"
    inserted = db.execute(
        pg_insert(WebhookEvent)
        .values(provider="monnify", event_id=event_id, type=event_type, raw=event)
        .on_conflict_do_nothing(index_elements=["provider", "event_id"])
        .returning(WebhookEvent.id)
    ).scalar_one_or_none()
    if inserted is None:
        return {"received": True, "duplicate": True}

    payout = db.scalar(select(Payout).where(Payout.reference == reference).with_for_update())
    if payout:
        try:  # never trust the payload: ask Monnify what really happened
            result = monnify.verify_transfer(reference)
        except monnify.ProviderError as exc:
            log.warning("could not verify %s after webhook: %s", reference, exc)  # reconcile will catch it
        else:
            apply_status(db, payout, result["status"], result.get("transfer_code"), result.get("message"))
    db.commit()
    return {"received": True}


@router.post("/webhooks/monnify")
async def monnify_webhook(request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    return await run_in_threadpool(process, db, raw, request.headers.get("monnify-signature"))