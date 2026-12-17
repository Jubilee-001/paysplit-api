import logging
import os
from datetime import datetime, timezone, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import SessionLocal
from .models import AuditLog, Notification, User

log = logging.getLogger("paysplit")


def naira(kobo: int) -> str:
    return f"NGN {kobo / 100:,.2f}"


def notify(db: Session, user_id: int, kind: str, title: str, body: str, email: bool = True):
    """Written in the caller's transaction: if the money change rolls back, so does the notification."""
    db.add(Notification(user_id=user_id, kind=kind, title=title[:140], body=body[:1000], email=email))


def audit(db: Session, user_id: int | None, action: str, entity: str | None = None,
          entity_id=None, meta: dict | None = None, actor: str = "user"):
    db.add(AuditLog(user_id=user_id, actor=actor, action=action, entity=entity,
                    entity_id=None if entity_id is None else str(entity_id), meta=meta))


def send_email_now(to: str, subject: str, text: str):
    key = os.getenv("RESEND_API_KEY")
    if not key:
        log.warning("RESEND_API_KEY not set: email to %s not sent", to)
        return
    sender = os.getenv("EMAIL_FROM", "PaySplit <onboarding@resend.dev>")
    try:
        r = httpx.post("https://api.resend.com/emails", timeout=30,
                       headers={"Authorization": f"Bearer {key}"},
                       json={"from": sender, "to": [to], "subject": subject, "text": text})
        if r.status_code >= 300:
            log.warning("resend rejected email: %s", r.status_code)
    except httpx.TransportError as exc:
        log.warning("email failed: %s", exc)


def send_pending_emails():
    key = os.getenv("RESEND_API_KEY")
    if not key:
        return
    sender = os.getenv("EMAIL_FROM", "PaySplit <onboarding@resend.dev>")
    with SessionLocal() as db:
        ids = db.scalars(select(Notification.id).where(
            Notification.created_at > datetime.now(timezone.utc) - timedelta(hours=24))
            .where(Notification.email.is_(True), Notification.emailed_at.is_(None))
            .order_by(Notification.id).limit(50)).all()
    for nid in ids:
        with SessionLocal() as db:
            n = db.scalar(select(Notification).where(Notification.id == nid).with_for_update(skip_locked=True))
            if not n or n.emailed_at:
                continue  # another worker has it, or it was already sent
            user = db.get(User, n.user_id)
            try:
                r = httpx.post("https://api.resend.com/emails", timeout=30,
                               headers={"Authorization": f"Bearer {key}"},
                               json={"from": sender, "to": [user.email], "subject": n.title, "text": n.body})
                if r.status_code < 300:
                    n.emailed_at, n.email_error = datetime.now(timezone.utc), None
                elif r.status_code in (400, 422):  # permanent: invalid recipient or payload
                    n.emailed_at = datetime.now(timezone.utc)
                    n.email_error = f"resend {r.status_code}: {r.text[:150]}"
                else:  # 401/403 (key problem), 429, 5xx: temporary, the next run retries
                    n.email_error = f"resend {r.status_code}"  # temporary: the next tick retries
            except httpx.TransportError as exc:
                n.email_error = f"network: {exc}"[:255]
            db.commit()