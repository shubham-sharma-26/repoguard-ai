"""Explicit single-worker local indexing, persisted separately from immutable analyses."""

import hashlib
import json
import math
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.schemas import AnalysisResult
from app.services.embedding_index import chunk_key
from app.services.reporting import source_range_is_indexed


class IndexBusy(RuntimeError):
    pass


class FileLease:
    """OS-owned lease: automatically released on process death; no stale PID timeout."""

    def __init__(self, path):
        self.file = open(path, "a+b")
        self.file.seek(0, 2)
        if self.file.tell() == 0:
            self.file.write(b"0")
            self.file.flush()
        self.file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise IndexBusy("Another indexing operation is active.") from None

    def close(self):
        if self.file.closed:
            return
        self.file.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
        self.file.close()


def atomic_json(path, payload):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        # Windows briefly denies replacement while a status reader/antivirus holds the target.
        for attempt in range(8):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.01)
    finally:
        temporary.unlink(missing_ok=True)


class SemanticIndexer:
    def __init__(self, directory, provider_factory):
        self.root = Path(directory).resolve()
        # Extended paths keep atomic batches usable in deeply nested Windows workspaces.
        if os.name == "nt" and not str(self.root).startswith("\\\\?\\"):
            self.root = Path("\\\\?\\" + str(self.root))
        self.provider_factory = provider_factory
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="repoguard-index")
        self.guard = threading.Lock()
        self.future = None
        self.active_key = None
        self.stop = threading.Event()
        self.closed = False

    def _context(self, analysis):
        provider = self.provider_factory()
        if provider is None:
            raise ValueError("Local embeddings are not configured.")
        if len(analysis.chunks) > 2000:
            raise ValueError("Snapshot exceeds the 2000-chunk indexing bound.")
        key = hashlib.sha256(
            json.dumps([analysis.id, analysis.commit_sha, provider.embedding_model]).encode()
        ).hexdigest()
        corpus = hashlib.sha256(
            json.dumps(
                [[c.path, c.start_line, c.end_line, c.text] for c in analysis.chunks]
            ).encode()
        ).hexdigest()
        eligible = {
            i: chunk_key(analysis, c, provider.embedding_model, provider.dimensions)
            for i, c in enumerate(analysis.chunks)
            if c.text.strip()
            and source_range_is_indexed(analysis, c.path, c.start_line, c.end_line)
        }
        self.root.mkdir(parents=True, exist_ok=True)
        directory = self.root / key
        directory.mkdir(exist_ok=True)
        return provider, key, corpus, eligible, directory

    def _vectors(self, directory, eligible, dimensions):
        result = {}
        for path in sorted(directory.glob("batch-*.json"))[:2000]:
            try:
                if path.stat().st_size > 1_000_000:
                    continue
                rows = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(rows, list) or len(rows) > 4:
                    continue
                for row in rows:
                    index = row["index"]
                    vector = row["vector"]
                    if (
                        index in eligible
                        and row["key"] == eligible[index][0]
                        and len(vector) == dimensions
                        and all(type(v) in (int, float) and math.isfinite(v) for v in vector)
                        and sum(v * v for v in vector) > 0
                    ):
                        result[index] = vector
            except (OSError, ValueError, KeyError, TypeError):
                continue  # Invalid/incomplete batches are missing work, never trusted vectors.
        return result

    def _running(self, key):
        if self.active_key == key and self.future is not None and not self.future.done():
            return True
        try:
            lease = FileLease(self.root / "worker.lock")
        except IndexBusy:
            try:
                return json.loads((self.root / "active.json").read_text())["key"] == key
            except (OSError, ValueError, KeyError, TypeError):
                return False
        else:
            lease.close()
            return False

    def status(self, analysis):
        try:
            provider, key, corpus, eligible, directory = self._context(analysis)
        except ValueError as exc:
            return {
                "state": "not_indexed",
                "completed": 0,
                "eligible": 0,
                "total": len(analysis.chunks),
                "configured": False,
                "message": str(exc),
                "cancel_requested": False,
                "model": None,
            }
        completed = len(self._vectors(directory, eligible, provider.dimensions))
        try:
            meta = json.loads((directory / "progress.json").read_text())
            if not isinstance(meta, dict):
                meta = {}
        except (OSError, ValueError):
            meta = {}
        from app.saas.context import principal

        user = principal.get()
        owner_mismatch = bool(meta and user and meta.get("user_id") != user["id"])
        if meta and (
            owner_mismatch
            or meta.get("corpus") != corpus
            or meta.get("dimensions") != provider.dimensions
            or meta.get("model") != provider.embedding_model
        ):
            return {
                "state": "failed",
                "completed": 0,
                "eligible": len(eligible),
                "total": len(analysis.chunks),
                "configured": True,
                "message": "Snapshot/model metadata mismatch; indexing refused.",
                "cancel_requested": False,
                "model": provider.embedding_model,
            }
        state = meta.get("state", "partially_indexed" if completed else "not_indexed")
        message = meta.get("message", "Lexical retrieval remains available.")
        if state == "indexing" and not self._running(key):
            state = "partially_indexed" if completed else "not_indexed"
            message = "Interrupted operation; resume explicitly. Completed batches are retained."
        if state == "ready" and completed != len(eligible):
            state = "partially_indexed" if completed else "not_indexed"
        if eligible and completed == len(eligible) and state != "indexing":
            state = "ready"
        return {
            "state": state,
            "completed": completed,
            "eligible": len(eligible),
            "total": len(analysis.chunks),
            "configured": True,
            "model": provider.embedding_model,
            "dimensions": provider.dimensions,
            "cancel_requested": (directory / "cancel").exists() and state == "indexing",
            "message": message,
        }

    def start(self, analysis, hooks=None):
        with self.guard:
            if self.closed:
                raise IndexBusy("Indexer is shutting down.")
            provider, key, corpus, eligible, directory = self._context(analysis)
            status = self.status(analysis)
            if status["state"] in {"ready", "indexing"}:
                return status
            if "mismatch" in status["message"]:
                raise ValueError(status["message"])
            if not eligible:
                raise ValueError("No complete text chunks are eligible.")
            if self.future is not None and not self.future.done():
                raise IndexBusy("The single indexing worker is busy; no job was queued.")
            lease = FileLease(self.root / "worker.lock")
            try:
                self.stop.clear()
                (directory / "cancel").unlink(missing_ok=True)
                meta = {
                    "state": "indexing",
                    "corpus": corpus,
                    "model": provider.embedding_model,
                    "dimensions": provider.dimensions,
                    "message": "Local indexing; completed batches remain usable.",
                }
                if hooks:
                    meta.update(
                        user_id=hooks.user["id"],
                        analysis_id=analysis.id,
                        commit_sha=analysis.commit_sha,
                    )
                atomic_json(self.root / "active.json", {"key": key})
                atomic_json(directory / "progress.json", meta)
                self.active_key = key
                self.future = self.executor.submit(
                    self._work, provider, eligible, directory, meta, lease, hooks
                )
            except Exception:
                lease.close()
                raise
        return self.status(analysis)

    def _work(self, provider, eligible, directory, meta, lease, hooks=None):
        started = time.monotonic()
        batch_op = None
        batch_durable = False
        try:
            completed = self._vectors(directory, eligible, provider.dimensions)
            pending = [i for i in eligible if i not in completed]
            for offset in range(0, len(pending), 4):
                if (
                    self.stop.is_set()
                    or (directory / "cancel").exists()
                    or (hooks and time.monotonic() - started >= hooks.deadline)
                ):
                    meta.update(
                        state="cancelled",
                        message="Stopped between batches; resume missing vectors explicitly.",
                    )
                    break
                indices = pending[offset : offset + 4]
                batch_durable = False
                keys = [eligible[i][0] for i in indices]
                batch_op = hooks.before(keys, provider.embedding_model) if hooks else None
                vectors = provider.encode_documents([eligible[i][1] for i in indices])
                if len(vectors) != len(indices) or any(
                    len(v) != provider.dimensions
                    or any(not math.isfinite(x) for x in v)
                    or sum(x * x for x in v) <= 0
                    for v in vectors
                ):
                    raise ValueError("Invalid embedding vectors")
                rows = [
                    {"index": i, "key": eligible[i][0], "vector": v}
                    for i, v in zip(indices, vectors, strict=True)
                ]
                name = hashlib.sha256(
                    json.dumps([eligible[i][0] for i in indices]).encode()
                ).hexdigest()
                if hooks:
                    hooks.check_active()
                    for row in rows:
                        row["operation_id"] = batch_op
                atomic_json(directory / f"batch-{name}.json", rows)
                batch_durable = True
                if hooks:
                    hooks.after(batch_op, "completed", len(indices))
                    batch_op = None
                meta["completed"] = len(completed) + min(offset + 4, len(pending))
                atomic_json(directory / "progress.json", meta)
            else:
                meta.update(
                    state="ready",
                    message="All eligible chunks indexed; excluded/incomplete source is not represented.",
                )
        except Exception as exc:
            if hooks and batch_op and not batch_durable:
                hooks.after(batch_op, "failed", 0)
            # Native/provider exception text may include source; never persist it.
            limited = getattr(exc, "status_code", None) in {429, 503}
            meta.update(
                state="failed",
                error_category="quota_or_capacity" if limited else "indexing_failed",
                message="Indexing paused: a usage or capacity limit was reached. Completed batches are retained."
                if limited
                else "Local indexing failed. Completed batches are retained; retry missing work.",
            )
        finally:
            try:
                atomic_json(directory / "progress.json", meta)
            finally:
                lease.close()
                if hooks:
                    hooks.finished(meta["state"], meta.get("error_category"))

    def cancel(self, analysis):
        _, _, _, _, directory = self._context(analysis)
        if self.status(analysis)["state"] == "indexing":
            (directory / "cancel").touch()
        return self.status(analysis)

    def overlay(self, analysis: AnalysisResult):
        try:
            provider, _, _, eligible, directory = self._context(analysis)
            status = self.status(analysis)
            if "mismatch" in status["message"]:
                return analysis
            vectors = self._vectors(directory, eligible, provider.dimensions)
            if not vectors:
                return analysis
            chunks = [
                c.model_copy(
                    update={
                        "embedding": vectors.get(i),
                        "embedding_model": provider.embedding_model if i in vectors else None,
                    }
                )
                for i, c in enumerate(analysis.chunks)
            ]
            return analysis.model_copy(
                update={
                    "chunks": chunks,
                    "embedding_status": "ready" if len(vectors) == len(eligible) else "partial",
                }
            )
        except ValueError:
            return analysis

    def close(self):
        with self.guard:
            self.closed = True
            self.stop.set()
        self.executor.shutdown(wait=True, cancel_futures=True)
