from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Account, Beneficiary, LedgerEntry, LedgerTransaction, Payout, SplitRule, SplitRun, User

router = APIRouter(tags=["reports"])


@router.get("/balances")
def balances(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.execute(
        select(Account.kind, func.coalesce(func.sum(Account.balance_kobo), 0))
        .where(Account.user_id == user.id).group_by(Account.kind)
    ).all()
    by_kind = {kind: int(total) for kind, total in rows}
    available, savings, in_flight = (by_kind.get(k, 0) for k in ("collection", "savings", "in_flight"))
    return {"currency": "NGN", "available_kobo": available, "savings_kobo": savings,
            "in_flight_kobo": in_flight, "total_kobo": available + savings + in_flight}


@router.get("/transactions")
def transactions(
    limit: int = Query(20, ge=1, le=100),
    before_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    q = (select(LedgerEntry, LedgerTransaction, Account)
         .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
         .join(Account, Account.id == LedgerEntry.account_id)
         .where(Account.user_id == user.id).order_by(LedgerEntry.id.desc()).limit(limit + 1))
    if before_id:
        q = q.where(LedgerEntry.id < before_id)
    rows = db.execute(q).all()
    page = rows[:limit]
    return {
        "items": [{"id": e.id, "kind": t.kind, "reference": t.reference, "account": a.name,
                   "account_kind": a.kind, "amount_kobo": e.amount_kobo, "created_at": e.created_at}
                  for e, t, a in page],
        "next_before_id": page[-1][0].id if len(rows) > limit else None,  # pass this as before_id for the next page
    }


@router.get("/payouts")
def payouts(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.execute(
        select(Payout, SplitRule).join(SplitRun, SplitRun.id == Payout.split_run_id)
        .join(SplitRule, SplitRule.id == Payout.rule_id)
        .where(SplitRun.user_id == user.id).order_by(Payout.id.desc())
    ).all()
    return [{"id": p.id, "reference": p.reference, "label": r.label, "amount_kobo": p.amount_kobo,
             "status": p.status, "failure_reason": p.failure_reason, "created_at": p.created_at}
            for p, r in rows]


@router.get("/receipts/{payout_id}")
def receipt(payout_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = db.execute(
        select(Payout, SplitRun, SplitRule).join(SplitRun, SplitRun.id == Payout.split_run_id)
        .join(SplitRule, SplitRule.id == Payout.rule_id)
        .where(Payout.id == payout_id, SplitRun.user_id == user.id)  # someone else's payout is a 404
    ).first()
    if not row:
        raise HTTPException(404, "receipt not found")
    payout, run, rule = row
    ben = db.get(Beneficiary, rule.beneficiary_id) if rule.beneficiary_id else None
    return {
        "receipt_no": payout.reference, "status": payout.status, "amount_kobo": payout.amount_kobo,
        "currency": "NGN", "description": rule.label,
        "beneficiary": ben.name if ben else None, "bank_code": ben.bank_code if ben else None,
        "account_masked": ("******" + ben.account_number[-4:]) if ben else None,
        "split_run_id": run.id, "cycle_key": run.cycle_key,
        "provider_transfer_code": payout.provider_transfer_code,
        "failure_reason": payout.failure_reason, "created_at": payout.created_at,
    }


@router.get("/statements")
def statement(start: date, end: date, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if end < start or (end - start).days > 366:
        raise HTTPException(400, "invalid date range")
    start_dt = datetime.combine(start, time.min, tzinfo=timezone.utc)
    end_dt = datetime.combine(end + timedelta(days=1), time.min, tzinfo=timezone.utc)
    mine = select(Account.id).where(Account.user_id == user.id)
    opening = db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_kobo), 0))
                        .where(LedgerEntry.account_id.in_(mine), LedgerEntry.created_at < start_dt))
    rows = db.execute(
        select(LedgerEntry, LedgerTransaction, Account)
        .join(LedgerTransaction, LedgerTransaction.id == LedgerEntry.transaction_id)
        .join(Account, Account.id == LedgerEntry.account_id)
        .where(Account.user_id == user.id, LedgerEntry.created_at >= start_dt, LedgerEntry.created_at < end_dt)
        .order_by(LedgerEntry.id)
    ).all()
    credits = sum(e.amount_kobo for e, _, _ in rows if e.amount_kobo > 0)
    debits = sum(e.amount_kobo for e, _, _ in rows if e.amount_kobo < 0)
    return {"start": start, "end": end, "opening_kobo": int(opening), "credits_kobo": credits,
            "debits_kobo": debits, "closing_kobo": int(opening) + credits + debits,
            "note": "all movements across your accounts; transfers between your own accounts appear as offsetting pairs",
            "entries": [{"id": e.id, "kind": t.kind, "reference": t.reference, "account": a.name,
                         "amount_kobo": e.amount_kobo, "created_at": e.created_at} for e, t, a in rows]}