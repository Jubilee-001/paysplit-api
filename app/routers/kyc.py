import hashlib
import hmac
import os
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import dojah
from ..db import get_db
from ..deps import get_current_user
from ..limits import TIER_LIMIT_KOBO, used_today
from ..models import KycVerification, User
from ..notify import audit, notify, send_pending_emails

router = APIRouter(prefix="/kyc", tags=["kyc"])
LIVENESS_MIN = float(os.getenv("LIVENESS_MIN", "80"))
MAX_FAILURES_PER_DAY = 5


class IdentityIn(BaseModel):
    id_type: Literal["nin", "bvn"]
    id_number: str = Field(pattern=r"^\d{11}$")
    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)


class LivenessIn(BaseModel):
    selfie_image: str = Field(min_length=50, max_length=3_000_000, description="base64 image; never stored")


def id_hash(id_type: str, number: str) -> str:
    key = (os.getenv("KYC_HASH_KEY") or os.environ["JWT_SECRET"]).encode()
    return hmac.new(key, f"{id_type}:{number}".encode(), hashlib.sha256).hexdigest()


def payload(db: Session, user: User) -> dict:
    limit = TIER_LIMIT_KOBO.get(user.kyc_tier, 0)
    used = used_today(db, user.id)
    recent = db.scalars(select(KycVerification).where(KycVerification.user_id == user.id)
                        .order_by(KycVerification.id.desc()).limit(5)).all()
    return {"kyc_status": user.kyc_status, "tier": user.kyc_tier, "daily_limit_kobo": limit,
            "used_today_kobo": used, "remaining_today_kobo": max(limit - used, 0),
            "recent_attempts": [{"type": v.id_type, "id_last4": v.id_last4, "status": v.status,
                                 "reason": v.reason, "at": v.created_at} for v in recent]}


def record(db: Session, user: User, id_type: str, status: str, tier: int = 0, reason=None, digits=None, h=None):
    db.add(KycVerification(user_id=user.id, id_type=id_type, id_last4=digits[-4:] if digits else None, id_hash=h, status=status, tier_granted=tier, reason=reason))
    ok = status == "verified"
    audit(db, user.id, f"kyc.{id_type}.{status}", "user", user.id,
          {"reason": reason, "id_last4": digits[-4:] if digits else None})
    notify(db, user.id, "kyc_result", "Identity verification " + ("approved" if ok else "unsuccessful"),
           f"Your {id_type.upper()} check " + (f"passed. You are now at tier {tier}." if ok else f"did not pass: {reason}."))

def too_many_failures(db: Session, user: User) -> bool:
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    count = db.scalar(select(func.count()).select_from(KycVerification).where(
        KycVerification.user_id == user.id, KycVerification.status == "failed", KycVerification.created_at >= since))
    return count >= MAX_FAILURES_PER_DAY


@router.get("/status")
def kyc_status(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return payload(db, user)


@router.post("/identity")
def verify_identity(body: IdentityIn, background_tasks: BackgroundTasks, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if user.kyc_tier >= 1:
        return payload(db, user)  # already verified: calling this again changes nothing
    if too_many_failures(db, user):
        raise HTTPException(429, "too many failed attempts, try again tomorrow")
    h = id_hash(body.id_type, body.id_number)
    taken = db.scalar(select(KycVerification.id).where(
        KycVerification.id_hash == h, KycVerification.status == "verified", KycVerification.user_id != user.id))
    if taken:
        raise HTTPException(409, "this ID is already linked to another account")
    try:
        names = dojah.lookup_names(body.id_type, body.id_number)
    except dojah.NotFound:
        record(db, user, body.id_type, "failed", reason="id not found", digits=body.id_number)
        db.commit()
        raise HTTPException(422, "ID could not be verified")
    except dojah.ProviderError:
        raise HTTPException(502, "verification provider unavailable, try again")  # nothing recorded: not the user's fault
    if not {body.first_name.strip().lower(), body.last_name.strip().lower()} <= names:
        record(db, user, body.id_type, "failed", reason="name does not match the ID record", digits=body.id_number)
        db.commit()
        raise HTTPException(422, "name does not match the ID record")
    record(db, user, body.id_type, "verified", tier=1, digits=body.id_number, h=h)
    user.kyc_status, user.kyc_tier = "verified", 1
    db.commit()
    background_tasks.add_task(send_pending_emails)
    return payload(db, user)


@router.post("/liveness")
def verify_liveness(body: LivenessIn, background_tasks: BackgroundTasks, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if user.kyc_tier < 1:
        raise HTTPException(403, "verify your NIN or BVN first")
    if user.kyc_tier >= 2:
        return payload(db, user)
    if too_many_failures(db, user):
        raise HTTPException(429, "too many failed attempts, try again tomorrow")
    try:
        result = dojah.check_liveness(body.selfie_image)  # the image is sent to the provider and never stored
    except dojah.NotFound:
        record(db, user, "liveness", "failed", reason="image rejected")
        db.commit()
        raise HTTPException(422, "image could not be processed")
    except dojah.ProviderError:
        raise HTTPException(502, "verification provider unavailable, try again")
    passed = (result["face_detected"] and not result["multiface"] and result["live"]
              and result["probability"] >= LIVENESS_MIN)
    if not passed:
        record(db, user, "liveness", "failed", reason="liveness check failed")
        db.commit()
        raise HTTPException(422, "liveness check failed")
    record(db, user, "liveness", "verified", tier=2)
    user.kyc_tier = 2
    db.commit()
    background_tasks.add_task(send_pending_emails)
    return payload(db, user)