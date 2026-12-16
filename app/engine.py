import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from .allocation import Rule, allocate
from .ledger import post_transaction
from .models import Account, PayIn, Payout, SplitRule, SplitRun, User
from .limits import TIER_LIMIT_KOBO, used_today
from .notify import audit, naira, notify

REQUIRE_KYC = os.getenv("REQUIRE_KYC", "true").lower() == "true"


class KycRequired(Exception):
    pass


class NothingToSplit(Exception):
    pass


def user_account(db: Session, user_id: int, kind: str, name: str) -> Account:
    acct = db.scalar(select(Account).where(Account.user_id == user_id, Account.kind == kind))
    if not acct:
        acct = Account(user_id=user_id, kind=kind, name=name)
        db.add(acct)
        db.flush()
    return acct


def run_split(db: Session, user: User, cycle_key: str, trigger: str, pay_in_id: int | None = None):
    """Idempotent per (user, cycle_key). Splits only pay-ins that no run has consumed yet."""
    if REQUIRE_KYC and user.kyc_tier < 1:
        raise KycRequired()

    # Lock the user's collection account: concurrent runs for one user now queue up.
    collection = db.scalar(
        select(Account).where(Account.user_id == user.id, Account.kind == "collection").with_for_update()
    )
    existing = db.scalar(select(SplitRun).where(SplitRun.user_id == user.id, SplitRun.cycle_key == cycle_key))
    if existing:
        return existing, False  # the same cycle never runs twice

    q = select(PayIn).where(PayIn.user_id == user.id, PayIn.split_run_id.is_(None)).order_by(PayIn.id)
    if pay_in_id is not None:
        q = q.where(PayIn.id == pay_in_id)
    pay_ins = db.scalars(q).all()
    income = sum(p.amount_kobo for p in pay_ins)
    if income <= 0 or income > collection.balance_kobo:
        raise NothingToSplit()
    rules = db.scalars(select(SplitRule).where(SplitRule.user_id == user.id, SplitRule.active.is_(True))).all()
    if not rules:
        raise NothingToSplit()

    allocs, unallocated = allocate(income, [Rule(r.id, r.kind, r.value, r.priority) for r in rules])
    by_id = {r.id: r for r in rules}

    run = SplitRun(user_id=user.id, cycle_key=cycle_key, trigger=trigger,
                   income_kobo=income, unallocated_kobo=unallocated, status="processing")
    db.add(run)
    db.flush()
    for p in pay_ins:
        p.split_run_id = run.id  # these pay-ins are now consumed
    in_flight = user_account(db, user.id, "in_flight", "In-flight payouts")
    limit = TIER_LIMIT_KOBO.get(user.kyc_tier, 0) if REQUIRE_KYC else 10**15
    remaining_limit = limit - used_today(db, user.id)

    pending = 0
    for a in allocs:
        rule = by_id[a.rule_id]
        ref = f"paysplit-run{run.id}-rule{rule.id}"  # deterministic: doubles as the transfer reference
        if rule.savings_account_id:
            if a.amount_kobo > 0:
                post_transaction(db, "split_to_savings", f"split-{ref}",
                                 [(collection.id, -a.amount_kobo), (rule.savings_account_id, a.amount_kobo)])
            continue
        if a.skipped:
            db.add(Payout(split_run_id=run.id, rule_id=rule.id, amount_kobo=0, reference=ref,
                          status="skipped", failure_reason="not enough funds left for this rule"))
            continue
        if a.amount_kobo == 0:
            continue
        if a.amount_kobo > remaining_limit:
            db.add(Payout(split_run_id=run.id, rule_id=rule.id, amount_kobo=0, reference=ref,
                          status="skipped", failure_reason="daily limit reached for your verification tier"))
            continue
        remaining_limit -= a.amount_kobo
        db.add(Payout(split_run_id=run.id, rule_id=rule.id, amount_kobo=a.amount_kobo,
                      reference=ref, status="pending"))
        db.flush()
        post_transaction(db, "payout_reserve", f"reserve-{ref}",
                         [(collection.id, -a.amount_kobo), (in_flight.id, a.amount_kobo)])
        pending += 1

    run.status = "processing" if pending else "completed"
    audit(db, user.id, "split_run.created", "split_run", run.id,
          {"trigger": trigger, "income_kobo": income, "unallocated_kobo": unallocated}, actor="system")
    if not pending:  # nothing goes to an outside account, so the run is already complete
        notify(db, user.id, "split_completed", "Your salary split is done",
               f"Run #{run.id} split {naira(income)} across your savings and balance.")
    db.flush()
    return run, True