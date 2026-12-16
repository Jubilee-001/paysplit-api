from datetime import datetime
from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, Index, text,  func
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
    split_run_id: Mapped[int | None] = mapped_column(ForeignKey("split_runs.id"), index=True)
    received_at: Mapped[datetime] = now_col()

class Beneficiary(Base):
    __tablename__ = "beneficiaries"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    bank_code: Mapped[str] = mapped_column(String(10))
    account_number: Mapped[str] = mapped_column(String(10))
    paystack_recipient_code: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = now_col()
    __table_args__ = (UniqueConstraint("user_id", "bank_code", "account_number"),)


class SplitRule(Base):
    __tablename__ = "split_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    label: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(10))            # fixed | percent
    value: Mapped[int] = mapped_column(BigInteger)            # kobo, or basis points
    priority: Mapped[int] = mapped_column(default=100)
    beneficiary_id: Mapped[int | None] = mapped_column(ForeignKey("beneficiaries.id"))
    savings_account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (
        CheckConstraint("kind IN ('fixed','percent')", name="ck_rule_kind"),
        CheckConstraint("value > 0", name="ck_rule_value_positive"),
        CheckConstraint(
            "(beneficiary_id IS NOT NULL)::int + (savings_account_id IS NOT NULL)::int = 1",
            name="ck_rule_one_destination",
        ),
    )


class SplitRun(Base):
    __tablename__ = "split_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    cycle_key: Mapped[str] = mapped_column(String(40))        # e.g. "2026-12" or "payin:<ref>"
    trigger: Mapped[str] = mapped_column(String(20))          # payin | schedule | manual
    income_kobo: Mapped[int] = mapped_column(BigInteger)
    unallocated_kobo: Mapped[int] = mapped_column(BigInteger, default=0)
    status: Mapped[str] = mapped_column(String(20), default="processing")
    created_at: Mapped[datetime] = now_col()
    __table_args__ = (UniqueConstraint("user_id", "cycle_key"),)  # a cycle can never run twice


class Payout(Base):
    __tablename__ = "payouts"
    id: Mapped[int] = mapped_column(primary_key=True)
    split_run_id: Mapped[int] = mapped_column(ForeignKey("split_runs.id"), index=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey("split_rules.id"))
    amount_kobo: Mapped[int] = mapped_column(BigInteger)
    reference: Mapped[str] = mapped_column(String(100), unique=True)  # also the Paystack transfer reference
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|success|failed|reversed|skipped
    provider_transfer_code: Mapped[str | None] = mapped_column(String(64))
    failure_reason: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = now_col()


class KycVerification(Base):
    __tablename__ = "kyc_verifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    id_type: Mapped[str] = mapped_column(String(12))              # nin | bvn | liveness
    id_last4: Mapped[str | None] = mapped_column(String(4))
    id_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12))               # verified | failed
    tier_granted: Mapped[int] = mapped_column(default=0)
    reason: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = now_col()
    __table_args__ = (
        Index("uq_kyc_verified_id_hash", "id_hash", unique=True,
              postgresql_where=text("status = 'verified' AND id_hash IS NOT NULL")),
    )


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(140))
    body: Mapped[str] = mapped_column(String(1000))
    email: Mapped[bool] = mapped_column(Boolean, default=True)
    emailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    email_error: Mapped[str | None] = mapped_column(String(255))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = now_col()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)  # who the event is about
    actor: Mapped[str] = mapped_column(String(20), default="user")                  # user | system | provider
    action: Mapped[str] = mapped_column(String(60), index=True)
    entity: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(60))
    meta: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = now_col()