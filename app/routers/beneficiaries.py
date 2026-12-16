from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import Beneficiary, SplitRule, User
from ..notify import audit

router = APIRouter(prefix="/beneficiaries", tags=["beneficiaries"])


class BeneficiaryIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    bank_code: str = Field(pattern=r"^\d{3,6}$")
    account_number: str = Field(pattern=r"^\d{10}$")


class BeneficiaryUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=120)


class BeneficiaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    bank_code: str
    account_masked: str  # never echo full account numbers back


def to_out(b: Beneficiary) -> BeneficiaryOut:
    return BeneficiaryOut(id=b.id, name=b.name, bank_code=b.bank_code,
                          account_masked="******" + b.account_number[-4:])


def get_owned(db: Session, user: User, beneficiary_id: int) -> Beneficiary:
    row = db.scalar(select(Beneficiary).where(Beneficiary.id == beneficiary_id, Beneficiary.user_id == user.id))
    if not row:
        raise HTTPException(404, "beneficiary not found")
    return row


@router.post("", status_code=201, response_model=BeneficiaryOut)
def create(body: BeneficiaryIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    exists = db.scalar(select(Beneficiary).where(
        Beneficiary.user_id == user.id, Beneficiary.bank_code == body.bank_code,
        Beneficiary.account_number == body.account_number))
    if exists:
        raise HTTPException(409, "beneficiary already exists")
    row = Beneficiary(user_id=user.id, **body.model_dump())
    db.add(row)
    db.flush()
    audit(db, user.id, "beneficiary.create", "beneficiary", row.id)
    db.commit()
    return to_out(row)


@router.get("", response_model=list[BeneficiaryOut])
def list_all(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.scalars(select(Beneficiary).where(Beneficiary.user_id == user.id).order_by(Beneficiary.id)).all()
    return [to_out(r) for r in rows]


@router.get("/{beneficiary_id}", response_model=BeneficiaryOut)
def read(beneficiary_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return to_out(get_owned(db, user, beneficiary_id))


@router.patch("/{beneficiary_id}", response_model=BeneficiaryOut)
def update(beneficiary_id: int, body: BeneficiaryUpdate, db: Session = Depends(get_db),
           user: User = Depends(get_current_user)):
    row = get_owned(db, user, beneficiary_id)
    row.name = body.name  # bank details are immutable: delete and recreate instead
    db.commit()
    return to_out(row)


@router.delete("/{beneficiary_id}", status_code=204)
def delete(beneficiary_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    row = get_owned(db, user, beneficiary_id)
    in_use = db.scalar(select(SplitRule.id).where(SplitRule.beneficiary_id == row.id).limit(1))
    if in_use:
        raise HTTPException(409, "beneficiary is used by a split rule")
    db.delete(row)
    audit(db, user.id, "beneficiary.delete", "beneficiary", row.id)
    db.commit()