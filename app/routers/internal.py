import hmac
import os

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException

from ..payouts import dispatch_pending, reconcile_processing

router = APIRouter(prefix="/internal", tags=["internal"])


@router.post("/dispatch")
def dispatch(background_tasks: BackgroundTasks, x_cron_secret: str | None = Header(default=None)):
    expected = os.environ.get("CRON_SECRET", "")
    if not expected or not x_cron_secret or not hmac.compare_digest(x_cron_secret, expected):
        raise HTTPException(401, "unauthorized")
    background_tasks.add_task(dispatch_pending)
    background_tasks.add_task(reconcile_processing)
    return {"queued": True}