"""Hashed single-use account actions and resumable account deletion. Isolated targets only."""

from alembic import op
from sqlalchemy import inspect, text

revision = "0003_account_lifecycle"
down_revision = "0002_saas_foundation"
branch_labels = None
depends_on = None

# Frozen SQLite replacement: self-FK points to the replacement itself, so dropping
# the old table cannot SET NULL the copied parent links. Foreign keys stay enabled.
SQLITE_USAGE = """CREATE TABLE _saas_usage_v3 (
 id VARCHAR(36) PRIMARY KEY,
 user_id VARCHAR(36) REFERENCES users(id) ON DELETE SET NULL,
 analysis_id VARCHAR(36) REFERENCES analysis_runs(id) ON DELETE SET NULL,
 parent_id VARCHAR(36) REFERENCES _saas_usage_v3(id) ON DELETE SET NULL,
 kind VARCHAR(32) NOT NULL, idempotency_key_hash VARCHAR(64) NOT NULL,
 state VARCHAR(24) NOT NULL CHECK (state IN ('reserved','running','completed','failed','cancelled','interrupted','outcome_unknown')),
 policy_version VARCHAR(32) NOT NULL, work_receipt TEXT,
 reserved_units BIGINT NOT NULL CHECK (reserved_units >= 0),
 completed_units BIGINT NOT NULL DEFAULT 0 CHECK (completed_units >= 0),
 attempted_provider VARCHAR(32), actual_provider VARCHAR(32), model VARCHAR(200),
 input_tokens BIGINT CHECK (input_tokens >= 0), output_tokens BIGINT CHECK (output_tokens >= 0),
 fallback_used BOOLEAN, error_category VARCHAR(48), created_at TIMESTAMP NOT NULL,
 started_at TIMESTAMP, finished_at TIMESTAMP, duration_ms BIGINT CHECK (duration_ms >= 0),
 UNIQUE(user_id,kind,idempotency_key_hash))"""


def upgrade():
    connection = op.get_bind()
    for statement in (
        "ALTER TABLE users ADD COLUMN email_normalized VARCHAR(254)",
        "CREATE UNIQUE INDEX ix_users_email_normalized ON users(email_normalized)",
        "ALTER TABLE users ADD COLUMN email_verified_at TIMESTAMP",
        "ALTER TABLE users ADD COLUMN credential_version BIGINT NOT NULL DEFAULT 0 CHECK (credential_version >= 0)",
        "ALTER TABLE users ADD COLUMN deletion_requested_at TIMESTAMP",
        """CREATE TABLE account_action_tokens (
          token_hash VARCHAR(64) PRIMARY KEY,
          user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          purpose VARCHAR(24) NOT NULL CHECK (purpose IN ('verify_email','reset_password')),
          email_at_issue VARCHAR(254),
          credential_version BIGINT NOT NULL CHECK (credential_version >= 0),
          created_at TIMESTAMP NOT NULL, expires_at TIMESTAMP NOT NULL,
          UNIQUE(user_id,purpose))""",
        "CREATE INDEX ix_account_action_expiry ON account_action_tokens(expires_at)",
    ):
        op.execute(text(statement))
    if connection.dialect.name == "sqlite":
        op.execute(text(SQLITE_USAGE))
        op.execute(text("INSERT INTO _saas_usage_v3 SELECT * FROM usage_operations"))
        op.execute(text("DROP TABLE usage_operations"))
        op.execute(text("ALTER TABLE _saas_usage_v3 RENAME TO usage_operations"))
        op.execute(text("CREATE INDEX ix_usage_user_time ON usage_operations(user_id,created_at)"))
        op.execute(text("CREATE INDEX ix_usage_analysis ON usage_operations(analysis_id)"))
        if connection.exec_driver_sql("PRAGMA foreign_key_check").first():
            raise RuntimeError("Lifecycle migration foreign-key validation failed.")
    else:
        for foreign_key in inspect(connection).get_foreign_keys("usage_operations"):
            if foreign_key["constrained_columns"] == ["user_id"]:
                op.drop_constraint(foreign_key["name"], "usage_operations", type_="foreignkey")
        from sqlalchemy import String

        op.alter_column("usage_operations", "user_id", existing_type=String(36), nullable=True)
        op.create_foreign_key(
            "fk_usage_user_nullable",
            "usage_operations",
            "users",
            ["user_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade():
    raise RuntimeError(
        "Lifecycle downgrade destroys account state; restore a reviewed isolated backup."
    )
