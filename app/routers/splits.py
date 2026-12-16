from fastapi import APIRouter, Depends, Header, HTTPException, Response, BackgroundTasks
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..engine import KycRequired, NothingToSplit, run_split
from ..models import Payout, SplitRun, User
from ..notify import audit
from ..payouts import dispatch_pending

router = APIRouter(prefix="/splits", tags=["splits"])


def serialize(db: Session, run: SplitRun) -> dict:
    payouts = db.scalars(select(Payout).where(Payout.split_run_id == run.id).order_by(Payout.id)).all()
    return {
        "id": run.id, "cycle_key": run.cycle_key, "trigger": run.trigger, "status": run.status,
        "income_kobo": run.income_kobo, "unallocated_kobo": run.unallocated_kobo,
        "payouts": [{"id": p.id, "rule_id": p.rule_id, "amount_kobo": p.amount_kobo, "status": p.status,
                     "reference": p.reference, "failure_reason": p.failure_reason} for p in payouts],
    }


@router.post("/run")
def manual_run(
    response: Response,
    background_tasks: BackgroundTasks,
    idempotency_key: str = Header(..., min_length=8, max_length=64),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        run, created = run_split(db, user, f"manual:{idempotency_key}", "manual")
    except KycRequired:
        raise HTTPException(403, "complete identity verification before sending money")
    except NothingToSplit:
        raise HTTPException(409, "nothing to split: no available funds or no active rules")
    audit(db, user.id, "split.manual_run", "split_run", run.id, {"created": created})
    db.commit()
    background_tasks.add_task(dispatch_pending)
    response.status_code = 201 if created else 200  # repeating the same key returns the same run
    return serialize(db, run)


@router.get("")
def list_runs(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    runs = db.scalars(select(SplitRun).where(SplitRun.user_id == user.id).order_by(SplitRun.id.desc())).all()
    return [serialize(db, r) for r in runs]


@router.get("/{run_id}")
def read_run(run_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    run = db.scalar(select(SplitRun).where(SplitRun.id == run_id, SplitRun.user_id == user.id))
    if not run:
        raise HTTPException(404, "split run not found")
    return serialize(db, run)