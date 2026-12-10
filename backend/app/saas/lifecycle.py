"""Single-use email actions, credential rotation and durable owner-fenced deletion."""

import secrets
import threading
from datetime import timedelta
from urllib.parse import quote

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from app import database
from app.saas import auth, usage
from app.saas.email_delivery import LifecycleMessage
from app.saas.models import AccountActionToken, AuthSession, QuotaCounter, UsageOperation, User

GENERIC = {
    "message": "If this request can be processed, instructions will be sent to the registered address."
}
_cleanup_lock = threading.Lock()


def normalize_email(value):
    import re

    # Deliberate public-beta subset. No quoted local parts, comments, SMTPUTF8 or
    # provider-specific dot/plus rewriting. Account lookup is case-insensitive.
    value = value.strip().lower()
    if not 3 <= len(value) <= 254 or value.count("@") != 1:
        raise ValueError("Use a supported email address.")
    local, domain = value.split("@")
    if not 1 <= len(local) <= 64 or not re.fullmatch(r"[a-z0-9!#$%&\x27*+/=?^_`{|}~.-]+", local):
        raise ValueError("Use a supported email address.")
    if local.startswith(".") or local.endswith(".") or ".." in local:
        raise ValueError("Use a supported email address.")
    labels = domain.split(".")
    if len(labels) < 2 or any(
        not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in labels
    ):
        raise ValueError("Use a supported email address.")
    return value


def delivery(cfg):
    from app import main

    if cfg.lifecycle_email_adapter == "brevo":
        from app.saas.email_delivery import BrevoDelivery

        return BrevoDelivery(cfg)
    if cfg.lifecycle_email_adapter == "smtp":
        from app.saas.email_delivery import SMTPDelivery

        return SMTPDelivery(cfg)
    return (
        getattr(main.app.state, "lifecycle_outbox", None)
        if cfg.app_environment == "testing" and cfg.lifecycle_email_adapter == "test"
        else None
    )


def action_request(email, purpose, cfg, user_id=None):
    adapter = delivery(cfg)
    token = secrets.token_urlsafe(32)
    digest = auth.digest(token)
    recipient = None
    previous_hash = None
    issued_version = None
    issued_email = None
    ident = None
    tick = auth.now()
    day = tick.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        with auth.transaction() as session:
            user = session.scalar(
                select(User)
                .where(
                    User.id == user_id if user_id is not None else User.email_normalized == email
                )
                .with_for_update()
            )
            # Same bounded persistent request budget for known and unknown addresses.
            # Global first bounds hashed-address row creation to 100 per UTC day.
            for scope, limit in (("mail-global", 20 if cfg.deployment_profile == "render_free" else 100), ("mail:" + auth.digest(email), 5)):
                usage.reserve_counter(
                    session, scope, "lifecycle_mail", day, day + timedelta(days=1), 1, limit
                )
                session.execute(
                    update(QuotaCounter)
                    .where(
                        QuotaCounter.scope_key == scope,
                        QuotaCounter.metric == "lifecycle_mail",
                        QuotaCounter.period_start == day,
                    )
                    .values(reserved=QuotaCounter.reserved - 1, consumed=QuotaCounter.consumed + 1)
                )
            if (
                adapter is not None
                and user
                and user.status == "active"
                and (purpose != "verify_email" or user.email_verified_at is None)
            ):
                previous_hash = session.scalar(
                    select(AccountActionToken.token_hash).where(
                        AccountActionToken.user_id == user.id,
                        AccountActionToken.purpose == purpose,
                    )
                )
                ident, issued_version, issued_email = user.id, user.credential_version, user.email_normalized
                recipient = email
    except HTTPException as exc:
        if exc.status_code != 429:
            raise
        return GENERIC.copy()
    if recipient:
        path = "verify" if purpose == "verify_email" else "reset"
        try:
            adapter.send(
                LifecycleMessage(
                    recipient,
                    cfg.app_origin.rstrip("/")
                    + "/account/"
                    + path
                    + "#token="
                    + quote(token, safe=""),
                    purpose,
                )
            )
        except Exception as exc:
            # The replacement was never installed: retain the old valid link, even
            # on ambiguous acceptance. Never retry an ambiguous delivery blindly.
            from app.core.observability import emit
            from app.saas.email_delivery import DeliveryFailure

            emit("lifecycle_delivery_failed", category=exc.category if isinstance(exc, DeliveryFailure) else "delivery")
            return GENERIC.copy()
        # No network I/O under SQL locks. Compare-and-swap after delivery ensures
        # a concurrent replacement or consumption cannot resurrect/revoke a link.
        with auth.transaction() as session:
            user = session.scalar(select(User).where(User.id == ident).with_for_update())
            old = session.scalar(select(AccountActionToken).where(
                AccountActionToken.user_id == ident, AccountActionToken.purpose == purpose,
            ).with_for_update())
            if (
                user is None or user.status != "active" or user.deletion_requested_at is not None
                or user.credential_version != issued_version or user.email_normalized != issued_email
                or (purpose == "verify_email" and user.email_verified_at is not None)
                or (old.token_hash if old else None) != previous_hash
            ):
                return GENERIC.copy()
            if old:
                session.delete(old)
                session.flush()
            session.add(AccountActionToken(
                token_hash=digest, user_id=ident, purpose=purpose, email_at_issue=email,
                credential_version=issued_version, created_at=tick,
                expires_at=tick + (timedelta(hours=24) if purpose == "verify_email" else timedelta(minutes=15)),
            ))
    return GENERIC.copy()


def consume(token, purpose, new_password=None):
    try:
        return _consume(token, purpose, new_password)
    except IntegrityError:
        with auth.transaction() as session:
            session.execute(
                delete(AccountActionToken).where(
                    AccountActionToken.token_hash == auth.digest(token)
                )
            )
        raise HTTPException(
            400,
            "This link cannot be completed. Recover your existing account or request a new link.",
        ) from None


def _consume(token, purpose, new_password=None):
    digest = auth.digest(token)
    with database.SessionLocal() as session:
        row = session.get(AccountActionToken, digest)
        if row is None or row.purpose != purpose or row.expires_at <= auth.now():
            raise HTTPException(
                400, "This link is invalid, expired or already used. Request a new one."
            )
        ident = row.user_id
    # Password hashing is bounded and outside a SQL transaction. Recheck everything
    # after hashing, so only one concurrent reset can commit.
    encoded = auth.hash_password(new_password) if new_password is not None else None
    with auth.transaction() as session:
        user = session.scalar(select(User).where(User.id == ident).with_for_update())
        row = session.scalar(
            select(AccountActionToken)
            .where(AccountActionToken.token_hash == digest)
            .with_for_update()
        )
        if (
            user is None
            or user.status != "active"
            or user.deletion_requested_at is not None
            or row is None
            or row.purpose != purpose
            or row.expires_at <= auth.now()
            or row.credential_version != user.credential_version
        ):
            raise HTTPException(
                400, "This link is invalid, expired or already used. Request a new one."
            )
        if purpose == "verify_email":
            if row.email_at_issue is None:
                raise HTTPException(400, "This link is invalid or expired.")
            user.email_normalized = row.email_at_issue
            user.email_verified_at = auth.now()
            session.delete(row)
        else:
            user.password_hash = encoded
            user.credential_version += 1
            session.execute(delete(AuthSession).where(AuthSession.user_id == ident))
            session.execute(delete(AccountActionToken).where(AccountActionToken.user_id == ident))
    return {
        "message": "Email verified. Sign in or refresh your account."
        if purpose == "verify_email"
        else "Password reset. All sessions were revoked. Sign in again."
    }


def confirmed_user(user, password):
    with database.SessionLocal() as session:
        current = session.get(User, user["id"])
        encoded = current.password_hash if current else auth.dummy_hash()
        version = current.credential_version if current else -1
        valid = auth.verify_password(encoded, password)
        if not valid or current is None or current.status != "active":
            raise HTTPException(400, "Password confirmation failed.")
    return encoded, version


def locked_confirmed(session, user, encoded, version, request, cfg):
    current = session.scalar(select(User).where(User.id == user["id"]).with_for_update())
    cookie, _ = auth.cookie_names(cfg)
    current_session = session.get(AuthSession, auth.digest(request.cookies.get(cookie, "")))
    if (
        current is None
        or current.status != "active"
        or current.password_hash != encoded
        or current.credential_version != version
        or current_session is None
        or current_session.user_id != user["id"]
    ):
        raise HTTPException(400, "Authentication changed. Sign in again.")
    return current


def enroll(user, email, password, request, cfg):
    encoded, version = confirmed_user(user, password)
    try:
        with auth.transaction() as session:
            current = locked_confirmed(session, user, encoded, version, request, cfg)
            if current.email_normalized is not None and current.email_normalized != email:
                raise HTTPException(
                    400, "Changing an enrolled email requires a separate recovery policy."
                )
    except IntegrityError:
        return GENERIC.copy()
    return action_request(email, "verify_email", cfg, user_id=user["id"])


def change_password(user, password, new_password, request, response, cfg):
    encoded, version = confirmed_user(user, password)
    replacement = auth.hash_password(new_password)
    with auth.transaction() as session:
        current = locked_confirmed(session, user, encoded, version, request, cfg)
        current.password_hash = replacement
        current.credential_version += 1
        session.execute(delete(AuthSession).where(AuthSession.user_id == user["id"]))
        session.execute(delete(AccountActionToken).where(AccountActionToken.user_id == user["id"]))
    # Intentional stronger policy: reauthenticate after change; no session survives.
    auth.logout(request, response, cfg)
    return {"message": "Password changed. All sessions were revoked. Sign in again."}


def request_deletion(user, password, confirmation, request, response, cfg, indexer):
    if confirmation != "DELETE " + user["handle"]:
        raise HTTPException(400, "Type DELETE followed by your handle to confirm.")
    encoded, version = confirmed_user(user, password)
    with auth.transaction() as session:
        current = locked_confirmed(session, user, encoded, version, request, cfg)
        current.status = "disabled"
        current.deletion_requested_at = auth.now()
        current.credential_version += 1
        session.execute(delete(AuthSession).where(AuthSession.user_id == user["id"]))
        session.execute(delete(AccountActionToken).where(AccountActionToken.user_id == user["id"]))
        session.execute(
            update(database.AnalysisRecord)
            .where(database.AnalysisRecord.user_id == user["id"])
            .values(deleted_at=auth.now())
        )
    auth.logout(request, response, cfg)
    from app.saas.jobs import cancel_user

    cancel_user(user["id"])
    result = cleanup_account(user["id"], indexer)
    if result["state"] != "deleted":
        response.status_code = 202
    return result


def cleanup_account(ident, indexer):
    pending = {
        "state": "deletion_pending",
        "message": "Access revoked. Cleanup will resume after active work stops or at the next maintenance/startup pass.",
    }
    if not _cleanup_lock.acquire(blocking=False):
        return pending
    try:
        with database.SessionLocal() as session:
            current = session.get(User, ident)
            if current is None:
                return {"state": "deleted"}
            if current.status != "disabled" or current.deletion_requested_at is None:
                raise RuntimeError("Deletion marker required.")
            user = auth.public_user(current)
            analyses = list(
                session.scalars(
                    select(database.AnalysisRecord.id).where(
                        database.AnalysisRecord.user_id == ident
                    )
                )
            )
        from app.saas.indexing import delete_owned

        waiting = False
        for analysis in analyses:
            waiting |= delete_owned(analysis, user, indexer)["state"] != "deleted"
        with auth.transaction() as session:
            current = session.scalar(select(User).where(User.id == ident).with_for_update())
            active = session.scalar(
                select(UsageOperation.id)
                .where(
                    UsageOperation.user_id == ident,
                    UsageOperation.state.in_(["running", "reserved"]),
                )
                .limit(1)
            )
            remaining = session.scalar(
                select(database.AnalysisRecord.id)
                .where(database.AnalysisRecord.user_id == ident)
                .limit(1)
            )
            if waiting or active or remaining:
                return pending
            # Keep aggregate financial/operational facts only; discard identity-bearing
            # receipts, hashes and links rather than merely nulling the user FK.
            session.execute(
                update(UsageOperation)
                .where(UsageOperation.user_id == ident)
                .values(
                    user_id=None,
                    analysis_id=None,
                    parent_id=None,
                    idempotency_key_hash=secrets.token_hex(32),
                    work_receipt=None,
                )
            )
            session.execute(delete(QuotaCounter).where(QuotaCounter.scope_key == ident))
            # Shared, short-lived address abuse buckets outlive account deletion
            # until UTC expiry/maintenance; deleting an account must not reset them.
            session.delete(current)
        return {
            "state": "deleted",
            "message": "Account and active repository data deleted. De-identified usage is retained; backup erasure requires operator retention procedures.",
        }
    finally:
        _cleanup_lock.release()


def cleanup_pending(indexer, limit=20):
    with database.SessionLocal() as session:
        ids = list(
            session.scalars(
                select(User.id)
                .where(User.deletion_requested_at.is_not(None), User.status == "disabled")
                .limit(min(20, limit))
            )
        )
    results = [cleanup_account(ident, indexer)["state"] for ident in ids]
    with auth.transaction() as session:
        session.execute(
            delete(AccountActionToken).where(AccountActionToken.expires_at <= auth.now())
        )
        session.execute(
            delete(QuotaCounter).where(
                QuotaCounter.metric == "lifecycle_mail", QuotaCounter.period_end <= auth.now()
            )
        )
    return {"completed": results.count("deleted"), "pending": results.count("deletion_pending")}


if __name__ == "__main__":
    import argparse
    import asyncio

    parser = argparse.ArgumentParser()
    parser.add_argument("--cleanup-pending", action="store_true", required=True)
    parser.parse_args()

    async def maintenance():
        from app import main

        if main.settings.deployment_mode != "saas":
            raise RuntimeError("Maintenance requires an isolated SaaS database.")
        async with main.lifespan(main.app):
            print("Account cleanup/startup recovery completed; no credentials emitted.")

    asyncio.run(maintenance())
