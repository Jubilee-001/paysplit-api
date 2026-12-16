from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Account, Beneficiary, SplitRule, User
from ..notify import audit

router = APIRouter(prefix="/rules", tags=["split rules"])
BPS = 10_000


class RuleIn(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    kind: Literal["fixed", "percent"]
    value: int = Field(gt=0, description="kobo for fixed, basis points for percent (1000 = 10%)")
    priority: int = Field(default=100, ge=1, le=10_000)
    beneficiary_id: int | None = None
    savings_account_id: int | None = None

    @model_validator(mode="after")
    def check(self):
        if (self.beneficiary_id is None) == (self.savings_account_id is None):
            raise ValueError("provide exactly one of beneficiary_id or savings_account_id")
        if self.kind == "percent" and self.value > BPS:
            raise ValueError("percent value cannot exceed 10000 basis points")
        return self


class RuleUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=120)
    value: int | None = Field(default=None, gt=0)
    priority: int | None = Field(default=None, ge=1, le=10_000)
    active: bool | None = None


class RuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str
    kind: str
    value: int
    priority: int
    beneficiary_id: int | None
    savings_account_id: int | None
    active: bool


def get_owned(db: Session, user: User, rule_id: int) -> SplitRule:
    row = db.scalar(select(SplitRule).where(SplitRule.id == rule_id, SplitRule.user_id == user.id))
    if not row:
        raise HTTPException(404, "rule not found")
    return row


def percent_total(db: Session, user_id: int, exclude_id: int | None = None) -> int:
    q = select(func.coalesce(func.sum(SplitRule.value), 0)).where(
        SplitRule.user_id == user_id, SplitRule.kind == "percent", SplitRule.active.is_(True))
    if exclude_id:
        q = q.where(SplitRule.id != exclude_id)
    return db.scalar(q)


@router.post("", status_code=201, response_model=RuleOut)
def create(body: RuleIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if body.beneficiary_id and not db.scalar(
            select(Beneficiary.id).where(Beneficiary.id == body.beneficiary_id, Beneficiary.user_id == user.id)):
        raise HTTPException(404, "beneficiary not found")
    if body.savings_account_id and not db.scalar(
            select(Account.id).where(Account.id == body.savings_account_id, Account.user_id == user.id,
                                     Account.kind == "savings")):
        raise HTTPException(404, "savings wallet not found")
    if body.kind == "percent" and percent_total(db, user.id) + body.value > BPS:
        raise HTTPException(422, "active percentage rules would exceed 100%")
    row = SplitRule(user_id=user.id, **body.model_dump())
    db.add(row)
    db.flush()
    audit(db, user.id, "rule.create", "split_rule", row.id, {"kind": row.kind, "value": row.value})
    db.commit()
    return row


@router.get("", response_model=list[RuleOut])
def list_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.scalars(select(SplitRule).where(SplitRule.user_id == user.id)
                      .order_by(SplitRule.priority, SplitRule.id)).all()


@router.get("/{rule_id}", response_model=RuleOut)
def read(rule_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return get_owned(db, user, rule_id)


@router.patch("/{rule_id}", response_model=RuleOut)
def update(rule_id: int, body: RuleUpdate, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = get_owned(db, user, rule_id)
    changes = body.model_dump(exclude_unset=True)
    new_value = changes.get("value", row.value)
    new_active = changes.get("active", row.active)
    if row.kind == "percent":
        if new_value > BPS:
            raise HTTPException(422, "percent value cannot exceed 10000 basis points")
        if new_active and percent_total(db, user.id, exclude_id=row.id) + new_value > BPS:
            raise HTTPException(422, "active percentage rules would exceed 100%")
    for key, val in changes.items():
        setattr(row, key, val)
    audit(db, user.id, "rule.update", "split_rule", row.id, changes)
    db.commit()
    return row


@router.delete("/{rule_id}", status_code=204)
def delete(rule_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = get_owned(db, user, rule_id)
    row.active = False  # soft delete: past payouts still reference this rule
    audit(db, user.id, "rule.delete", "split_rule", row.id)
    db.commit()