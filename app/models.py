from datetime import datetime
from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from .db import Base

def now_col():
    return mapped_column(DateTime(timezone=True), server_default=func.now())

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    kyc_status: Mapped[str] = mapped_column(String(20), default="unverified")
    kyc_tier: Mapped[int] = mapped_column(default=0)
    paystack_customer_code: Mapped[str | None] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = now_col()

class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # never store the raw token
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class Account(Base):
    __tablename__ = "accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)  # NULL = system account
    kind: Mapped[str] = mapped_column(String(20))  # collection, savings, in_flight, external_income, external_payout
    name: Mapped[str] = mapped_column(String(100))
    balance_kobo: Mapped[int] = mapped_column(BigInteger, default=0)
    __table_args__ = (
        CheckConstraint(
            "kind NOT IN ('collection','savings','in_flight') OR balance_kobo >= 0",
            name="ck_balance_non_negative",
        ),  # the database itself refuses an overdrawn user account
    )

class LedgerTransaction(Base):
    __tablename__ = "ledger_transactions"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(30))
    reference: Mapped[str] = mapped_column(String(100), unique=True)  # makes every posting idempotent
    meta: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = now_col()

class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("ledger_transactions.id"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id"), index=True)
    amount_kobo: Mapped[int] = mapped_column(BigInteger)  # signed: + credit, - debit
    created_at: Mapped[datetime] = now_col()

class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(20))
    event_id: Mapped[str] = mapped_column(String(100))
    type: Mapped[str] = mapped_column(String(50))
    raw: Mapped[dict] = mapped_column(JSONB)
    received_at: Mapped[datetime] = now_col()
    __table_args__ = (UniqueConstraint("provider", "event_id"),)

class PayIn(Base):
    __tablename__ = "pay_ins"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    provider_ref: Mapped[str] = mapped_column(String(100), unique=True)
    amount_kobo: Mapped[int] = mapped_column(BigInteger)
    fee_kobo: Mapped[int] = mapped_column(BigInteger, default=0)
    received_at: Mapped[datetime] = now_col()