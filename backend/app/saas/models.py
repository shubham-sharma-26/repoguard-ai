from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("status IN ('active','disabled')"),
        CheckConstraint("plan_code IN ('free','pro','team')"),
        CheckConstraint("credential_version >= 0"),
        Index("ix_users_email_normalized", "email_normalized", unique=True),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    handle_normalized: Mapped[str] = mapped_column(String(32), unique=True)
    password_hash: Mapped[str] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(16), default="active")
    plan_code: Mapped[str] = mapped_column(String(16), default="free")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    email_normalized: Mapped[str | None] = mapped_column(String(254))
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    credential_version: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    deletion_requested_at: Mapped[datetime | None] = mapped_column(DateTime)


class AccountActionToken(Base):
    __tablename__ = "account_action_tokens"
    __table_args__ = (
        UniqueConstraint("user_id", "purpose"),
        CheckConstraint("purpose IN ('verify_email','reset_password')"),
        Index("ix_account_action_expiry", "expires_at"),
    )
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(24))
    email_at_issue: Mapped[str | None] = mapped_column(String(254))
    credential_version: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (Index("ix_auth_sessions_user", "user_id"),)
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    csrf_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class UsageOperation(Base):
    __tablename__ = "usage_operations"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "idempotency_key_hash"),
        Index("ix_usage_user_time", "user_id", "created_at"),
        Index("ix_usage_analysis", "analysis_id"),
        CheckConstraint("reserved_units >= 0 AND completed_units >= 0"),
        CheckConstraint(
            "state IN ('reserved','running','completed','failed','cancelled','interrupted','outcome_unknown')"
        ),
        CheckConstraint("input_tokens IS NULL OR input_tokens >= 0"),
        CheckConstraint("output_tokens IS NULL OR output_tokens >= 0"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    analysis_id: Mapped[str | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="SET NULL")
    )
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("usage_operations.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(32))
    idempotency_key_hash: Mapped[str] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(24))
    policy_version: Mapped[str] = mapped_column(String(32))
    work_receipt: Mapped[str | None] = mapped_column(Text)
    reserved_units: Mapped[int] = mapped_column(BigInteger)
    completed_units: Mapped[int] = mapped_column(BigInteger, default=0)
    attempted_provider: Mapped[str | None] = mapped_column(String(32))
    actual_provider: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(200))
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    fallback_used: Mapped[bool | None] = mapped_column(Boolean)
    error_category: Mapped[str | None] = mapped_column(String(48))
    created_at: Mapped[datetime] = mapped_column(DateTime)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)


class QuotaCounter(Base):
    __tablename__ = "quota_counters"
    __table_args__ = (CheckConstraint("consumed >= 0 AND reserved >= 0"),)
    scope_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    metric: Mapped[str] = mapped_column(String(48), primary_key=True)
    period_start: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    period_end: Mapped[datetime] = mapped_column(DateTime)
    consumed: Mapped[int] = mapped_column(BigInteger, default=0)
    reserved: Mapped[int] = mapped_column(BigInteger, default=0)
