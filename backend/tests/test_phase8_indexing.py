import json
import threading

import pytest
from test_semantic_retrieval import chunk, snapshot

from app.services.semantic_indexing import IndexBusy, SemanticIndexer


class Provider:
    embedding_model = "unit@revision"
    dimensions = 2

    def __init__(self):
        self.calls = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.fail = False

    def encode_documents(self, texts):
        self.calls.extend(texts)
        self.entered.set()
        assert self.release.wait(5)
        if self.fail:
            raise ValueError("secret must never appear")
        return [[1.0, 0.0] for _ in texts]


def analysis(n=12, ident="a"):
    return snapshot([chunk(path=f"src/{i}.py") for i in range(n)], ident)


def wait(indexer):
    indexer.future.result(timeout=10)


def test_resume_persistence_cancel_duplicate_and_snapshot_isolation(tmp_path):
    p = Provider()
    p.release.clear()
    a = analysis()
    service = SemanticIndexer(tmp_path, lambda: p)
    try:
        service.start(a)
        assert p.entered.wait(2)
        assert service.status(a)["completed"] == 0
        service.start(a)  # idempotent same job; no second worker
        with pytest.raises(IndexBusy):
            service.start(analysis(4, "b"))
        other = SemanticIndexer(tmp_path, lambda: p)
        try:
            assert other.status(a)["state"] == "indexing"
            with pytest.raises(IndexBusy):
                other.start(analysis(4, "b"))
        finally:
            other.close()
        assert service.cancel(a)["cancel_requested"]
        p.release.set()
        wait(service)
        status = service.status(a)
        assert status["state"] == "cancelled" and status["completed"] == 4
        assert sum(c.embedding is not None for c in service.overlay(a).chunks) == 4
        assert service.status(analysis(12, "b"))["completed"] == 0
        assert all(c.embedding is None for c in a.chunks)
    finally:
        p.release.set()
        service.close()
    restarted = SemanticIndexer(tmp_path, lambda: p)
    try:
        restarted.start(a)
        wait(restarted)
        assert restarted.status(a)["state"] == "ready"
        assert len(p.calls) == 12
        restarted.start(a)
        assert len(p.calls) == 12
        assert restarted.status(a)["completed"] == 12
    finally:
        restarted.close()


def test_failure_retains_batches_and_sanitizes_errors(tmp_path):
    p = Provider()
    original = p.encode_documents

    def encode(texts):
        if p.calls:
            p.fail = True
        return original(texts)

    p.encode_documents = encode
    s = SemanticIndexer(tmp_path, lambda: p)
    try:
        s.start(analysis())
        wait(s)
        assert s.status(analysis())["state"] == "failed"
        assert s.status(analysis())["completed"] == 4
        assert "secret" not in json.dumps(s.status(analysis()))
    finally:
        s.close()


def test_metadata_mismatch_and_corrupt_vectors_rejected(tmp_path):
    p = Provider()
    s = SemanticIndexer(tmp_path, lambda: p)
    a = analysis(4)
    try:
        s.start(a)
        wait(s)
        p.dimensions = 3
        assert s.status(a)["state"] == "failed"
        with pytest.raises(ValueError, match="mismatch"):
            s.start(a)
        assert s.overlay(a) is a
        p.dimensions = 2
        a.chunks[0].text = "changed snapshot evidence"
        assert s.status(a)["state"] == "failed"
    finally:
        s.close()


def test_shutdown_finishes_batch_and_restart_detects_interruption(tmp_path):
    p = Provider()
    p.release.clear()
    s = SemanticIndexer(tmp_path, lambda: p)
    a = analysis()
    s.start(a)
    assert p.entered.wait(2)
    closer = threading.Thread(target=s.close)
    closer.start()
    assert s.stop.wait(2)
    p.release.set()
    closer.join(5)
    assert not closer.is_alive()
    assert s.status(a)["completed"] == 4
    with pytest.raises(IndexBusy):
        s.start(a)
    progress = next(tmp_path.glob("*/progress.json"))
    data = json.loads(progress.read_text())
    data["state"] = "indexing"
    progress.write_text(json.dumps(data))  # simulate process death after durable batch
    restarted = SemanticIndexer(tmp_path, lambda: p)
    try:
        assert restarted.status(a)["state"] == "partially_indexed"
        restarted.start(a)
        wait(restarted)
        assert len(p.calls) == 12
    finally:
        restarted.close()


def test_unconfigured_index_and_ineligible_source(tmp_path):
    s = SemanticIndexer(tmp_path, lambda: None)
    try:
        assert not s.status(analysis())["configured"]
        with pytest.raises(ValueError):
            s.start(analysis())
    finally:
        s.close()
    s = SemanticIndexer(tmp_path, Provider)
    try:
        a = analysis(1)
        a.files[0].line_count = 0
        assert s.status(a)["eligible"] == 0
        with pytest.raises(ValueError):
            s.start(a)
    finally:
        s.close()


def test_index_api_and_qa_lexical_fallback_keep_analysis_immutable(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app import main
    from app.core.config import Settings
    from app.services import rag

    a = analysis(8)
    p = Provider()
    p.release.clear()
    service = SemanticIndexer(tmp_path, lambda: p)
    monkeypatch.setattr(main, "_load_or_404", lambda _: a)
    monkeypatch.setattr(main, "get_indexer", lambda: service)
    monkeypatch.setattr(
        main, "settings", Settings(_env_file=None, rag_provider="local", embedding_provider="local")
    )
    # No model query request: empty vector coverage must remain lexical.
    monkeypatch.setattr(
        rag,
        "get_settings",
        lambda: Settings(_env_file=None, rag_provider="local", embedding_provider="none"),
    )
    try:
        with TestClient(main.app) as client:
            assert client.get("/api/analyses/a/index").json()["state"] == "not_indexed"
            assert client.post("/api/analyses/a/index").status_code == 200
            assert p.entered.wait(2)
            answer = client.post(
                "/api/analyses/a/ask", json={"question": "Explain operation implementation"}
            )
            assert answer.status_code == 200
            assert answer.json()["retrieval_mode"] == "lexical"
            assert "0/8" in answer.json()["provider_message"]
            assert client.post("/api/analyses/a/index/cancel").json()["cancel_requested"]
            p.release.set()
            wait(service)
            assert client.get("/api/analyses/a/index").json()["completed"] == 4
            assert all(c.embedding is None for c in a.chunks)
    finally:
        p.release.set()
        service.close()


def test_corrupt_batch_is_missing_work_and_new_revision_is_isolated(tmp_path):
    p = Provider()
    s = SemanticIndexer(tmp_path, lambda: p)
    a = analysis(4)
    try:
        s.start(a)
        wait(s)
        batch = next(s.root.glob("*/batch-*.json"))
        rows = json.loads(batch.read_text())
        rows[0]["vector"] = [float("nan"), 0]
        batch.write_text(json.dumps(rows))
        assert s.status(a)["completed"] == 3
        # A previously ready status must reflect actual validated coverage.
        assert s.status(a)["state"] != "ready"
        s.start(a)
        wait(s)
        assert len(p.calls) == 5
        p.embedding_model = "unit@newrevision"
        assert s.status(a)["completed"] == 0
    finally:
        s.close()


def test_process_death_releases_lease_and_resumes_durable_batches(tmp_path):
    import subprocess
    import sys
    import time
    from pathlib import Path

    script = """
import sys, time
from pathlib import Path
sys.path.insert(0, 'tests')
from test_phase8_indexing import Provider, analysis
from app.services.semantic_indexing import SemanticIndexer
class Interrupt(Provider):
    def encode_documents(self, texts):
        if self.calls:
            (Path(sys.argv[1]) / 'inflight').touch()
            time.sleep(60)
        return super().encode_documents(texts)
p = Interrupt()
s = SemanticIndexer(sys.argv[1], lambda:p)
s.start(analysis())
s.future.result()
"""
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(tmp_path)],
        cwd=Path(__file__).resolve().parents[1],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    p = Provider()
    service = SemanticIndexer(tmp_path, lambda: p)
    try:
        deadline = time.monotonic() + 10
        while not (tmp_path / "inflight").exists() and time.monotonic() < deadline:
            assert process.poll() is None
            time.sleep(0.02)
        assert (tmp_path / "inflight").exists()
        assert service.status(analysis())["completed"] == 4
        assert service.start(analysis())["state"] == "indexing"
        with pytest.raises(IndexBusy):
            service.start(analysis(4, "b"))
        process.terminate()
        process.wait(5)
        assert service.status(analysis())["state"] == "partially_indexed"
        service.start(analysis())
        wait(service)
        assert service.status(analysis())["completed"] == 12
        assert len(p.calls) == 8
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(5)
        process.stderr.close()
        service.close()
