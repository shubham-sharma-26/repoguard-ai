-- REVIEW ONLY: not an Alembic revision; do not execute before approval.
-- All new tables and ownership changes are proposed, not applied.
CREATE TABLE users (
    id VARCHAR(36) PRIMARY KEY,
    handle_normalized VARCHAR(32) NOT NULL UNIQUE,
    password_hash VARCHAR(512) NOT NULL,
    status VARCHAR(16) NOT NULL CHECK (status IN ('active','disabled')),
    plan_code VARCHAR(16) NOT NULL CHECK (plan_code IN ('free','pro','team')),
    created_at TIMESTAMP NOT NULL
);
CREATE TABLE auth_sessions (
    token_hash VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_hash VARCHAR(64) NOT NULL,
    created_at TIMESTAMP NOT NULL,
    last_seen_at TIMESTAMP NOT NULL,
    expires_at TIMESTAMP NOT NULL
);
CREATE INDEX ix_auth_sessions_user ON auth_sessions(user_id);
-- NULL remains the explicit legacy/unclaimed scope. API creation always sets user_id.
ALTER TABLE analysis_runs ADD COLUMN user_id VARCHAR(36) REFERENCES users(id) ON DELETE RESTRICT;
ALTER TABLE analysis_runs ADD COLUMN deleted_at TIMESTAMP;
CREATE INDEX ix_analysis_runs_user_date ON analysis_runs(user_id, analyzed_at);
CREATE TABLE usage_operations (
    id VARCHAR(36) PRIMARY KEY,
    user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    analysis_id VARCHAR(36) REFERENCES analysis_runs(id) ON DELETE SET NULL,
    parent_id VARCHAR(36) REFERENCES usage_operations(id) ON DELETE SET NULL,
    kind VARCHAR(32) NOT NULL,
    idempotency_key_hash VARCHAR(64) NOT NULL,
    state VARCHAR(24) NOT NULL CHECK (state IN
       ('reserved','running','completed','failed','cancelled','interrupted','outcome_unknown')),
    policy_version VARCHAR(32) NOT NULL,
    work_receipt TEXT, -- optional allowlisted batch/cache identifiers only; max four chunks, no source

    reserved_units BIGINT NOT NULL CHECK (reserved_units >= 0),
    completed_units BIGINT NOT NULL DEFAULT 0 CHECK (completed_units >= 0),
    attempted_provider VARCHAR(32),
    actual_provider VARCHAR(32),
    model VARCHAR(200),
    input_tokens BIGINT CHECK (input_tokens >= 0),
    output_tokens BIGINT CHECK (output_tokens >= 0),
    fallback_used BOOLEAN,
    error_category VARCHAR(48),
    created_at TIMESTAMP NOT NULL,
    started_at TIMESTAMP,
    finished_at TIMESTAMP,
    duration_ms BIGINT CHECK (duration_ms >= 0),
    UNIQUE(user_id, kind, idempotency_key_hash)
);
CREATE INDEX ix_usage_user_time ON usage_operations(user_id, created_at);
CREATE INDEX ix_usage_analysis ON usage_operations(analysis_id);
CREATE TABLE quota_counters (
    scope_key VARCHAR(100) NOT NULL,
    metric VARCHAR(48) NOT NULL,
    period_start TIMESTAMP NOT NULL,
    period_end TIMESTAMP NOT NULL,
    consumed BIGINT NOT NULL DEFAULT 0 CHECK (consumed >= 0),
    reserved BIGINT NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    PRIMARY KEY(scope_key, metric, period_start)
);
-- Quotas use conditional UPDATE + rowcount in the operation's admission transaction.
-- No prompts, source text, passwords or raw session/idempotency tokens in usage tables.
-- No automatic legacy ownership assignment. No external identity table until OAuth approved.
-- SQLite requires PRAGMA foreign_keys=ON for every connection, including migration tests.
