"""Accounts, revocable sessions, explicit snapshot ownership and atomic usage."""

from alembic import op
from sqlalchemy import text

revision = "0002_saas_foundation"
down_revision = "0001_analysis_runs"
branch_labels = None
depends_on = None

STATEMENTS = (
    "CREATE TABLE users (\n    id VARCHAR(36) PRIMARY KEY,\n    handle_normalized VARCHAR(32) NOT NULL UNIQUE,\n    password_hash VARCHAR(512) NOT NULL,\n    status VARCHAR(16) NOT NULL CHECK (status IN ('active','disabled')),\n    plan_code VARCHAR(16) NOT NULL CHECK (plan_code IN ('free','pro','team')),\n    created_at TIMESTAMP NOT NULL\n)",
    "CREATE TABLE auth_sessions (\n    token_hash VARCHAR(64) PRIMARY KEY,\n    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,\n    csrf_hash VARCHAR(64) NOT NULL,\n    created_at TIMESTAMP NOT NULL,\n    last_seen_at TIMESTAMP NOT NULL,\n    expires_at TIMESTAMP NOT NULL\n)",
    "CREATE INDEX ix_auth_sessions_user ON auth_sessions(user_id)",
    "ALTER TABLE analysis_runs ADD COLUMN user_id VARCHAR(36) REFERENCES users(id) ON DELETE RESTRICT",
    "ALTER TABLE analysis_runs ADD COLUMN deleted_at TIMESTAMP",
    "CREATE INDEX ix_analysis_runs_user_date ON analysis_runs(user_id, analyzed_at)",
    "CREATE TABLE usage_operations (\n    id VARCHAR(36) PRIMARY KEY,\n    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE RESTRICT,\n    analysis_id VARCHAR(36) REFERENCES analysis_runs(id) ON DELETE SET NULL,\n    parent_id VARCHAR(36) REFERENCES usage_operations(id) ON DELETE SET NULL,\n    kind VARCHAR(32) NOT NULL,\n    idempotency_key_hash VARCHAR(64) NOT NULL,\n    state VARCHAR(24) NOT NULL CHECK (state IN\n       ('reserved','running','completed','failed','cancelled','interrupted','outcome_unknown')),\n    policy_version VARCHAR(32) NOT NULL,\n    work_receipt TEXT, \n\n    reserved_units BIGINT NOT NULL CHECK (reserved_units >= 0),\n    completed_units BIGINT NOT NULL DEFAULT 0 CHECK (completed_units >= 0),\n    attempted_provider VARCHAR(32),\n    actual_provider VARCHAR(32),\n    model VARCHAR(200),\n    input_tokens BIGINT CHECK (input_tokens >= 0),\n    output_tokens BIGINT CHECK (output_tokens >= 0),\n    fallback_used BOOLEAN,\n    error_category VARCHAR(48),\n    created_at TIMESTAMP NOT NULL,\n    started_at TIMESTAMP,\n    finished_at TIMESTAMP,\n    duration_ms BIGINT CHECK (duration_ms >= 0),\n    UNIQUE(user_id, kind, idempotency_key_hash)\n)",
    "CREATE INDEX ix_usage_user_time ON usage_operations(user_id, created_at)",
    "CREATE INDEX ix_usage_analysis ON usage_operations(analysis_id)",
    "CREATE TABLE quota_counters (\n    scope_key VARCHAR(100) NOT NULL,\n    metric VARCHAR(48) NOT NULL,\n    period_start TIMESTAMP NOT NULL,\n    period_end TIMESTAMP NOT NULL,\n    consumed BIGINT NOT NULL DEFAULT 0 CHECK (consumed >= 0),\n    reserved BIGINT NOT NULL DEFAULT 0 CHECK (reserved >= 0),\n    PRIMARY KEY(scope_key, metric, period_start)\n)",
)


def upgrade():
    for statement in STATEMENTS:
        op.execute(text(statement))


def downgrade():
    raise RuntimeError(
        "SaaS downgrade would destroy account/usage data; restore a verified backup instead."
    )
