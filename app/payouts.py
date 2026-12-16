import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import monnify
from .db import SessionLocal
from .engine import user_account
from .ledger import get_system_account, post_transaction
from .models import Account, Beneficiary, Payout, SplitRule, SplitRun
from .notify import audit, naira, notify, send_pending_emails


log = logging.getLogger("paysplit")
FINAL = ("success", "failed", "reversed", "skipped")
FAILURE_STATUSES = {"failed", "abandoned", "blocked", "rejected"}


def _accounts(db: Session, payout: Payout):
    run = db.get(SplitRun, payout.split_run_id)
    collection = db.scalar(select(Account).where(Account.user_id == run.user_id, Account.kind == "collection"))
    in_flight = user_account(db, run.user_id, "in_flight", "In-flight payouts")
    return run, collection, in_flight


def refresh_run(db: Session, run: SplitRun):
    statuses = db.scalars(select(Payout.status).where(Payout.split_run_id == run.id)).all()
    if any(s not in FINAL for s in statuses):
        return
    final = "completed" if all(s in ("success", "skipped") for s in statuses) else "partial"
    if run.status == final:
        return
    run.status = final
    ok = sum(1 for s in statuses if s == "success")
    note = "" if final == "completed" else " Some payouts failed or were skipped: check your payouts list."
    notify(db, run.user_id, "split_completed", "Your salary split is done",
           f"Run #{run.id} finished with {ok} of {len(statuses)} payouts successful.{note}")
    audit(db, run.user_id, f"split_run.{final}", "split_run", run.id, actor="system")


def mark_success(db: Session, payout: Payout, transfer_code: str | None = None):
    if payout.status not in ("pending", "processing"):
        return  # already final: a repeated webhook changes nothing
    run, collection, in_flight = _accounts(db, payout)
    paid_out = get_system_account(db, "external_payout")
    post_transaction(db, "payout_settle", f"settle-{payout.reference}",
                     [(in_flight.id, -payout.amount_kobo), (paid_out.id, payout.amount_kobo)])
    payout.status = "success"
    payout.provider_transfer_code = transfer_code or payout.provider_transfer_code
    audit(db, run.user_id, "payout.success", "payout", payout.id, {"reference": payout.reference}, actor="system")
    db.flush()
    refresh_run(db, run)


def mark_failed(db: Session, payout: Payout, reason: str | None, status: str = "failed"):
    run, collection, in_flight = _accounts(db, payout)
    if payout.status in ("pending", "processing"):  # still reserved: release it back
        post_transaction(db, "payout_release", f"release-{payout.reference}",
                         [(in_flight.id, -payout.amount_kobo), (collection.id, payout.amount_kobo)])
    elif payout.status == "success" and status == "reversed":  # the bank returned money that had left
        paid_out = get_system_account(db, "external_payout")
        post_transaction(db, "payout_reversal", f"reversal-{payout.reference}",
                         [(paid_out.id, -payout.amount_kobo), (collection.id, payout.amount_kobo)])
    else:
        return
    payout.status = status
    payout.failure_reason = (reason or status)[:255]
    rule = db.get(SplitRule, payout.rule_id)
    notify(db, run.user_id, "transfer_failed" if status == "failed" else "transfer_reversed",
           "A payout did not go through" if status == "failed" else "A payout was reversed",
           f"{naira(payout.amount_kobo)} for '{rule.label}' was not delivered ({payout.failure_reason}). "
           "The money is back in your available balance.")
    audit(db, run.user_id, f"payout.{status}", "payout", payout.id,
          {"reference": payout.reference, "reason": payout.failure_reason}, actor="system")
    db.flush()
    refresh_run(db, run)


def apply_status(db: Session, payout: Payout, provider_status: str, transfer_code=None, reason=None):
    if provider_status == "success":
        mark_success(db, payout, transfer_code)
    elif provider_status == "reversed":
        mark_failed(db, payout, reason or "transfer reversed", status="reversed")
    elif provider_status in FAILURE_STATUSES:
        mark_failed(db, payout, reason or f"transfer {provider_status}")
    elif payout.status == "pending":  # pending, otp, queued, ...: accepted but not finished
        payout.status = "processing"
        payout.provider_transfer_code = transfer_code or payout.provider_transfer_code


def resolve_unknown(db: Session, payout: Payout, exc: monnify.ProviderError):
    """A send failed or timed out: ask monnify what really happened before touching any money."""
    log.warning("transfer %s: %s", payout.reference, exc)
    try:
        data = monnify.verify_transfer(payout.reference)
    except monnify.ProviderError as check:
        if exc.ambiguous or check.ambiguous:
            return  # unknown: it stays pending, and retrying is safe because the reference is unique
        mark_failed(db, payout, str(exc))  # monnify rejected it and has no record of it
        return
    apply_status(db, payout, data["status"], data.get("transfer_code"), data.get("message"))


def send_payout(db: Session, payout_id: int):
    payout = db.scalar(select(Payout).where(Payout.id == payout_id).with_for_update())
    if not payout or payout.status != "pending":
        db.rollback()
        return  # already sent or finished: calling this twice is harmless
    rule = db.get(SplitRule, payout.rule_id)
    ben = db.get(Beneficiary, rule.beneficiary_id)
    try:
        data = monnify.initiate_transfer(payout.amount_kobo, ben.bank_code, ben.account_number,
                                         ben.name, payout.reference, f"PaySplit {rule.label}"[:50])
    except monnify.ProviderError as exc:
        resolve_unknown(db, payout, exc)
    else:
        apply_status(db, payout, data["status"], data.get("transfer_code"), data.get("message"))
    db.commit()


def handle_transfer_event(db: Session, event_type: str, data: dict):
    payout = db.scalar(select(Payout).where(Payout.reference == data.get("reference")).with_for_update())
    if not payout:
        log.warning("transfer event for unknown reference %s", data.get("reference"))
        return
    status = {"transfer.success": "success", "transfer.failed": "failed",
              "transfer.reversed": "reversed"}[event_type]
    apply_status(db, payout, status, data.get("transfer_code"), data.get("reason"))


def dispatch_pending():
    with SessionLocal() as db:
        ids = db.scalars(select(Payout.id).where(Payout.status == "pending").order_by(Payout.id)).all()
    for pid in ids:
        with SessionLocal() as db:
            send_payout(db, pid)
            send_pending_emails()


def reconcile_processing():
    """Safety net for lost webhooks: ask monnify about every payout still in 'processing'."""
    with SessionLocal() as db:
        ids = db.scalars(select(Payout.id).where(Payout.status == "processing")).all()
    for pid in ids:
        with SessionLocal() as db:
            payout = db.scalar(select(Payout).where(Payout.id == pid).with_for_update())
            if payout and payout.status == "processing":
                try:
                    data = monnify.verify_transfer(payout.reference)
                    apply_status(db, payout, data["status"], data.get("transfer_code"), data.get("message"))
                except monnify.ProviderError as exc:
                    log.warning("verify failed for %s: %s", payout.reference, exc)
                db.commit()
                send_pending_emails()
