import logging
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Account, PasswordResetToken, User
from ..notify import audit, send_email_now
from ..security import (
    decode_token,
    hash_password,
    hash_reset_token,
    make_token,
    new_reset_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])
log = logging.getLogger("paysplit")


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class RefreshBody(BaseModel):
    refresh_token: str


class ForgotBody(BaseModel):
    email: EmailStr


class ResetBody(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


@router.post("/signup", status_code=201)
def signup(body: Credentials, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "email already registered")
    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    db.add(Account(user_id=user.id, kind="collection", name="Collection account"))
    audit(db, user.id, "auth.signup", "user", user.id)
    db.commit()
    return {"id": user.id, "email": user.email}


@router.post("/login")
def login(body: Credentials, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        audit(db, user.id if user else None, "auth.login_failed", meta={"email": body.email.lower()[:3] + "***"})
        db.commit()
        raise HTTPException(401, "invalid email or password")  # same message for both cases
    audit(db, user.id, "auth.login", "user", user.id)
    db.commit()
    return {
        "access_token": make_token(user.id, "access", 15),
        "refresh_token": make_token(user.id, "refresh", 60 * 24 * 7),
        "token_type": "bearer",
    }


@router.post("/refresh")
def refresh(body: RefreshBody):
    try:
        payload = decode_token(body.refresh_token, "refresh")
    except jwt.PyJWTError:
        raise HTTPException(401, "invalid or expired token")
    return {"access_token": make_token(int(payload["sub"]), "access", 15), "token_type": "bearer"}


@router.post("/forgot-password")
def forgot_password(body: ForgotBody, background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user:
        raw, hashed = new_reset_token()
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hashed,
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
            )
        )
        audit(db, user.id, "auth.password_reset_requested", "user", user.id)
        db.commit()
        background_tasks.add_task(send_email_now, user.email, "Reset your PaySplit password",
                                  f"Your reset code (valid 30 minutes): {raw}\nIf you did not ask for this, ignore this email.")
    return {"message": "if that email exists, a reset link has been sent"}  # same answer either way


@router.post("/reset-password")
def reset_password(body: ResetBody, db: Session = Depends(get_db)):
    row = db.scalar(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == hash_reset_token(body.token))
    )
    if not row or row.used_at or row.expires_at < datetime.now(timezone.utc):
        raise HTTPException(400, "invalid or expired token")
    user = db.get(User, row.user_id)
    user.password_hash = hash_password(body.new_password)
    row.used_at = datetime.now(timezone.utc)
    audit(db, user.id, "auth.password_reset", "user", user.id)
    db.commit()
    return {"message": "password updated"}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"id": user.id, "email": user.email, "kyc_status": user.kyc_status}