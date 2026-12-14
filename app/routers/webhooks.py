import hashlib
import hmac
import json
import logging
import os

from dotenv import load_dotenv
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..db import get_db
from ..ledger import get_system_account, post_transaction
from ..models import Account, PayIn, User, WebhookEvent
from ..payouts import dispatch_pending, handle_transfer_event
from ..engine import KycRequired, NothingToSplit, run_split

load_dotenv()
router = APIRouter(tags=["webhooks"])
log = logging.getLogger("paysplit")
SECRET = os.environ["PAYSTACK_SECRET_KEY"]


def valid_signature(raw: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    expected = hmac.new(SECRET.encode(), raw, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)


@router.post("/webhooks/paystack")
async def paystack_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_paystack_signature: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    raw = await request.body()  # the signature is computed over the RAW body
    if not valid_signature(raw, x_paystack_signature):
        raise HTTPException(401, "invalid signature")
    event = json.loads(raw)
    data = event["data"]
    event_id = f'{event["event"]}:{data["id"]}'  # Paystack sends no event ID: type + object ID

    # One database transaction: either everything below commits, or none of it does.
    inserted = db.execute(
        pg_insert(WebhookEvent)
        .values(provider="paystack", event_id=event_id, type=event["event"], raw=event)
        .on_conflict_do_nothing(index_elements=["provider", "event_id"])
        .returning(WebhookEvent.id)
    ).scalar_one_or_none()
    if inserted is None:  # already seen: acknowledge and change nothing
        return {"received": True, "duplicate": True}

    if event["event"] == "charge.success":
        handle_charge_success(db, data)
    elif event["event"] in ("transfer.success", "transfer.failed", "transfer.reversed"):
        handle_transfer_event(db, event["event"], data)
    db.commit()
    background_tasks.add_task(dispatch_pending)  # send any newly reserved payouts after we have replied
    return {"received": True}


def handle_charge_success(db: Session, data: dict):
    code = data["customer"]["customer_code"]
    user = db.scalar(select(User).where(User.paystack_customer_code == code))
    if not user:
        log.warning("charge.success for unknown customer %s", code)
        return  # the raw event is kept in webhook_events for manual reconciliation
    amount, fee, ref = data["amount"], data.get("fees") or 0, data["reference"]
    pay_in = PayIn(user_id=user.id, provider_ref=ref, amount_kobo=amount, fee_kobo=fee)
    db.add(pay_in)
    db.flush()  # provider_ref is unique: a second guard against crediting twice
    collection = db.scalar(
        select(Account).where(Account.user_id == user.id, Account.kind == "collection")
    )
    income = get_system_account(db, "external_income")
    post_transaction(
        db,
        "pay_in",
        f"payin:{ref}",
        [(income.id, -amount), (collection.id, amount)],
        meta={"fee_kobo": fee},
    )
    try:
        run_split(db, user, f"payin:{ref}", "payin", pay_in_id=pay_in.id)
    except (KycRequired, NothingToSplit) as exc:
        log.info("split not run for pay-in %s: %s", ref, type(exc).__name__)