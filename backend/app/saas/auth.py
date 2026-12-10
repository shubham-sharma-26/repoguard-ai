"""Argon2 passwords and revocable, hashed opaque sessions. No external identity calls."""

import hashlib
import ipaddress
import re
import secrets
import threading
import time
import uuid
from collections import deque
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError

from app import database
from app.saas.models import AuthSession, User

HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
HASH_SLOTS = threading.BoundedSemaphore(2)
CLOUD_HASH_SLOTS = threading.BoundedSemaphore(1)


def hash_slots():
    from app.core.config import get_settings
    from app.saas.context import runtime

    cfg = runtime.get() or get_settings()
    return CLOUD_HASH_SLOTS if cfg.deployment_profile == "render_free" else HASH_SLOTS


def now():
    return datetime.now(UTC).replace(tzinfo=None)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


@contextmanager
def transaction():
    from app.saas.context import runtime

    cfg = runtime.get()
    if cfg and cfg.deployment_profile == "render_free":
        from app.cloud import require_lease

        require_lease()
    with database.SessionLocal.begin() as session:
        if database.engine.dialect.name == "sqlite":
            session.connection().exec_driver_sql("BEGIN IMMEDIATE")
        yield session


class RateLimiter:
    def __init__(self):
        self.lock = threading.Lock()
        self.buckets = {}

    def check(self, key, limit):
        tick = time.monotonic()
        with self.lock:
            expired = [k for k, v in self.buckets.items() if not v or v[-1] < tick - 60]
            for k in expired:
                del self.buckets[k]
            if key not in self.buckets and len(self.buckets) >= 5000:
                raise HTTPException(
                    429, "Request capacity reached; try later.", headers={"Retry-After": "60"}
                )
            queue = self.buckets.setdefault(key, deque())
            while queue and queue[0] <= tick - 60:
                queue.popleft()
            if len(queue) >= limit:
                raise HTTPException(
                    429, "Too many requests; try later.", headers={"Retry-After": "60"}
                )
            queue.append(tick)


limiter = RateLimiter()


@lru_cache(maxsize=1)
def dummy_hash():
    return HASHER.hash(secrets.token_urlsafe(32))


def hash_password(password):
    slots = hash_slots()
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Authentication is busy; try again.", headers={"Retry-After": "2"})
    try:
        return HASHER.hash(password)
    finally:
        slots.release()


def verify_password(encoded, password):
    slots = hash_slots()
    if not slots.acquire(blocking=False):
        raise HTTPException(429, "Authentication is busy; try again.", headers={"Retry-After": "2"})
    try:
        try:
            return HASHER.verify(encoded, password)
        except (VerificationError, InvalidHashError):
            return False
    finally:
        slots.release()


def public_user(user):
    return {
        "id": user.id,
        "handle": user.handle_normalized,
        "plan": user.plan_code,
        "email": user.email_normalized,
        "email_verified": user.email_verified_at is not None,
    }


def cookie_names(cfg):
    prefix = "__Host-" if cfg.session_secure else "dev-"
    return prefix + "repoguard_session", prefix + "repoguard_csrf"


def validate_config(cfg):
    origin = urlsplit(cfg.app_origin)
    if (
        origin.username
        or origin.password
        or origin.path not in {"", "/"}
        or origin.query
        or origin.fragment
        or not origin.hostname
    ):
        raise RuntimeError("APP_ORIGIN must be a single trusted origin.")
    if cfg.app_environment == "production" and cfg.deployment_mode != "saas":
        raise RuntimeError("Production requires SaaS authentication.")
    if cfg.lifecycle_email_adapter == "test" and cfg.app_environment != "testing":
        raise RuntimeError("The controlled email adapter is restricted to testing.")
    from app.saas.email_delivery import validate_delivery_config

    validate_delivery_config(cfg)
    if cfg.app_environment == "production":
        if cfg.offline_demo_enabled:
            raise RuntimeError("Production offline demo is not approved.")
        if cfg.allowed_origins != [cfg.app_origin.rstrip("/")]:
            raise RuntimeError("Production CORS must match the application origin exactly.")
        if cfg.lifecycle_email_adapter not in {"smtp", "brevo"}:
            raise RuntimeError("Production requires configured real email delivery.")
    if cfg.deployment_profile == "render_free":
        from app.cloud import validate_cloud_config

        validate_cloud_config(cfg)
    if cfg.deployment_mode == "saas":
        if not cfg.database_url:
            raise RuntimeError("SaaS requires an explicit isolated database URL.")
        if not cfg.session_secure and (
            cfg.app_environment == "production"
            or origin.hostname not in {"localhost", "127.0.0.1", "::1"}
        ):
            raise RuntimeError("Insecure cookies are restricted to loopback development.")
        if cfg.session_secure and origin.scheme != "https":
            raise RuntimeError("Secure sessions require an HTTPS APP_ORIGIN.")
        if origin.scheme not in {"http", "https"}:
            raise RuntimeError("Invalid application origin.")
        from sqlalchemy.engine import make_url

        url = make_url(cfg.database_url)
        if url.get_backend_name() == "sqlite":
            if not url.database or url.database == ":memory:":
                raise RuntimeError("SaaS requires a persistent isolated database.")
            candidate = Path(url.database).resolve()
            backend = Path(__file__).resolve().parents[2]
            if candidate in {backend / "repoguard.db", backend.parent / "repoguard.db"}:
                raise RuntimeError("Original local databases cannot be used for SaaS.")


def check_local_store():
    from sqlalchemy import inspect

    if inspect(database.engine).has_table("users"):
        with database.engine.connect() as c:
            if c.execute(text("SELECT 1 FROM users LIMIT 1")).first():
                raise RuntimeError("An account database cannot be served in anonymous local mode.")


def check_schema():
    with database.engine.connect() as connection:
        try:
            version = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar_one()
        except Exception:
            raise RuntimeError("SaaS database migration is required.") from None
        if version != "0003_account_lifecycle":
            raise RuntimeError("SaaS database migration is required.")
        # Verify the migration marker does not hide an absent ownership boundary.
        connection.execute(text("SELECT user_id, deleted_at FROM analysis_runs WHERE 1=0"))
        connection.execute(
            text(
                "SELECT email_normalized, email_verified_at, credential_version, deletion_requested_at FROM users WHERE 1=0"
            )
        )
        connection.execute(text("SELECT email_at_issue FROM account_action_tokens WHERE 1=0"))
        for table in (
            "users",
            "auth_sessions",
            "usage_operations",
            "quota_counters",
            "account_action_tokens",
        ):
            connection.execute(text(f"SELECT * FROM {table} WHERE 1=0"))


def local_peer(request):
    host = request.client.host if request.client else ""
    if host == "testclient":  # Starlette's non-network test transport.
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


def require_origin(request, cfg):
    if request.headers.get("origin") != cfg.app_origin.rstrip("/") or request.headers.get(
        "sec-fetch-site"
    ) in {"cross-site", "same-site"}:
        raise HTTPException(403, "Request origin is not allowed.")


def register(handle, password, *, return_created=False, cfg=None, email=None):
    encoded = hash_password(password)  # Same expensive work for existing handles.
    ident = str(uuid.uuid4())
    try:
        with transaction() as session:
            if cfg and cfg.deployment_profile == "render_free":
                from sqlalchemy import func

                session.execute(text("SELECT pg_advisory_xact_lock(7141102)"))
                if session.scalar(select(func.count()).select_from(User)) >= 10:
                    return None
            session.add(
                User(
                    id=ident,
                    handle_normalized=handle.lower(),
                    password_hash=encoded,
                    status="active",
                    plan_code="free",
                    created_at=now(),
                    email_normalized=email if cfg and cfg.deployment_profile == "render_free" else None,
                    credential_version=0,
                )
            )
    except IntegrityError:
        ident = None  # Same response; never disclose whether a handle already exists.
    if return_created:
        return ident  # Internal only; never serialized by the registration endpoint.
    return {
        "message": "If the handle was available, your account was created. Continue to sign in."
    }


def login(handle, password, request, response, cfg):
    with database.SessionLocal() as session:
        user = session.scalar(select(User).where(User.handle_normalized == handle.lower()))
        encoded = user.password_hash if user else dummy_hash()
        valid = verify_password(encoded, password)
        if not valid or user is None or user.status != "active":
            raise HTTPException(401, "Invalid handle or password.")
        result = public_user(user)
        version = user.credential_version
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    session_cookie, csrf_cookie = cookie_names(cfg)
    old = request.cookies.get(session_cookie)
    rehashed = hash_password(password) if HASHER.check_needs_rehash(encoded) else None
    with transaction() as session:
        # Recheck enabled state in the session-creation transaction.
        current = session.scalar(select(User).where(User.id == result["id"]).with_for_update())
        if (
            current is None
            or current.status != "active"
            or current.password_hash != encoded
            or current.credential_version != version
        ):
            raise HTTPException(401, "Invalid handle or password.")
        if rehashed:
            current.password_hash = rehashed
        result = public_user(current)
        if old:
            session.execute(delete(AuthSession).where(AuthSession.token_hash == digest(old)))
        existing = list(
            session.scalars(
                select(AuthSession)
                .where(AuthSession.user_id == result["id"])
                .order_by(AuthSession.created_at.desc())
            )
        )
        for previous in existing[4:]:
            session.delete(previous)
        tick = now()
        session.add(
            AuthSession(
                token_hash=digest(token),
                user_id=result["id"],
                csrf_hash=digest(csrf),
                created_at=tick,
                last_seen_at=tick,
                expires_at=tick + timedelta(seconds=cfg.session_absolute_seconds),
            )
        )
    response.set_cookie(
        session_cookie,
        token,
        max_age=cfg.session_absolute_seconds,
        httponly=True,
        secure=cfg.session_secure,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        csrf_cookie,
        csrf,
        max_age=cfg.session_absolute_seconds,
        httponly=False,
        secure=cfg.session_secure,
        samesite="lax",
        path="/",
    )
    return result


def authenticate(request, cfg):
    cookie, _ = cookie_names(cfg)
    token = request.cookies.get(cookie, "")
    if not 32 <= len(token) <= 128:
        raise HTTPException(401, "Sign in to continue.")
    result = None
    with transaction() as session:
        record = session.get(AuthSession, digest(token))
        tick = now()
        if record is not None:
            user = session.get(User, record.user_id)
            if user is None or user.status != "active":
                session.execute(delete(AuthSession).where(AuthSession.user_id == record.user_id))
            elif (
                record.expires_at <= tick
                or record.last_seen_at + timedelta(seconds=cfg.session_idle_seconds) <= tick
            ):
                session.delete(record)
            else:
                if request.method not in {"GET", "HEAD", "OPTIONS"}:
                    require_origin(request, cfg)
                    csrf = request.headers.get("x-csrf-token", "")
                    if not 32 <= len(csrf) <= 128 or not secrets.compare_digest(
                        digest(csrf), record.csrf_hash
                    ):
                        raise HTTPException(403, "Security check failed. Refresh and try again.")
                if (tick - record.last_seen_at).total_seconds() >= 30:
                    record.last_seen_at = tick
                result = public_user(user)
    # Commit expiry/revocation before returning the generic failure.
    if result is None:
        raise HTTPException(401, "Your session expired. Sign in again.")
    return result


def logout(request, response, cfg):
    session_cookie, csrf_cookie = cookie_names(cfg)
    with transaction() as session:
        session.execute(
            delete(AuthSession).where(
                AuthSession.token_hash == digest(request.cookies.get(session_cookie, ""))
            )
        )
    for name in (session_cookie, csrf_cookie):
        response.delete_cookie(
            name,
            path="/",
            secure=cfg.session_secure,
            httponly=name == session_cookie,
            samesite="lax",
        )
    return {"message": "Signed out."}


def validate_handle(value):
    if not re.fullmatch(r"[a-zA-Z0-9_]{3,32}", value):
        raise ValueError("Use 3?32 letters, numbers or underscores.")
    return value.lower()
