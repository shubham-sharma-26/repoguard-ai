"""Restricted Render Free profile. No credentials or provider diagnostics are logged."""

import os
import threading
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url


def validate_cloud_config(cfg):
    if cfg.app_environment != "production" or cfg.deployment_mode != "saas":
        raise RuntimeError("Render Free requires production SaaS mode.")
    if cfg.lifecycle_email_adapter != "brevo":
        raise RuntimeError("Render Free requires HTTPS Brevo delivery; SMTP is blocked.")
    if cfg.embedding_provider != "none" or cfg.rag_provider != "local" or cfg.external_ai_enabled:
        raise RuntimeError(
            "Render Free requires local lexical Q&A and disabled embeddings/external AI."
        )
    if cfg.openai_api_key or cfg.gemini_api_key:
        raise RuntimeError("Do not configure AI credentials in the zero-budget profile.")
    if not cfg.database_url:
        raise RuntimeError("Render Free requires a dedicated Neon PostgreSQL database.")
    url = make_url(cfg.database_url)
    if (
        url.drivername != "postgresql+psycopg"
        or not url.host
        or not url.host.endswith(".neon.tech")
        or "-pooler" in url.host
        or not url.username
        or not url.password
        or not url.database
        or url.query.get("sslmode") != "verify-full"
        or set(url.query) - {"sslmode", "channel_binding"}
    ):
        raise RuntimeError("Use a direct Neon postgresql+psycopg URL with sslmode=verify-full.")
    if not cfg.frontend_dist_dir or not (Path(cfg.frontend_dist_dir) / "index.html").is_file():
        raise RuntimeError("Render Free requires the compiled frontend.")
    if not cfg.semantic_index_dir or not Path(cfg.semantic_index_dir).is_absolute():
        raise RuntimeError("Render Free requires an explicit ephemeral runtime directory.")
    if (
        not 1 <= cfg.max_files <= 150
        or not 1 <= cfg.max_file_bytes <= 64_000
        or not 1 <= cfg.max_total_bytes <= 1_000_000
        or cfg.max_archive_bytes > 4_000_000
        or cfg.analysis_deadline_seconds > 90
    ):
        raise RuntimeError("Render Free repository limits exceed the restricted beta budget.")
    from app.saas.lifecycle import normalize_email

    addresses = [value.strip() for value in cfg.beta_allowed_emails.split(",") if value.strip()]
    if len(addresses) > 10:
        raise RuntimeError("Restricted beta allows at most ten admission addresses.")
    try:
        for address in addresses:
            normalize_email(address)
    except ValueError:
        raise RuntimeError("Invalid beta admission configuration.") from None
    if cfg.beta_registration_enabled and not addresses:
        raise RuntimeError("Open beta registration requires an explicit admission list.")
    if cfg.plan_entitlements_file:
        raise RuntimeError("Render Free uses its built-in restricted quota policy.")


def port_from_environment():
    raw = os.environ.get("PORT", "10000")
    if not raw.isascii() or not raw.isdecimal() or not 1 <= int(raw) <= 65535:
        raise RuntimeError("PORT must be a valid TCP port.")
    return int(raw)


class CloudLease:
    """Direct PostgreSQL session lock prevents overlapping deployment recovery.

    Retained until all admitted native work has stopped. A failed connection check
    permanently closes admission in that process; do not transparently reconnect.
    """

    def __init__(self, engine, cfg):
        self._guard = threading.Lock()
        self._failed = False
        self._engine = engine
        self._references = 0
        self.connection = None
        try:
            self.acquire()
            if cfg.startup_migrations:
                self._migrate()
        except BaseException:
            self.close()
            raise

    def acquire(self):
        with self._guard:
            if self._failed:
                raise RuntimeError("Beta database lease is unavailable.")
            if self._references == 0:
                connection = self._engine.connect()
                try:
                    if not connection.execute(
                        text("SELECT pg_try_advisory_lock(7141101)")
                    ).scalar_one():
                        raise RuntimeError("Another beta instance is active.")
                    connection.commit()
                except BaseException:
                    connection.invalidate()
                    connection.close()
                    raise
                self.connection = connection
            self._references += 1

    def release(self):
        with self._guard:
            self._references -= 1
            if self._references == 0 and self.connection is not None:
                self.connection.invalidate()
                self.connection.close()
                self.connection = None

    def _migrate(self):
        from alembic import command
        from alembic.config import Config

        with self.connection.begin():
            tables = inspect(self.connection).get_table_names()
            version = (
                self.connection.execute(
                    text("SELECT version_num FROM alembic_version")
                ).scalar_one()
                if "alembic_version" in tables
                else None
            )
            if version not in {
                None,
                "0001_analysis_runs",
                "0002_saas_foundation",
                "0003_account_lifecycle",
            }:
                raise RuntimeError(
                    "Unsupported database revision; no automatic migration attempted."
                )
            if version is None and tables:
                raise RuntimeError("Refusing to initialize a nonempty unversioned database.")
            config = Config()
            config.set_main_option(
                "script_location", str(Path(__file__).resolve().parents[1] / "migrations")
            )
            config.attributes["connection"] = self.connection
            command.upgrade(config, "0003_account_lifecycle")

    def check(self):
        with self._guard:
            if self._failed or self.connection is None:
                raise RuntimeError("Beta database lease is unavailable.")
            try:
                self.connection.execute(text("SELECT 1")).scalar_one()
                self.connection.commit()
            except Exception:
                self._failed = True
                raise RuntimeError("Beta database lease is unavailable.") from None

    def close(self):
        # SQLAlchemy normally returns sessions to a pool. Invalidate instead so the
        # server session and its advisory lock cannot survive this process lease.
        self._failed = True
        if self.connection is not None:
            self.connection.invalidate()
            self.connection.close()
            self.connection = None


def require_lease():
    from app import main

    lease = getattr(main.app.state, "cloud_lease", None)
    if lease is None:
        raise RuntimeError("Beta database lease is unavailable.")
    lease.check()
