import hmac
import os

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException
from sqlalchemy import func, select

from ..db import SessionLocal
from ..engine import KycRequired, NothingToSplit, run_split
from ..models import PayIn, User
from ..payouts import dispatch_pending, reconcile_processing

router = APIRouter(prefix="/internal", tags=["internal"])


def check_secret(value: str | None):
    expected = os.environ.get("CRON_SECRET", "")
    if not expected or not value or not hmac.compare_digest(value, expected):
        raise HTTPException(401, "unauthorized")


@router.post("/dispatch")
def dispatch(background_tasks: BackgroundTasks, x_cron_secret: str | None = Header(default=None)):
    check_secret(x_cron_secret)
    background_tasks.add_task(dispatch_pending)
    background_tasks.add_task(reconcile_processing)
    return {"queued": True}


@router.post("/run-cycles")
def run_cycles(background_tasks: BackgroundTasks, x_cron_secret: str | None = Header(default=None)):
    check_secret(x_cron_secret)
    with SessionLocal() as db:
        user_ids = db.scalars(select(PayIn.user_id).where(PayIn.split_run_id.is_(None)).distinct()).all()
    ran = skipped = 0
    for uid in user_ids:
        with SessionLocal() as db:
            user = db.get(User, uid)
            newest = db.scalar(select(func.max(PayIn.id)).where(PayIn.user_id == uid, PayIn.split_run_id.is_(None)))
            try:
                _, created = run_split(db, user, f"cycle:{newest}", "schedule")
                db.commit()
                ran += 1 if created else 0
                skipped += 0 if created else 1
            except (KycRequired, NothingToSplit):
                db.rollback()  # run_split raises before writing anything
                skipped += 1
    background_tasks.add_task(dispatch_pending)
    return {"users_checked": len(user_ids), "runs_created": ran, "skipped": skipped}