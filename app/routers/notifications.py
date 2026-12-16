from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import AuditLog, Notification, User

router = APIRouter(tags=["notifications"])


@router.get("/notifications")
def list_notifications(limit: int = Query(20, ge=1, le=100), before_id: int | None = None,
                       db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = select(Notification).where(Notification.user_id == user.id).order_by(Notification.id.desc()).limit(limit + 1)
    if before_id:
        q = q.where(Notification.id < before_id)
    rows = db.scalars(q).all()
    page = rows[:limit]
    unread = db.scalar(select(func.count()).select_from(Notification).where(
        Notification.user_id == user.id, Notification.read_at.is_(None)))
    return {"unread": unread, "next_before_id": page[-1].id if len(rows) > limit else None,
            "items": [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body,
                       "read": n.read_at is not None, "created_at": n.created_at} for n in page]}


@router.post("/notifications/{notification_id}/read")
def mark_read(notification_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    n = db.scalar(select(Notification).where(Notification.id == notification_id, Notification.user_id == user.id))
    if not n:
        raise HTTPException(404, "notification not found")
    if n.read_at is None:
        n.read_at = datetime.now(timezone.utc)
        db.commit()
    return {"id": n.id, "read": True}


@router.get("/audit-logs")
def my_audit_logs(limit: int = Query(20, ge=1, le=100), before_id: int | None = None,
                  db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = select(AuditLog).where(AuditLog.user_id == user.id).order_by(AuditLog.id.desc()).limit(limit + 1)
    if before_id:
        q = q.where(AuditLog.id < before_id)
    rows = db.scalars(q).all()
    page = rows[:limit]
    return {"next_before_id": page[-1].id if len(rows) > limit else None,
            "items": [{"id": a.id, "action": a.action, "actor": a.actor, "entity": a.entity, "entity_id": a.entity_id, "meta": a.meta, "created_at": a.created_at} for a in page]}