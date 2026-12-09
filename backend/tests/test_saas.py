import hashlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from test_semantic_retrieval import chunk, snapshot

from app import database, main
from app.core.config import Settings
from app.saas import auth, usage
from app.saas.context import principal, runtime
from app.saas.models import AuthSession, User
from scripts.prepare_saas_database import prepare

PASSWORD = "controlled long test password 4829"


@pytest.fixture
def saas(monkeypatch, tmp_path):
    path = tmp_path / "isolated.db"
    prepare(path)
    engine = create_engine("sqlite:///" + str(path), connect_args={"check_same_thread": False})
    cfg = Settings(
        _env_file=None,
        deployment_mode="saas",
        database_url="sqlite:///" + str(path),
        app_origin="http://127.0.0.1",
        session_secure=False,
        rag_provider="local",
        embedding_provider="none",
        openai_api_key=None,
        gemini_api_key=None,
        semantic_index_dir=str(tmp_path / "index"),
    )
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(main, "settings", cfg)
    monkeypatch.setattr(database, "get_settings", lambda: cfg)
    monkeypatch.setattr(auth, "limiter", auth.RateLimiter())
    with TestClient(main.app, base_url=cfg.app_origin) as lifecycle:
        clients = []
        users = []
        for name in ("user_a", "user_b"):
            c = TestClient(main.app, base_url=cfg.app_origin)
            c.headers["Origin"] = cfg.app_origin
            assert (
                c.post(
                    "/api/auth/register", json={"handle": name, "password": PASSWORD}
                ).status_code
                == 202
            )
            response = c.post("/api/auth/login", json={"handle": name, "password": PASSWORD})
            assert response.status_code == 200, response.text
            # Existing resource tests represent verified accounts. Verification itself
            # is exercised through real lifecycle endpoints in test_account_lifecycle.
            with auth.transaction() as s:
                account = s.get(User, response.json()["id"])
                account.email_normalized = name + "@example.invalid"
                account.email_verified_at = auth.now()
            users.append(c.get("/api/auth/me").json())
            c.headers["X-CSRF-Token"] = c.cookies.get("dev-repoguard_csrf")
            clients.append(c)
        for ident, user in zip(("a", "b"), users, strict=True):
            token = principal.set(user)
            config_token = runtime.set(cfg)
            try:
                database.save_analysis(snapshot([chunk()], ident).model_dump(mode="json"))
            finally:
                principal.reset(token)
                runtime.reset(config_token)
        yield {
            "clients": clients,
            "users": users,
            "cfg": cfg,
            "engine": engine,
            "anonymous": lifecycle,
            "path": path,
            "tmp": tmp_path,
        }
        for client in clients:
            client.close()
    engine.dispose()


ROUTES = [
    ("GET", "/api/analyses/b"),
    ("GET", "/api/analyses/b/files"),
    ("GET", "/api/analyses/b/file-content?path=src/run.py"),
    ("GET", "/api/analyses/b/findings"),
    ("GET", "/api/analyses/b/intelligence-report"),
    ("GET", "/api/analyses/b/report.md"),
    ("GET", "/api/analyses/b/report.json"),
    ("GET", "/api/analyses/b/index"),
    ("POST", "/api/analyses/b/index"),
    ("POST", "/api/analyses/b/index/cancel"),
    ("POST", "/api/analyses/b/ask"),
    ("DELETE", "/api/analyses/b"),
]


@pytest.mark.parametrize("method,path", ROUTES)
def test_every_snapshot_boundary_rejects_anonymous_and_other_user(saas, method, path):
    a, b = saas["clients"]
    args = (
        {"json": {"question": "Explain operation implementation"}} if path.endswith("/ask") else {}
    )
    assert saas["anonymous"].request(method, path, **args).status_code == 401
    before = a.get("/api/usage").json()
    response = a.request(method, path, **args)
    assert response.status_code == 404, response.text
    assert a.get("/api/usage").json() == before
    if method == "GET":
        assert b.get(path).status_code == 200


def test_registration_is_generic_hashing_and_rotation_revocation(saas):
    a = saas["clients"][0]
    same = a.post("/api/auth/register", json={"handle": "user_a", "password": PASSWORD})
    new = a.post("/api/auth/register", json={"handle": "another_user", "password": PASSWORD})
    assert same.status_code == new.status_code == 202 and same.json() == new.json()
    assert not same.headers.get("set-cookie")
    with database.SessionLocal() as session:
        user = session.get(User, saas["users"][0]["id"])
        assert user.password_hash.startswith("$argon2id$") and PASSWORD not in user.password_hash
        assert all(len(s.token_hash) == 64 for s in session.scalars(select(AuthSession)))
    old = a.cookies.get("dev-repoguard_session")
    response = a.post("/api/auth/login", json={"handle": "user_a", "password": PASSWORD})
    assert response.status_code == 200
    assert a.cookies.get("dev-repoguard_session") != old
    with database.SessionLocal() as session:
        assert session.get(AuthSession, auth.digest(old)) is None
    a.headers["X-CSRF-Token"] = a.cookies.get("dev-repoguard_csrf")
    assert a.post("/api/auth/logout").status_code == 200
    assert a.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("expiry", ["absolute", "idle"])
def test_server_session_expiration(saas, expiry):
    a = saas["clients"][0]
    with auth.transaction() as session:
        record = session.get(AuthSession, auth.digest(a.cookies.get("dev-repoguard_session")))
        if expiry == "absolute":
            record.expires_at = auth.now() - timedelta(seconds=1)
        else:
            record.last_seen_at = auth.now() - timedelta(hours=2)
    assert a.get("/api/analyses").status_code == 401


def test_csrf_origin_validation_no_secret_echo_and_generic_login(saas):
    a = saas["clients"][0]
    assert a.post("/api/analyses/a/index", headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert a.post("/api/auth/logout", headers={"Origin": "https://evil.invalid"}).status_code == 403
    wrong = a.post(
        "/api/auth/login", json={"handle": "user_a", "password": "incorrect long password"}
    )
    unknown = a.post(
        "/api/auth/login", json={"handle": "unknown_user", "password": "incorrect long password"}
    )
    assert wrong.status_code == unknown.status_code == 401 and wrong.json() == unknown.json()
    invalid = a.post("/api/auth/login", json={"handle": "user_a", "password": "private-secret"})
    assert invalid.status_code == 422 and "private-secret" not in invalid.text
    assert a.get("/api/auth/me").headers["cache-control"] == "no-store"


def test_user_history_create_binding_qa_and_idempotency(saas, monkeypatch):
    a, b = saas["clients"]
    assert [x["id"] for x in a.get("/api/analyses").json()] == ["a"]
    assert [x["id"] for x in b.get("/api/analyses").json()] == ["b"]

    async def analyze(_):
        return snapshot([chunk()], "new")

    monkeypatch.setattr(main, "analyze_repository", analyze)
    response = a.post(
        "/api/analyses",
        headers={"Idempotency-Key": "create-retry-key"},
        json={"url": "https://github.com/public/fixture", "user_id": saas["users"][1]["id"]},
    )
    assert response.status_code == 201, response.text
    assert b.get("/api/analyses/new").status_code == 404
    assert (
        a.post(
            "/api/analyses",
            headers={"Idempotency-Key": "create-retry-key"},
            json={"url": "https://github.com/public/fixture"},
        ).status_code
        == 409
    )
    answer = a.post("/api/analyses/a/ask", json={"question": "Explain operation implementation"})
    assert answer.status_code == 200 and answer.json()["generation_mode"] == "local"
    ledger = a.get("/api/usage").json()
    assert any(o["kind"] == "analysis" and o["state"] == "completed" for o in ledger["operations"])
    assert all(o["input_tokens"] is None for o in ledger["operations"])
    assert "operation():" not in json.dumps(ledger) and "Explain operation" not in json.dumps(
        ledger
    )


def test_atomic_quota_concurrency_and_duplicate_settlement(saas):
    user = saas["users"][0]
    cfg = saas["cfg"]
    barrier = threading.Barrier(6)

    def attempt(i):
        barrier.wait()
        try:
            return usage.admit(user, "generation", f"quota-{i}", cfg)
        except HTTPException as e:
            return e.status_code

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(attempt, range(6)))
    accepted = [r for r in results if isinstance(r, str)]
    assert len(accepted) == 5 and results.count(429) == 1
    for op in accepted:
        assert usage.finish(op, "failed")
        assert not usage.finish(op, "completed")
    overview = usage.overview(user, cfg)
    counter = next(
        c for c in overview["counters"] if c["metric"] == "generation_attempts_per_utc_day"
    )
    assert counter["used"] == 5 and counter["reserved"] == 0


def test_resource_admission_failure_and_slot_release(saas):
    user = saas["users"][0]
    cfg = saas["cfg"]
    op = usage.admit(user, "analysis", "first-resource", cfg)
    with pytest.raises(HTTPException) as error:
        usage.admit(user, "analysis", "second-resource", cfg)
    assert error.value.status_code == 429
    usage.finish(op, "failed")
    second = usage.admit(user, "analysis", "second-resource", cfg)
    assert second
    usage.finish(second)


def test_deletion_is_owned_purges_source_and_keeps_other_user(saas):
    a, b = saas["clients"]
    assert b.delete("/api/analyses/a").status_code == 404
    assert a.delete("/api/analyses/a").json()["state"] == "deleted"
    assert a.get("/api/analyses/a/report.json").status_code == 404
    assert b.get("/api/analyses/b").status_code == 200
    with saas["engine"].connect() as c:
        assert c.execute(text("SELECT payload FROM analysis_runs WHERE id='a'")).first() is None


def test_configuration_fails_closed_and_original_db_is_rejected(tmp_path):
    with pytest.raises(RuntimeError):
        auth.validate_config(Settings(_env_file=None, app_environment="production"))
    with pytest.raises(RuntimeError):
        auth.validate_config(
            Settings(
                _env_file=None,
                deployment_mode="saas",
                database_url="sqlite:///./repoguard.db",
                app_origin="https://example.invalid",
            )
        )
    with pytest.raises(RuntimeError):
        auth.validate_config(
            Settings(
                _env_file=None,
                deployment_mode="saas",
                app_environment="production",
                database_url="sqlite:///new.db",
                app_origin="https://example.invalid",
                session_secure=False,
            )
        )


def test_legacy_copy_upgrade_preserves_eight_payloads(tmp_path):
    source = Path(__file__).resolve().parents[1] / "repoguard.db"
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    target = tmp_path / "copy.db"
    prepare(target, source)
    engine = create_engine("sqlite:///" + str(target))
    try:
        with engine.connect() as c:
            assert (
                c.execute(
                    text("SELECT COUNT(*) FROM analysis_runs WHERE user_id IS NULL")
                ).scalar_one()
                == 8
            )
            assert (
                c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
                == "0003_account_lifecycle"
            )
        assert hashlib.sha256(source.read_bytes()).hexdigest() == before
    finally:
        engine.dispose()


def test_unassigned_legacy_is_not_visible_to_saas_users(saas):
    with saas["engine"].begin() as c:
        c.execute(
            text(
                "INSERT INTO analysis_runs (id,owner,name,commit_sha,status,analyzed_at,payload) SELECT 'legacy',owner,name,commit_sha,status,analyzed_at,payload FROM analysis_runs WHERE id='a'"
            )
        )
    for client in saas["clients"]:
        assert client.get("/api/analyses/legacy").status_code == 404
        assert "legacy" not in [r["id"] for r in client.get("/api/analyses").json()]


def test_auth_throttling_and_hash_capacity_are_bounded(saas, monkeypatch):
    cfg = saas["cfg"].model_copy(update={"auth_requests_per_minute": 1})
    monkeypatch.setattr(main, "settings", cfg)
    monkeypatch.setattr(auth, "limiter", auth.RateLimiter())
    a = saas["clients"][0]
    assert (
        a.post("/api/auth/login", json={"handle": "wrong_user", "password": PASSWORD}).status_code
        == 401
    )
    assert (
        a.post("/api/auth/login", json={"handle": "wrong_user", "password": PASSWORD}).status_code
        == 429
    )
    assert auth.HASH_SLOTS.acquire(False) and auth.HASH_SLOTS.acquire(False)
    try:
        with pytest.raises(HTTPException) as error:
            auth.hash_password(PASSWORD)
        assert error.value.status_code == 429
    finally:
        auth.HASH_SLOTS.release()
        auth.HASH_SLOTS.release()


def test_global_capacity_rejection_rolls_back_all_user_reservations(saas):
    rules = usage.policy(saas["cfg"])
    rules["global"]["active_qa"] = 1
    path = saas["tmp"] / "limits.json"
    path.write_text(json.dumps(rules))
    cfg = saas["cfg"].model_copy(update={"plan_entitlements_file": str(path)})
    op = usage.admit(saas["users"][0], "qa", "capacity-first", cfg)
    with pytest.raises(HTTPException) as error:
        usage.admit(saas["users"][1], "qa", "capacity-other", cfg)
    assert error.value.status_code == 503
    assert not usage.overview(saas["users"][1], cfg)["counters"]
    usage.finish(op)


class MockLocal:
    from app.services.local_embeddings import IDENTITY as embedding_model

    dimensions = 384

    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.count = 0

    def encode_documents(self, texts):
        self.count += len(texts)
        self.entered.set()
        assert self.release.wait(5)
        return [[1.0] + [0.0] * 383 for _ in texts]


def setup_index(saas, monkeypatch):
    from app.services.semantic_indexing import SemanticIndexer

    fixture = snapshot([chunk(path=f"src/{i}.py") for i in range(12)], "a")
    with saas["engine"].begin() as c:
        c.execute(
            text("UPDATE analysis_runs SET payload=:payload WHERE id='a'"),
            {"payload": fixture.model_dump_json()},
        )
    provider = MockLocal()
    service = SemanticIndexer(saas["tmp"] / "controlled-index", lambda: provider)
    monkeypatch.setattr(main, "get_indexer", lambda: service)
    return provider, service, fixture


def test_index_quota_resume_cancel_cross_user_and_repair(saas, monkeypatch):
    provider, service, fixture = setup_index(saas, monkeypatch)
    a, b = saas["clients"]
    provider.release.clear()
    try:
        assert a.post("/api/analyses/a/index").status_code == 200
        assert provider.entered.wait(2)
        assert b.post("/api/analyses/b/index").status_code == 503
        assert b.post("/api/analyses/a/index/cancel").status_code == 404
        assert a.post("/api/analyses/a/index/cancel").status_code == 200
        provider.release.set()
        service.future.result(10)
        assert a.get("/api/analyses/a/index").json()["completed"] == 4
        assert a.post("/api/analyses/a/index").status_code == 200
        service.future.result(10)
        assert provider.count == 12
        counters = a.get("/api/usage").json()["counters"]
        assert (
            next(c for c in counters if c["metric"] == "embedding_new_chunks_per_utc_day")["used"]
            == 12
        )
        assert a.post("/api/analyses/a/index").json()["state"] == "ready"
        assert provider.count == 12
        # A corrupt vector is missing data; repair is not a second charge for that chunk.
        file = next(service.root.glob("*/batch-*.json"))
        rows = json.loads(file.read_text())
        rows[0]["vector"] = [0.0] * 384
        file.write_text(json.dumps(rows))
        assert a.post("/api/analyses/a/index").status_code == 200
        service.future.result(10)
        counters = a.get("/api/usage").json()["counters"]
        assert (
            next(c for c in counters if c["metric"] == "embedding_new_chunks_per_utc_day")["used"]
            == 12
        )
    finally:
        provider.release.set()
        service.close()


def test_index_receipt_crash_reconciles_once(saas, monkeypatch):
    from app.saas.indexing import Hooks

    provider, service, fixture = setup_index(saas, monkeypatch)
    monkeypatch.setattr(
        Hooks, "after", lambda *args: None
    )  # Simulate process loss after durable file, before SQL settlement.
    try:
        assert saas["clients"][0].post("/api/analyses/a/index").status_code == 200
        service.future.result(10)
        usage.recover_operations(service.root)
        usage.recover_operations(service.root)
        counter = next(
            c
            for c in usage.overview(saas["users"][0], saas["cfg"])["counters"]
            if c["metric"] == "embedding_new_chunks_per_utc_day"
        )
        assert counter["used"] == 12 and counter["reserved"] == 0
    finally:
        service.close()


def test_deletion_waits_for_inflight_batch_and_does_not_recreate_files(saas, monkeypatch):
    provider, service, fixture = setup_index(saas, monkeypatch)
    provider.release.clear()
    a = saas["clients"][0]
    try:
        a.post("/api/analyses/a/index")
        assert provider.entered.wait(2)
        response = a.delete("/api/analyses/a")
        assert response.status_code == 202 and response.json()["state"] == "deletion_pending"
        assert a.get("/api/analyses/a").status_code == 404
        provider.release.set()
        service.future.result(10)
        assert a.delete("/api/analyses/a").json()["state"] == "deleted"
        assert not list(service.root.glob("*/batch-*.json"))
        assert saas["clients"][1].get("/api/analyses/b").status_code == 200
    finally:
        provider.release.set()
        service.close()


def test_actual_generation_metadata_and_fallback_are_separate(saas, monkeypatch):
    import anyio

    from app.saas.context import operation
    from app.services import rag
    from app.services.rag import GeneratedText

    class Good:
        model = "mock-model"

        async def generate(self, system, user):
            return GeneratedText('{"answer":"operation returns 1.","citations":[1]}', 42, 11)

    class Bad(Good):
        async def generate(self, system, user):
            raise rag.ProviderTimeout("safe failure")

    cfg = saas["cfg"].model_copy(update={"external_ai_enabled": True, "rag_provider": "gemini"})
    user = saas["users"][0]
    for index, provider in enumerate((Good(), Bad())):
        op = usage.admit(user, "qa", f"metadata-{index}", cfg, analysis_id="a")
        token = operation.set((user, cfg, op))
        try:
            answer = anyio.run(
                lambda selected=provider: rag.answer_question(
                    snapshot([chunk()], "a"),
                    "Explain operation implementation",
                    provider=selected,
                    settings=cfg,
                )
            )
            usage.finish(op, **usage.qa_metadata(op, answer))
        finally:
            operation.reset(token)
    ledger = usage.overview(user, cfg)["operations"]
    qa = [o for o in ledger if o["kind"] == "qa"]
    assert any(o["input_tokens"] == 42 and o["output_tokens"] == 11 for o in qa)
    assert any(o["actual_provider"] == "local" and o["fallback_used"] for o in qa)


def test_native_timeout_does_not_free_running_capacity():
    import asyncio

    from app.saas.bounded import close_native, run_native
    from app.services.rag import ProviderError

    entered = [threading.Event(), threading.Event()]
    release = threading.Event()

    def slow(index):
        entered[index].set()
        release.wait(5)

    async def exercise():
        tasks = [asyncio.create_task(run_native(slow, i)) for i in range(2)]
        try:
            for _ in range(100):
                if all(e.is_set() for e in entered):
                    break
                await asyncio.sleep(0.01)
            assert all(e.is_set() for e in entered)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            with pytest.raises(ProviderError):
                await run_native(lambda: 1)
        finally:
            release.set()
            await asyncio.to_thread(close_native)

    asyncio.run(exercise())


def test_production_cookie_flags_and_session_replay(saas, monkeypatch):
    cfg = saas["cfg"].model_copy(update={"app_origin": "https://127.0.0.1", "session_secure": True})
    monkeypatch.setattr(main, "settings", cfg)
    client = TestClient(main.app, base_url=cfg.app_origin)
    client.headers["Origin"] = cfg.app_origin
    response = client.post("/api/auth/login", json={"handle": "user_a", "password": PASSWORD})
    assert response.status_code == 200
    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(c for c in cookies if c.startswith("__Host-repoguard_session="))
    assert (
        "HttpOnly" in session_cookie
        and "Secure" in session_cookie
        and "SameSite=lax" in session_cookie
        and "Path=/" in session_cookie
        and "Domain=" not in session_cookie
    )
    token = client.cookies.get("__Host-repoguard_session")
    client.headers["X-CSRF-Token"] = client.cookies.get("__Host-repoguard_csrf")
    assert client.post("/api/auth/logout").status_code == 200
    client.cookies.set("__Host-repoguard_session", token)
    assert client.get("/api/auth/me").status_code == 401
    client.close()


def test_disabled_accounts_and_local_mode_cannot_expose_account_store(saas):
    with auth.transaction() as session:
        session.get(User, saas["users"][0]["id"]).status = "disabled"
    assert saas["clients"][0].get("/api/analyses").status_code == 401
    with pytest.raises(RuntimeError):
        auth.check_local_store()


def test_analysis_timeout_keeps_slot_until_actual_completion(saas, monkeypatch):
    import asyncio
    import time

    entered = threading.Event()
    release = threading.Event()

    async def slow(_):
        entered.set()
        await asyncio.to_thread(release.wait, 5)
        return snapshot([chunk()], "late")

    monkeypatch.setattr(
        main, "settings", saas["cfg"].model_copy(update={"analysis_deadline_seconds": 1})
    )
    monkeypatch.setattr(main, "analyze_repository", slow)
    a = saas["clients"][0]
    try:
        response = a.post("/api/analyses", json={"url": "https://github.com/public/fixture"})
        assert entered.is_set() and response.status_code == 504
        assert (
            a.post("/api/analyses", json={"url": "https://github.com/public/fixture"}).status_code
            == 429
        )
        release.set()
        for _ in range(100):
            ledger = usage.overview(saas["users"][0], saas["cfg"])
            if any(
                o["kind"] == "analysis" and o["state"] == "completed" for o in ledger["operations"]
            ):
                break
            time.sleep(0.02)
        assert any(
            o["kind"] == "analysis" and o["state"] == "completed" for o in ledger["operations"]
        )
        assert a.get("/api/analyses/late").status_code == 200
    finally:
        release.set()


def test_source_payload_hashes_unchanged_by_legacy_copy_upgrade(tmp_path):
    import sqlite3

    source = Path(__file__).resolve().parents[1] / "repoguard.db"
    target = tmp_path / "legacy-copy.db"

    def hashes(path):
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as c:
            return {
                r[0]: hashlib.sha256(r[1].encode()).hexdigest()
                for r in c.execute("SELECT id,payload FROM analysis_runs")
            }

    original = hashes(source)
    prepare(target, source)
    assert hashes(target) == original and len(original) == 8


def test_late_provider_tokens_do_not_double_charge_or_change_local_answer_provider(saas):
    from app.saas.context import generation_receipt

    user, cfg = saas["users"][0], saas["cfg"]
    parent = usage.admit(user, "qa", "late-token-parent", cfg, analysis_id="a")
    child = usage.admit(user, "generation", "late-token-child", cfg, parent_id=parent)
    usage.finish(child, "outcome_unknown", attempted_provider="gemini")
    usage.finish(parent, actual_provider="local", attempted_provider="gemini", fallback_used=True)
    token = generation_receipt.set(child)
    try:
        usage.record_provider_metadata("gemini", 123, 45)
        usage.record_provider_metadata("gemini", 123, 45)
    finally:
        generation_receipt.reset(token)
    ledger = usage.overview(user, cfg)
    row = next(o for o in ledger["operations"] if o["id"] == parent)
    assert (
        row["actual_provider"] == "local"
        and row["input_tokens"] == 123
        and row["output_tokens"] == 45
    )
    counter = next(
        c for c in ledger["counters"] if c["metric"] == "generation_attempts_per_utc_day"
    )
    assert counter["used"] == 1 and counter["reserved"] == 0


def test_schema_drift_is_not_blindly_stamped(tmp_path):
    from sqlalchemy import inspect

    source = tmp_path / "drift.db"
    engine = create_engine("sqlite:///" + str(source))
    with engine.begin() as c:
        c.execute(text("CREATE TABLE analysis_runs (id TEXT PRIMARY KEY, payload TEXT)"))
    engine.dispose()
    target = tmp_path / "copy.db"
    with pytest.raises(ValueError, match="schema drift"):
        prepare(target, source)
    engine = create_engine("sqlite:///" + str(target))
    try:
        assert "alembic_version" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_index_owner_metadata_mismatch_is_not_used(saas, monkeypatch):
    provider, service, fixture = setup_index(saas, monkeypatch)
    a = saas["clients"][0]
    try:
        assert a.post("/api/analyses/a/index").status_code == 200
        service.future.result(10)
        file = next(service.root.glob("*/progress.json"))
        meta = json.loads(file.read_text())
        meta["user_id"] = saas["users"][1]["id"]
        file.write_text(json.dumps(meta))
        state = a.get("/api/analyses/a/index").json()
        assert state["state"] == "failed" and state["completed"] == 0
        assert saas["users"][1]["id"] not in json.dumps(state)
    finally:
        service.close()


def test_migrated_sqlite_enforces_account_foreign_keys(saas):
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        with auth.transaction() as session:
            session.add(
                AuthSession(
                    token_hash="f" * 64,
                    user_id="missing",
                    csrf_hash="e" * 64,
                    created_at=auth.now(),
                    last_seen_at=auth.now(),
                    expires_at=auth.now() + timedelta(hours=1),
                )
            )


def test_disabled_account_session_does_not_resurrect_on_reactivation(saas):
    user = saas["users"][0]
    with auth.transaction() as session:
        session.get(User, user["id"]).status = "disabled"
    assert saas["clients"][0].get("/api/auth/me").status_code == 401
    with auth.transaction() as session:
        session.get(User, user["id"]).status = "active"
    assert saas["clients"][0].get("/api/auth/me").status_code == 401


def test_saas_ingestion_does_not_inherit_private_github_token(monkeypatch):
    import anyio
    import httpx

    from app.services import analyzer

    requests = []

    def response(request):
        requests.append(request)
        return httpx.Response(200, json={"private": True})

    monkeypatch.setattr(analyzer, "PinnedGitHubTransport", lambda _: httpx.MockTransport(response))
    cfg = Settings(_env_file=None, deployment_mode="saas", github_token="controlled-test-token")
    monkeypatch.setattr(analyzer, "get_settings", lambda: cfg)
    with pytest.raises(analyzer.AnalysisError, match="Only public"):
        anyio.run(analyzer.analyze_repository, "https://github.com/public/fixture")
    assert len(requests) == 1 and "authorization" not in requests[0].headers


def test_saas_offline_demo_is_local_without_an_owned_database_row(saas, monkeypatch):
    from app.services.offline_demo import DEMO_ID

    monkeypatch.setattr(
        main, "settings", saas["cfg"].model_copy(update={"offline_demo_enabled": True})
    )
    a = saas["clients"][0]
    response = a.post(
        f"/api/analyses/{DEMO_ID}/ask", json={"question": "What does this repository do?"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["generation_mode"] == "local"
    assert a.post(f"/api/analyses/{DEMO_ID}/index").status_code == 400


def test_indexing_quota_failure_has_clear_status_without_encoding(saas, monkeypatch):
    provider, service, _ = setup_index(saas, monkeypatch)
    rules = usage.policy(saas["cfg"])
    rules["plans"]["free"]["embedding_new_chunks_per_utc_day"] = 0
    path = saas["tmp"] / "zero-index-limit.json"
    path.write_text(json.dumps(rules))
    monkeypatch.setattr(
        main, "settings", saas["cfg"].model_copy(update={"plan_entitlements_file": str(path)})
    )
    try:
        assert saas["clients"][0].post("/api/analyses/a/index").status_code == 200
        service.future.result(10)
        state = saas["clients"][0].get("/api/analyses/a/index").json()
        assert state["state"] == "failed" and "usage" in state["message"]
        assert provider.count == 0 and state["completed"] == 0
    finally:
        service.close()
