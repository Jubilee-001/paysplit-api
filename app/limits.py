from datetime import datetime, time, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Payout, SplitRun

# Per UTC day, in kobo: tier 1 = NGN 200,000, tier 2 = NGN 5,000,000
TIER_LIMIT_KOBO = {0: 0, 1: 20_000_000, 2: 500_000_000}


def used_today(db: Session, user_id: int) -> int:
    day_start = datetime.combine(datetime.now(timezone.utc).date(), time.min, tzinfo=timezone.utc)
    total = db.scalar(
        select(func.coalesce(func.sum(Payout.amount_kobo), 0)).select_from(Payout)
        .join(SplitRun, SplitRun.id == Payout.split_run_id)
        .where(SplitRun.user_id == user_id, Payout.created_at >= day_start,
               Payout.status.in_(("pending", "processing", "success"))))
    return int(total)