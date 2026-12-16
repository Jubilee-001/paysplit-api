from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Account, SplitRule, User
from ..notify import audit

router = APIRouter(prefix="/wallets", tags=["wallets"])


class WalletIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class WalletOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    kind: str
    name: str
    balance_kobo: int


def get_owned(db: Session, user: User, wallet_id: int) -> Account:
    row = db.scalar(select(Account).where(
        Account.id == wallet_id, Account.user_id == user.id, Account.kind.in_(["collection", "savings"])))
    if not row:
        raise HTTPException(404, "wallet not found")
    return row


@router.post("", status_code=201, response_model=WalletOut)
def create(body: WalletIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = Account(user_id=user.id, kind="savings", name=body.name)
    db.add(row)
    db.flush()
    audit(db, user.id, "wallet.create", "account", row.id)
    db.commit()
    return row


@router.get("", response_model=list[WalletOut])
def list_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.scalars(select(Account).where(
        Account.user_id == user.id, Account.kind.in_(["collection", "savings"])).order_by(Account.id)).all()


@router.get("/{wallet_id}", response_model=WalletOut)
def read(wallet_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return get_owned(db, user, wallet_id)


@router.patch("/{wallet_id}", response_model=WalletOut)
def rename(wallet_id: int, body: WalletIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = get_owned(db, user, wallet_id)
    if row.kind != "savings":
        raise HTTPException(400, "only savings wallets can be renamed")
    row.name = body.name
    db.commit()
    return row


@router.delete("/{wallet_id}", status_code=204)
def delete(wallet_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = get_owned(db, user, wallet_id)
    if row.kind != "savings":
        raise HTTPException(400, "the collection account cannot be deleted")
    if row.balance_kobo != 0:
        raise HTTPException(409, "wallet balance must be zero before deleting")  # money is never destroyed
    if db.scalar(select(SplitRule.id).where(SplitRule.savings_account_id == row.id).limit(1)):
        raise HTTPException(409, "wallet is used by a split rule")
    db.delete(row)
    audit(db, user.id, "wallet.delete", "account", row.id)
    db.commit()