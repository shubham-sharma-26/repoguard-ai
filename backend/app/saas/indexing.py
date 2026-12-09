"""Ownership and transactional batch receipts around the existing indexer."""

import hashlib
import json
import re
import shutil

from fastapi import HTTPException
from sqlalchemy import DateTime, bindparam, select, text

from app import database
from app.saas import usage
from app.saas.auth import now, transaction
from app.saas.models import UsageOperation


class Hooks:
    def __init__(self, user, cfg, analysis, op):
        self.user, self.cfg, self.analysis, self.op = user, cfg, analysis, op
        self.deadline = cfg.indexing_deadline_seconds

    def check_active(self):
        with database.engine.connect() as c:
            exists = c.execute(
                text(
                    "SELECT id FROM analysis_runs WHERE id=:id AND user_id=:user AND deleted_at IS NULL"
                ),
                {"id": self.analysis.id, "user": self.user["id"]},
            ).first()
        if not exists:
            raise RuntimeError("Snapshot no longer active.")

    def before(self, keys, model):
        self.check_active()
        key = hashlib.sha256(json.dumps([self.analysis.id, model, keys]).encode()).hexdigest()
        # A deterministic batch receipt prevents duplicate successful work accounting.
        paid = set()
        with database.SessionLocal() as session:
            for old in session.scalars(
                select(UsageOperation).where(
                    UsageOperation.user_id == self.user["id"],
                    UsageOperation.analysis_id == self.analysis.id,
                    UsageOperation.kind == "embedding",
                    UsageOperation.model == model,
                    UsageOperation.state == "completed",
                )
            ):
                paid.update(json.loads(old.work_receipt)["chunks"])
            for _ in range(100):
                previous = session.scalar(
                    select(UsageOperation).where(
                        UsageOperation.user_id == self.user["id"],
                        UsageOperation.kind == "embedding",
                        UsageOperation.idempotency_key_hash == usage.digest(key),
                    )
                )
                if previous is None:
                    break
                if previous.state == "completed":
                    return None
                if previous.state in {"running", "reserved"}:
                    raise RuntimeError("Unsettled embedding receipt requires recovery.")
                key += ":" + previous.id
            else:
                raise RuntimeError("Embedding retry limit reached.")
        return usage.admit(
            self.user,
            "embedding",
            key,
            self.cfg,
            analysis_id=self.analysis.id,
            units=sum(key not in paid for key in keys),
            receipt=keys,
            model=model,
            parent_id=self.op,
        )

    def after(self, op, state, count):
        if op:
            with database.SessionLocal() as session:
                reserved = session.get(UsageOperation, op).reserved_units
            usage.finish(op, state, completed=min(count, reserved))

    def finished(self, state, error_category=None):
        usage.finish(
            self.op,
            "completed" if state == "ready" else "cancelled" if state == "cancelled" else "failed",
            error_category=error_category,
        )


def recover_batch(op, root):
    """Reconcile a committed file whose SQL settlement was interrupted."""
    from app.schemas import AnalysisResult
    from app.services.embedding_index import chunk_key
    from app.services.local_embeddings import IDENTITY
    from app.services.reporting import source_range_is_indexed
    from app.services.semantic_indexing import SemanticIndexer

    if op.model != IDENTITY or not op.analysis_id:
        return 0
    with database.engine.connect() as c:
        payload = c.execute(
            text(
                "SELECT payload FROM analysis_runs WHERE id=:id AND user_id=:user AND deleted_at IS NULL"
            ),
            {"id": op.analysis_id, "user": op.user_id},
        ).scalar()
    if not payload:
        return 0
    a = AnalysisResult.model_validate_json(payload)
    keys = json.loads(op.work_receipt)["chunks"]
    if not 0 < len(keys) <= 4:
        return 0
    eligible = {
        i: chunk_key(a, c, op.model, 384)
        for i, c in enumerate(a.chunks)
        if source_range_is_indexed(a, c.path, c.start_line, c.end_line)
    }
    directory = (
        root / hashlib.sha256(json.dumps([a.id, a.commit_sha, op.model]).encode()).hexdigest()
    )
    file = directory / ("batch-" + hashlib.sha256(json.dumps(keys).encode()).hexdigest() + ".json")
    try:
        meta = json.loads((directory / "progress.json").read_text())
        if (
            meta.get("user_id") != op.user_id
            or meta.get("analysis_id") != a.id
            or meta.get("commit_sha") != a.commit_sha
        ):
            return 0
        rows = json.loads(file.read_text())
        if [r["key"] for r in rows] != keys or any(r.get("operation_id") != op.id for r in rows):
            return 0
        # Reuse the actual vector validator, including corpus keys/dimensions/finite norm.
        valid = SemanticIndexer._vectors(None, directory, eligible, 384)
        return (
            len(keys)
            if all(r["index"] in valid and r["vector"] == valid[r["index"]] for r in rows)
            else 0
        )
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def delete_owned(analysis_id, user, indexer):
    from sqlalchemy import inspect

    from app.schemas import AnalysisResult

    with transaction() as session:
        row = session.execute(
            text("SELECT payload FROM analysis_runs WHERE id=:id AND user_id=:user"),
            {"id": analysis_id, "user": user["id"]},
        ).first()
        if not row:
            raise HTTPException(404, "Analysis not found")
        analysis = AnalysisResult.model_validate_json(row[0])
        session.execute(
            text(
                "UPDATE analysis_runs SET deleted_at=:now WHERE id=:id AND user_id=:user"
            ).bindparams(bindparam("now", type_=DateTime())),
            {"id": analysis_id, "user": user["id"], "now": now()},
        )
        models = set(
            session.scalars(
                select(UsageOperation.model).where(
                    UsageOperation.analysis_id == analysis_id,
                    UsageOperation.user_id == user["id"],
                    UsageOperation.model.is_not(None),
                )
            )
        )
    try:
        indexer.cancel(analysis)
        provider = indexer.provider_factory()
        if provider:
            models.add(provider.embedding_model)
    except ValueError:
        pass
    keys = {
        hashlib.sha256(json.dumps([analysis.id, analysis.commit_sha, model]).encode()).hexdigest()
        for model in models
    }
    # Persisted metadata also covers a job that failed before its first batch receipt.
    root = indexer.root.resolve()
    with indexer.guard:
        if root.exists():
            for number, candidate in enumerate(root.iterdir()):
                if number >= 10000:
                    raise RuntimeError(
                        "Index cleanup discovery bound reached; operator review required."
                    )
                if candidate.is_symlink() or not candidate.is_dir():
                    continue
                metadata = candidate / "progress.json"
                if metadata.is_symlink() or not metadata.exists() or metadata.stat().st_size > 4096:
                    continue
                try:
                    meta = json.loads(metadata.read_text())
                    if (
                        meta.get("user_id") == user["id"]
                        and meta.get("analysis_id") == analysis.id
                        and meta.get("commit_sha") == analysis.commit_sha
                    ):
                        model = meta.get("model")
                        expected = hashlib.sha256(
                            json.dumps([analysis.id, analysis.commit_sha, model]).encode()
                        ).hexdigest()
                        if candidate.name == expected:
                            keys.add(expected)
                except (ValueError, OSError):
                    raise RuntimeError("Index metadata requires cleanup review.") from None
        if indexer.active_key in keys and indexer.future is not None and not indexer.future.done():
            return {
                "state": "deletion_pending",
                "message": "Access revoked; waiting for the in-flight indexing batch.",
            }
        for key in keys:
            target = root / key
            if target.is_symlink() or target.resolve().parent != root:
                raise RuntimeError("Invalid index cleanup path")
            if target.exists():
                shutil.rmtree(target)
        active = root / "active.json"
        if active.exists() and not active.is_symlink() and active.stat().st_size <= 256:
            if json.loads(active.read_text()).get("key") in keys:
                active.unlink()
    with database.engine.begin() as c:
        # Names come only from inspected, strictly validated application tables.
        if database.engine.dialect.name == "postgresql":
            for name in inspect(c).get_table_names():
                match = re.fullmatch(r"repoguard_chunk_vectors_(\d{1,4})", name)
                if match and 1 <= int(match[1]) <= 4096:
                    c.execute(
                        text(f"DELETE FROM {name} WHERE analysis_id=:id AND commit_sha=:commit"),
                        {"id": analysis_id, "commit": analysis.commit_sha},
                    )
        c.execute(
            text(
                "DELETE FROM analysis_runs WHERE id=:id AND user_id=:user AND deleted_at IS NOT NULL"
            ),
            {"id": analysis_id, "user": user["id"]},
        )
    return {"state": "deleted"}
