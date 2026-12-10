"""Transactional, source-free admission and idempotent usage settlement."""

import json
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError

from app import database
from app.saas.auth import digest, now, transaction
from app.saas.models import QuotaCounter, UsageOperation, User

METRICS = {
    "index": "index_attempts_per_utc_day",
    "analysis": "analysis_attempts_per_utc_day",
    "qa": "qa_requests_per_utc_day",
    "generation": "generation_attempts_per_utc_day",
    "embedding": "embedding_new_chunks_per_utc_day",
}
POOLS = {"analysis": "analyses", "qa": "qa", "index": "indexing_jobs"}


def policy(cfg):
    if cfg.deployment_profile == "render_free":
        entry = {
            "enabled": True, "analysis_attempts_per_utc_day": 2, "qa_requests_per_utc_day": 15,
            "generation_attempts_per_utc_day": 0, "embedding_new_chunks_per_utc_day": 0,
            "stored_analyses": 2, "active_analyses": 1, "active_indexing_jobs": 0,
            "active_qa": 1, "index_attempts_per_utc_day": 0,
        }
        return {"policy_version": "render-free-v1", "global": {
            "active_analyses": 1, "active_qa": 1, "active_indexing_jobs": 0,
            "analysis_attempts_per_utc_day": 10, "qa_requests_per_utc_day": 75,
            "generation_attempts_per_utc_day": 0,
        }, "plans": {"free": entry, "pro": {**entry, "enabled": False}, "team": {"enabled": False}}}
    path = (
        Path(cfg.plan_entitlements_file)
        if cfg.plan_entitlements_file
        else Path(__file__).with_name("entitlements.json")
    )
    if path.stat().st_size > 16000:
        raise RuntimeError("Entitlement policy exceeds bounds.")
    data = json.loads(path.read_text())
    for plan in ("free", "pro"):
        entry = data["plans"][plan]
        for key in (
            *METRICS.values(),
            "stored_analyses",
            "active_analyses",
            "active_qa",
            "active_indexing_jobs",
        ):
            if type(entry[key]) is not int or not 0 <= entry[key] <= 100000:
                raise RuntimeError("Invalid entitlement policy.")
    for key, maximum in (("active_analyses", 2), ("active_qa", 4), ("active_indexing_jobs", 1)):
        value = data["global"][key]
        if type(value) is not int or not 1 <= value <= maximum:
            raise RuntimeError("Policy exceeds bounded single-worker capacity.")
    generation_limit = data["global"].get("generation_attempts_per_utc_day", 100)
    if type(generation_limit) is not int or not 0 <= generation_limit <= 10000:
        raise RuntimeError("Invalid generation budget.")
    if data["plans"]["team"]["enabled"] or len(data["policy_version"]) > 32:
        raise RuntimeError("Team collaboration is not supported.")
    return data


def reserve_counter(session, scope, metric, start, end, units, limit, capacity=False):
    insert = sqlite_insert if database.engine.dialect.name == "sqlite" else pg_insert
    session.execute(
        insert(QuotaCounter)
        .values(
            scope_key=scope,
            metric=metric,
            period_start=start,
            period_end=end,
            consumed=0,
            reserved=0,
        )
        .on_conflict_do_nothing()
    )
    result = session.execute(
        update(QuotaCounter)
        .where(
            QuotaCounter.scope_key == scope,
            QuotaCounter.metric == metric,
            QuotaCounter.period_start == start,
            QuotaCounter.consumed + QuotaCounter.reserved + units <= limit,
        )
        .values(reserved=QuotaCounter.reserved + units)
    )
    if result.rowcount != 1:
        raise HTTPException(
            503 if capacity else 429,
            "Processing capacity is busy; try later."
            if capacity
            else "Your usage limit was reached.",
            headers={"Retry-After": "30" if capacity else "60"},
        )
    return [scope, metric, start.isoformat(), units]


def admit(
    user, kind, key, cfg, analysis_id=None, units=1, receipt=None, model=None, parent_id=None
):
    rules = policy(cfg)
    plan = rules["plans"].get(user["plan"])
    if kind != "delete" and (not plan or not plan.get("enabled")):
        raise HTTPException(403, "This plan is not enabled.")
    tick = now()
    day = tick.replace(hour=0, minute=0, second=0, microsecond=0)
    op_id = str(uuid.uuid4())
    key_hash = digest(key)
    try:
        with transaction() as session:
            account = session.scalar(select(User).where(User.id == user["id"]).with_for_update())
            if account is None or account.status != "active" or account.deletion_requested_at is not None:
                raise HTTPException(403, "Account is not active.")
            if kind in METRICS and account.email_verified_at is None:
                raise HTTPException(403, "Verify your email before using repository resources.")
            if session.scalar(
                select(UsageOperation.id).where(
                    UsageOperation.user_id == user["id"],
                    UsageOperation.kind == kind,
                    UsageOperation.idempotency_key_hash == key_hash,
                )
            ):
                raise HTTPException(
                    409,
                    "This operation was already admitted. Check usage before starting a new request.",
                )
            info = {"quota": [], "active": [], "chunks": receipt or []}
            if kind in METRICS:
                metric = METRICS[kind]
                info["quota"].append(
                    reserve_counter(
                        session,
                        user["id"],
                        metric,
                        day,
                        day + timedelta(days=1),
                        units,
                        plan[metric],
                    )
                )
                if kind == "generation" or (cfg.deployment_profile == "render_free" and kind in {"analysis", "qa"}):
                    info["quota"].append(
                        reserve_counter(
                            session,
                            "global",
                            metric,
                            day,
                            day + timedelta(days=1),
                            1,
                            rules["global"].get(metric, 100),
                        )
                    )
            if kind in POOLS:
                metric = "active_" + POOLS[kind]
                epoch, end = datetime(1970, 1, 1), datetime(2099, 1, 1)
                info["active"].append(
                    reserve_counter(session, user["id"], metric, epoch, end, 1, plan[metric])
                )
                info["active"].append(
                    reserve_counter(
                        session, "global", metric, epoch, end, 1, rules["global"][metric], True
                    )
                )
            session.add(
                UsageOperation(
                    id=op_id,
                    user_id=user["id"],
                    analysis_id=analysis_id,
                    parent_id=parent_id,
                    kind=kind,
                    idempotency_key_hash=key_hash,
                    state="running",
                    policy_version=rules["policy_version"],
                    work_receipt=json.dumps(info),
                    reserved_units=units,
                    completed_units=0,
                    model=model,
                    created_at=tick,
                    started_at=tick,
                )
            )
    except IntegrityError:
        raise HTTPException(409, "This operation was already admitted.") from None
    return op_id


def finish(op_id, state="completed", completed=None, **metadata):
    with transaction() as session:
        op = session.scalar(
            select(UsageOperation).where(UsageOperation.id == op_id).with_for_update()
        )
        if op is None or op.state not in {"running", "reserved"}:
            return False
        if op.kind == "generation" and state == "outcome_unknown" and op.actual_provider:
            state = "completed"
            completed = op.reserved_units
            metadata["error_category"] = "late_result_not_delivered"
        info = json.loads(op.work_receipt)
        done = op.reserved_units if completed is None and state == "completed" else completed or 0
        if not 0 <= done <= op.reserved_units:
            raise ValueError("Invalid settlement units")
        charged = done if op.kind == "embedding" else op.reserved_units
        for bucket, consume in (("quota", charged), ("active", 0)):
            for scope, metric, start, units in info[bucket]:
                result = session.execute(
                    update(QuotaCounter)
                    .where(
                        QuotaCounter.scope_key == scope,
                        QuotaCounter.metric == metric,
                        QuotaCounter.period_start == datetime.fromisoformat(start),
                        QuotaCounter.reserved >= units,
                    )
                    .values(
                        reserved=QuotaCounter.reserved - units,
                        consumed=QuotaCounter.consumed + min(consume, units),
                    )
                )
                if result.rowcount != 1:
                    raise RuntimeError("Quota settlement consistency failure")
        op.state = state
        op.completed_units = done
        op.finished_at = now()
        op.duration_ms = max(0, int((op.finished_at - op.started_at).total_seconds() * 1000))
        for key, value in metadata.items():
            if key in {
                "analysis_id",
                "attempted_provider",
                "actual_provider",
                "model",
                "input_tokens",
                "output_tokens",
                "fallback_used",
                "error_category",
            }:
                setattr(op, key, value)
        kind, duration = op.kind, op.duration_ms
    from app.core.observability import emit

    emit("operation_settled", kind=kind, state=state, duration_ms=duration)
    return True


def provider_attempt(name, model):
    from app.saas.context import operation

    current = operation.get()
    if current is None:
        return None
    user, cfg, parent = current
    if not cfg.external_ai_enabled:
        raise RuntimeError("External generation is disabled.")
    op = admit(user, "generation", str(uuid.uuid4()), cfg, parent_id=parent, model=model)
    with transaction() as session:
        session.get(UsageOperation, op).attempted_provider = name
    return op


def token_count(value):
    return value if type(value) is int and 0 <= value < 10000000 else None


def overview(user, cfg):
    rules = policy(cfg)
    with database.SessionLocal() as session:
        counters = session.scalars(
            select(QuotaCounter).where(
                QuotaCounter.scope_key == user["id"], QuotaCounter.period_end > now()
            )
        )
        items = [
            {
                "metric": c.metric,
                "used": c.consumed,
                "reserved": c.reserved,
                "limit": rules["plans"][user["plan"]].get(c.metric),
                "resets_at": c.period_end.isoformat() + "Z",
            }
            for c in counters
        ]
        pending_deletions = list(
            session.scalars(
                select(database.AnalysisRecord.id).where(
                    database.AnalysisRecord.user_id == user["id"],
                    database.AnalysisRecord.deleted_at.is_not(None),
                )
            )
        )
        operations = session.scalars(
            select(UsageOperation)
            .where(UsageOperation.user_id == user["id"])
            .order_by(UsageOperation.created_at.desc())
            .limit(30)
        )
        history = [
            {
                "id": o.id,
                "kind": o.kind,
                "analysis_id": o.analysis_id,
                "state": o.state,
                "completed_units": o.completed_units,
                "attempted_provider": o.attempted_provider,
                "actual_provider": o.actual_provider,
                "input_tokens": o.input_tokens,
                "output_tokens": o.output_tokens,
                "fallback_used": o.fallback_used,
                "duration_ms": o.duration_ms,
            }
            for o in operations
        ]
    return {
        "plan": user["plan"],
        "limits": rules["plans"][user["plan"]],
        "counters": items,
        "operations": history,
        "pending_deletions": pending_deletions,
        "external_ai_enabled": cfg.external_ai_enabled,
    }


def recover_operations(index_root=None):
    # Called only while the exclusive SaaS process lease is held at startup.
    with database.SessionLocal() as session:
        pending = [
            (o.id, o.kind, o)
            for o in session.scalars(
                select(UsageOperation).where(UsageOperation.state.in_(["running", "reserved"]))
            )
        ]
    for ident, kind, record in pending:
        if kind == "embedding" and index_root is not None:
            from app.saas.indexing import recover_batch

            count = recover_batch(record, index_root)
            finish(
                ident,
                "completed" if count else "interrupted",
                completed=count,
                error_category=None if count else "process_interrupted",
            )
            continue
        finish(
            ident,
            "outcome_unknown" if kind == "generation" else "interrupted",
            error_category="process_interrupted",
        )


def request_key(request):
    key = request.headers.get("idempotency-key") or str(uuid.uuid4())
    if (
        not 8 <= len(key) <= 128
        or not key.isascii()
        or not all(c.isalnum() or c in "-_.:" for c in key)
    ):
        raise HTTPException(400, "Invalid idempotency key.")
    return key


def qa_metadata(op_id, answer):
    with database.SessionLocal() as session:
        child = session.scalar(
            select(UsageOperation)
            .where(UsageOperation.parent_id == op_id, UsageOperation.kind == "generation")
            .order_by(UsageOperation.created_at.desc())
            .limit(1)
        )
        actual = (
            answer.get("provider_name")
            if answer.get("generation_mode") == "llm"
            else "local"
            if answer.get("generation_mode") == "local"
            else None
        )
        return {
            "actual_provider": actual,
            "attempted_provider": child.attempted_provider if child else None,
            "model": child.model if child else None,
            "input_tokens": child.input_tokens if child else None,
            "output_tokens": child.output_tokens if child else None,
            "fallback_used": bool(child and actual != child.attempted_provider),
        }


def record_provider_metadata(name, input_tokens, output_tokens):
    """Record actual SDK metadata, including a result arriving after a request timeout."""
    from app.saas.context import generation_receipt

    receipt = generation_receipt.get()
    if not receipt:
        return
    try:
        with transaction() as session:
            op = session.scalar(
                select(UsageOperation).where(UsageOperation.id == receipt).with_for_update()
            )
            if not op:
                return
            op.actual_provider = name
            if token_count(input_tokens) is not None:
                op.input_tokens = input_tokens
            if token_count(output_tokens) is not None:
                op.output_tokens = output_tokens
            if op.state == "outcome_unknown":
                # Reservation was settled once at timeout. Never charge it again.
                op.state = "completed"
                op.completed_units = op.reserved_units
                op.error_category = "late_result_not_delivered"
                op.finished_at = now()
                op.duration_ms = max(
                    0, int((op.finished_at - op.started_at).total_seconds() * 1000)
                )
            if op.parent_id:
                parent = session.get(UsageOperation, op.parent_id)
                if parent:
                    parent.input_tokens = op.input_tokens
                    parent.output_tokens = op.output_tokens
    except Exception:
        # Database trouble must not turn a provider response into a credential-bearing error.
        import logging

        logging.getLogger("repoguard.usage").warning(
            "Provider usage metadata could not be persisted"
        )
