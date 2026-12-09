from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from test_saas import PASSWORD, setup_index
from test_saas import saas as saas
from test_semantic_retrieval import chunk, snapshot

from app import database, main
from app.saas import auth, lifecycle, usage
from app.saas.context import principal, runtime
from app.saas.email_delivery import ControlledOutbox
from app.saas.models import AccountActionToken, AuthSession, QuotaCounter, UsageOperation, User
from scripts.prepare_saas_database import run_migration

NEW_PASSWORD = "another controlled strong password 8821"


@pytest.fixture
def life(request, monkeypatch):
    saas_context = request.getfixturevalue("saas")
    cfg = saas_context["cfg"].model_copy(
        update={
            "app_environment": "testing",
            "lifecycle_email_adapter": "test",
            "auth_requests_per_minute": 60,
            "api_requests_per_minute": 1000,
        }
    )
    monkeypatch.setattr(main, "settings", cfg)
    monkeypatch.setattr(database, "get_settings", lambda: cfg)
    outbox = ControlledOutbox(cfg)
    monkeypatch.setattr(main.app.state, "lifecycle_outbox", outbox)
    return {**saas_context, "cfg": cfg, "outbox": outbox}


def action(life, purpose="reset_password", email="user_a@example.invalid"):
    endpoint = "recovery/request" if purpose == "reset_password" else "verification/request"
    response = life["clients"][0].post("/api/auth/" + endpoint, json={"email": email})
    assert response.status_code == 202
    message = life["outbox"].take()[-1]
    assert urlsplit(message.action_url).query == ""
    assert message.action_url.startswith(life["cfg"].app_origin + "/account/")
    return parse_qs(urlsplit(message.action_url).fragment)["token"][0]


def test_unverified_registration_verification_and_no_replay(life):
    a = life["clients"][0]
    response = a.post(
        "/api/auth/register",
        json={"handle": "unverified", "password": PASSWORD, "email": "new@example.invalid"},
    )
    assert response.status_code == 202 and not response.headers.get("set-cookie")
    message = life["outbox"].take()[0]
    token = parse_qs(urlsplit(message.action_url).fragment)["token"][0]
    assert token not in response.text
    c = TestClient(main.app, base_url=life["cfg"].app_origin)
    c.headers["Origin"] = life["cfg"].app_origin
    assert (
        c.post("/api/auth/login", json={"handle": "unverified", "password": PASSWORD}).status_code
        == 200
    )
    c.headers["X-CSRF-Token"] = c.cookies.get("dev-repoguard_csrf")
    assert c.get("/api/analyses").status_code == 403
    assert (
        c.post("/api/analyses", json={"url": "https://github.com/public/repo"}).status_code == 403
    )
    with database.SessionLocal() as s:
        row = s.get(AccountActionToken, auth.digest(token))
        assert row.purpose == "verify_email" and token not in row.token_hash
        assert not list(
            s.scalars(select(UsageOperation).where(UsageOperation.user_id == row.user_id))
        )
    assert c.post("/api/auth/verification/consume", json={"token": token}).status_code == 200
    assert c.post("/api/auth/verification/consume", json={"token": token}).status_code == 400
    assert c.get("/api/auth/me").json()["email_verified"] is True
    assert c.get("/api/analyses").status_code == 200
    c.close()


@pytest.mark.parametrize(
    "fault", ["expired", "invalid", "wrong_purpose", "stale_version", "disabled"]
)
def test_invalid_action_cannot_change_password(life, fault):
    token = action(life)
    with auth.transaction() as s:
        row = s.get(AccountActionToken, auth.digest(token))
        if fault == "expired":
            row.expires_at = auth.now() - timedelta(seconds=1)
        if fault == "wrong_purpose":
            row.purpose = "verify_email"
        if fault == "stale_version":
            row.credential_version += 1
        if fault == "disabled":
            s.get(User, row.user_id).status = "disabled"
    if fault == "invalid":
        token = "x" * 43
    response = life["clients"][0].post(
        "/api/auth/recovery/reset", json={"token": token, "password": NEW_PASSWORD}
    )
    assert response.status_code == 400 and token not in response.text
    with database.SessionLocal() as s:
        assert auth.verify_password(s.get(User, life["users"][0]["id"]).password_hash, PASSWORD)


def test_concurrent_reset_has_one_winner_and_revokes_all_sessions(life):
    token = action(life)

    def reset(_):
        c = TestClient(main.app, base_url=life["cfg"].app_origin)
        try:
            return c.post(
                "/api/auth/recovery/reset",
                headers={"Origin": life["cfg"].app_origin},
                json={"token": token, "password": NEW_PASSWORD},
            ).status_code
        finally:
            c.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(reset, range(2)))
    assert sorted(codes) == [200, 400]
    assert life["clients"][0].get("/api/auth/me").status_code == 401
    assert life["clients"][1].get("/api/auth/me").status_code == 200
    with database.SessionLocal() as s:
        assert not list(
            s.scalars(select(AuthSession).where(AuthSession.user_id == life["users"][0]["id"]))
        )
        assert not list(
            s.scalars(
                select(AccountActionToken).where(
                    AccountActionToken.user_id == life["users"][0]["id"]
                )
            )
        )
    a = life["clients"][0]
    assert (
        a.post("/api/auth/login", json={"handle": "user_a", "password": PASSWORD}).status_code
        == 401
    )
    assert (
        a.post("/api/auth/login", json={"handle": "user_a", "password": NEW_PASSWORD}).status_code
        == 200
    )


def test_enumeration_request_budgets_and_supersession(life):
    a = life["clients"][0]
    known = a.post("/api/auth/recovery/request", json={"email": "user_a@example.invalid"})
    first = life["outbox"].take()[0]
    unknown = a.post("/api/auth/recovery/request", json={"email": "absent@example.invalid"})
    assert known.json() == unknown.json() and known.status_code == unknown.status_code == 202
    assert not life["outbox"].take()
    for _ in range(7):
        response = a.post("/api/auth/recovery/request", json={"email": "user_a@example.invalid"})
        assert response.status_code == 202 and response.json() == known.json()
    assert len(life["outbox"].take()) == 4
    old = parse_qs(urlsplit(first.action_url).fragment)["token"][0]
    assert (
        a.post(
            "/api/auth/recovery/reset", json={"token": old, "password": NEW_PASSWORD}
        ).status_code
        == 400
    )
    with database.SessionLocal() as s:
        assert len(list(s.scalars(select(AccountActionToken)))) == 1
    forged = TestClient(main.app, base_url=life["cfg"].app_origin)
    assert (
        forged.post(
            "/api/auth/recovery/request", json={"email": "user_a@example.invalid"}
        ).status_code
        == 403
    )
    forged.close()


def test_password_change_requires_password_csrf_and_revokes(life):
    a = life["clients"][0]
    assert (
        a.post(
            "/api/auth/account/password",
            json={"password": NEW_PASSWORD, "new_password": NEW_PASSWORD},
        ).status_code
        == 400
    )
    old_csrf = a.headers.pop("X-CSRF-Token")
    assert (
        a.post(
            "/api/auth/account/password", json={"password": PASSWORD, "new_password": NEW_PASSWORD}
        ).status_code
        == 403
    )
    a.headers["X-CSRF-Token"] = old_csrf
    result = a.post(
        "/api/auth/account/password", json={"password": PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert result.status_code == 200
    assert a.get("/api/auth/me").status_code == 401
    assert life["clients"][1].get("/api/auth/me").status_code == 200


def test_legacy_email_enrolment_requires_password_and_does_not_verify(life):
    a = life["clients"][0]
    with auth.transaction() as s:
        u = s.get(User, life["users"][0]["id"])
        u.email_normalized = None
        u.email_verified_at = None
    assert (
        a.post(
            "/api/auth/account/email",
            json={"email": "fresh@example.invalid", "password": NEW_PASSWORD},
        ).status_code
        == 400
    )
    assert (
        a.post(
            "/api/auth/account/email", json={"email": "fresh@example.invalid", "password": PASSWORD}
        ).status_code
        == 202
    )
    assert a.get("/api/auth/me").json()["email_verified"] is False
    assert life["outbox"].take()[0].recipient == "fresh@example.invalid"


def test_account_deletion_cleans_sources_vectors_usage_and_other_user(life, monkeypatch):
    provider, indexer, _ = setup_index(life, monkeypatch)
    a, b = life["clients"]
    try:
        assert a.post("/api/analyses/a/index").status_code == 200
        indexer.future.result(10)
        assert list(indexer.root.glob("*/batch-*.json"))
        assert b.post("/api/analyses/b/index").status_code == 200
        indexer.future.result(10)
        assert (
            a.post(
                "/api/auth/account/delete",
                json={"password": PASSWORD, "confirmation": "DELETE user_b"},
            ).status_code
            == 400
        )
        result = a.post(
            "/api/auth/account/delete", json={"password": PASSWORD, "confirmation": "DELETE user_a"}
        )
        assert result.status_code == 200 and result.json()["state"] == "deleted"
        assert a.get("/api/auth/me").status_code == 401
        assert b.get("/api/analyses/b").status_code == 200
        assert len(list(indexer.root.glob("*/batch-*.json"))) == 1
        assert b.get("/api/analyses/b/index").json()["state"] == "ready"
        with database.SessionLocal() as s:
            assert s.get(User, life["users"][0]["id"]) is None
            assert s.get(database.AnalysisRecord, "a") is None
            rows = list(s.scalars(select(UsageOperation).where(UsageOperation.user_id.is_(None))))
            assert rows and all(
                row.user_id is None and row.work_receipt is None and row.parent_id is None
                for row in rows
            )
            assert list(
                s.scalars(
                    select(UsageOperation).where(UsageOperation.user_id == life["users"][1]["id"])
                )
            )
            assert not list(
                s.scalars(
                    select(QuotaCounter).where(QuotaCounter.scope_key == life["users"][0]["id"])
                )
            )
    finally:
        indexer.close()


def test_deletion_during_indexing_and_restart_cleanup(life, monkeypatch):
    provider, indexer, fixture = setup_index(life, monkeypatch)
    a, b = life["clients"]
    provider.release.clear()
    try:
        assert a.post("/api/analyses/a/index").status_code == 200 and provider.entered.wait(2)
        result = a.post(
            "/api/auth/account/delete", json={"password": PASSWORD, "confirmation": "DELETE user_a"}
        )
        assert result.status_code == 202 and result.json()["state"] == "deletion_pending"
        assert b.get("/api/analyses/b").status_code == 200
        pt, rt = principal.set(life["users"][0]), runtime.set(life["cfg"])
        try:
            with pytest.raises(RuntimeError):
                database.save_analysis(snapshot([chunk()], "late").model_dump(mode="json"))
            with pytest.raises(Exception) as exc:
                usage.admit(life["users"][0], "analysis", "late-operation", life["cfg"])
            assert exc.value.status_code == 403
        finally:
            principal.reset(pt)
            runtime.reset(rt)
        provider.release.set()
        indexer.future.result(10)
        assert lifecycle.cleanup_pending(indexer)["completed"] == 1
        assert lifecycle.cleanup_pending(indexer)["completed"] == 0
        assert not list(indexer.root.glob("*/batch-*.json"))
        with database.SessionLocal() as s:
            assert s.get(User, life["users"][0]["id"]) is None
    finally:
        provider.release.set()
        indexer.close()


def test_0002_populated_upgrade_preserves_parent_links_and_fk(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "v2.db"))
    run_migration(engine, "0002_saas_foundation")
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO users VALUES ('u','existing','hash','active','free','2026-01-01')")
        )
        for ident, parent in [("p", None), ("c", "p")]:
            c.execute(
                text(
                    "INSERT INTO usage_operations(id,user_id,parent_id,kind,idempotency_key_hash,state,policy_version,reserved_units,created_at) VALUES (:id,'u',:parent,'qa',:id,'completed','old',1,'2026-01-01')"
                ),
                {"id": ident, "parent": parent},
            )
        before = c.execute(text("SELECT * FROM usage_operations ORDER BY id")).all()
    run_migration(engine)
    with engine.begin() as c:
        assert c.execute(text("SELECT * FROM usage_operations ORDER BY id")).all() == before
        assert c.execute(text("PRAGMA foreign_key_check")).all() == []
        assert c.execute(text("SELECT email_normalized FROM users")).scalar() is None
        c.execute(text("DELETE FROM users WHERE id='u'"))
        assert (
            c.execute(text("SELECT count(*) FROM usage_operations WHERE user_id IS NULL")).scalar()
            == 2
        )
    engine.dispose()


@pytest.mark.parametrize(
    "email",
    [
        "a..b@example.invalid",
        "bad@localhost",
        "a@-bad.invalid",
        "a b@example.invalid",
        "a@b..invalid",
    ],
)
def test_email_subset_rejects_unsupported_formats(email):
    with pytest.raises(ValueError):
        lifecycle.normalize_email(email)


def test_login_verified_before_reset_cannot_create_a_session_after_reset(life, monkeypatch):
    import threading

    token = action(life)
    verified, release = threading.Event(), threading.Event()
    original = auth.verify_password

    def pause(encoded, password):
        result = original(encoded, password)
        verified.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(auth, "verify_password", pause)

    def login():
        c = TestClient(main.app, base_url=life["cfg"].app_origin)
        try:
            return c.post(
                "/api/auth/login",
                headers={"Origin": life["cfg"].app_origin},
                json={"handle": "user_a", "password": PASSWORD},
            )
        finally:
            c.close()

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(login)
        try:
            assert verified.wait(3)
            assert (
                life["clients"][0]
                .post("/api/auth/recovery/reset", json={"token": token, "password": NEW_PASSWORD})
                .status_code
                == 200
            )
        finally:
            release.set()
        assert future.result(5).status_code == 401
    with database.SessionLocal() as session:
        assert not list(
            session.scalars(
                select(AuthSession).where(AuthSession.user_id == life["users"][0]["id"])
            )
        )


def test_deletion_cancels_active_core_analysis_without_recreation(life, monkeypatch):
    import asyncio
    import threading

    entered, stopped = threading.Event(), threading.Event()

    async def controlled(_):
        entered.set()
        try:
            await asyncio.sleep(30)
            return snapshot([chunk()], "must-not-exist")
        finally:
            stopped.set()

    monkeypatch.setattr(main, "analyze_repository", controlled)
    a, b = life["clients"]
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            lambda: a.post("/api/analyses", json={"url": "https://github.com/public/fixture"})
        )
        assert entered.wait(3)
        response = a.post(
            "/api/auth/account/delete", json={"password": PASSWORD, "confirmation": "DELETE user_a"}
        )
        assert response.status_code in (200, 202)
        assert future.result(5).status_code == 409
        assert stopped.is_set()
    lifecycle.cleanup_pending(main.get_indexer())
    with database.SessionLocal() as session:
        assert session.get(User, life["users"][0]["id"]) is None
        assert session.get(database.AnalysisRecord, "must-not-exist") is None
    assert b.get("/api/analyses/b").status_code == 200


def test_verification_token_concurrent_consumption_one_winner(life):
    with auth.transaction() as session:
        session.get(User, life["users"][0]["id"]).email_verified_at = None
    token = action(life, "verify_email")

    def verify(_):
        c = TestClient(main.app, base_url=life["cfg"].app_origin)
        try:
            return c.post(
                "/api/auth/verification/consume",
                headers={"Origin": life["cfg"].app_origin},
                json={"token": token},
            ).status_code
        finally:
            c.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(verify, range(2)))
    assert sorted(codes) == [200, 400]


def test_tokens_never_appear_in_operational_events_and_send_failure_is_generic(life, monkeypatch):
    import json

    from app.core import observability

    events = []
    monkeypatch.setattr(
        observability.logger, "info", lambda message: events.append(json.loads(message))
    )
    token = action(life)
    result = life["clients"][0].post(
        "/api/auth/recovery/reset", json={"token": token, "password": NEW_PASSWORD}
    )
    assert result.status_code == 200
    assert token not in json.dumps(events) and NEW_PASSWORD not in json.dumps(events)

    def failed(_):
        raise RuntimeError("secret-provider-error")

    monkeypatch.setattr(life["outbox"], "send", failed)
    result = life["clients"][1].post(
        "/api/auth/recovery/request", json={"email": "user_b@example.invalid"}
    )
    assert result.status_code == 202 and "secret-provider-error" not in result.text
    with database.SessionLocal() as session:
        assert not list(
            session.scalars(
                select(AccountActionToken).where(
                    AccountActionToken.user_id == life["users"][1]["id"]
                )
            )
        )


def test_existing_email_cannot_be_enumerated_or_reserved_by_signup(life):
    a = life["clients"][0]
    acknowledgements = []
    for handle, email in [
        ("pending_existing", "user_b@example.invalid"),
        ("pending_fresh", "fresh@example.invalid"),
    ]:
        result = a.post(
            "/api/auth/register", json={"handle": handle, "email": email, "password": PASSWORD}
        )
        acknowledgements.append(result.json())
        c = TestClient(main.app, base_url=life["cfg"].app_origin)
        try:
            logged = c.post(
                "/api/auth/login",
                headers={"Origin": life["cfg"].app_origin},
                json={"handle": handle, "password": PASSWORD},
            )
            assert (
                logged.status_code == 200
                and logged.json()["email"] is None
                and logged.json()["email_verified"] is False
            )
        finally:
            c.close()
    assert acknowledgements[0] == acknowledgements[1]
    messages = life["outbox"].take()
    assert len(messages) == 2
    conflict = parse_qs(urlsplit(messages[0].action_url).fragment)["token"][0]
    assert a.post("/api/auth/verification/consume", json={"token": conflict}).status_code == 400
    assert life["clients"][1].get("/api/auth/me").json()["email"] == "user_b@example.invalid"
    good = parse_qs(urlsplit(messages[1].action_url).fragment)["token"][0]
    assert a.post("/api/auth/verification/consume", json={"token": good}).status_code == 200


def test_lifecycle_migration_failure_rolls_back_sqlite_ddl(tmp_path, monkeypatch):
    from alembic import op
    from sqlalchemy import inspect

    engine = create_engine("sqlite:///" + str(tmp_path / "rollback.db"))
    run_migration(engine, "0002_saas_foundation")
    original = op.execute

    def fail(statement, *args, **kwargs):
        if str(statement) == "DROP TABLE usage_operations":
            raise RuntimeError("controlled migration failure")
        return original(statement, *args, **kwargs)

    monkeypatch.setattr(op, "execute", fail)
    with pytest.raises(RuntimeError, match="controlled migration failure"):
        run_migration(engine)
    with engine.connect() as c:
        assert (
            c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            == "0002_saas_foundation"
        )
        assert "email_normalized" not in [
            column["name"] for column in inspect(c).get_columns("users")
        ]
        assert "_saas_usage_v3" not in inspect(c).get_table_names()
        assert c.execute(text("PRAGMA foreign_key_check")).all() == []
    engine.dispose()


def test_next_application_startup_finishes_durable_account_cleanup(tmp_path, monkeypatch):
    from sqlalchemy.orm import sessionmaker
    from test_saas import MockLocal

    from app.core.config import Settings
    from app.services.semantic_indexing import SemanticIndexer
    from scripts.prepare_saas_database import prepare

    path = tmp_path / "restart.db"
    prepare(path)
    engine = create_engine("sqlite:///" + str(path), connect_args={"check_same_thread": False})
    cfg = Settings(
        _env_file=None,
        deployment_mode="saas",
        app_environment="testing",
        lifecycle_email_adapter="test",
        database_url="sqlite:///" + str(path),
        app_origin="http://127.0.0.1",
        session_secure=False,
        rag_provider="local",
        embedding_provider="local",
        semantic_index_dir=str(tmp_path / "restart-index"),
        openai_api_key=None,
        gemini_api_key=None,
    )
    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(engine, expire_on_commit=False))
    monkeypatch.setattr(database, "get_settings", lambda: cfg)
    monkeypatch.setattr(main, "settings", cfg)
    monkeypatch.setattr(auth, "limiter", auth.RateLimiter())
    monkeypatch.setattr(main.app.state, "semantic_indexer", None, raising=False)
    provider = MockLocal()

    def service():
        if main.app.state.semantic_indexer is None:
            main.app.state.semantic_indexer = SemanticIndexer(
                cfg.semantic_index_dir, lambda: provider
            )
        return main.app.state.semantic_indexer

    monkeypatch.setattr(main, "get_indexer", service)
    with TestClient(main.app, base_url=cfg.app_origin) as client:
        client.headers["Origin"] = cfg.app_origin
        assert (
            client.post(
                "/api/auth/register", json={"handle": "restart_user", "password": PASSWORD}
            ).status_code
            == 202
        )
        with auth.transaction() as s:
            account = s.scalar(select(User).where(User.handle_normalized == "restart_user"))
            account.email_normalized = "restart@example.invalid"
            account.email_verified_at = auth.now()
            ident = account.id
        assert (
            client.post(
                "/api/auth/login", json={"handle": "restart_user", "password": PASSWORD}
            ).status_code
            == 200
        )
        client.headers["X-CSRF-Token"] = client.cookies.get("dev-repoguard_csrf")
        user = client.get("/api/auth/me").json()
        pt, rt = principal.set(user), runtime.set(cfg)
        try:
            database.save_analysis(
                snapshot([chunk(path=f"src/{i}.py") for i in range(12)]).model_dump(mode="json")
            )
        finally:
            principal.reset(pt)
            runtime.reset(rt)
        provider.release.clear()
        try:
            assert client.post(
                "/api/analyses/a/index"
            ).status_code == 200 and provider.entered.wait(2)
            assert (
                client.post(
                    "/api/auth/account/delete",
                    json={"password": PASSWORD, "confirmation": "DELETE restart_user"},
                ).status_code
                == 202
            )
        finally:
            provider.release.set()
    with database.SessionLocal() as s:
        assert s.get(User, ident).deletion_requested_at is not None
    with TestClient(main.app, base_url=cfg.app_origin) as client:
        assert client.get("/api/health").status_code == 200
        with database.SessionLocal() as s:
            assert s.get(User, ident) is None
            assert s.get(database.AnalysisRecord, "a") is None
        assert not list(service().root.glob("*/progress.json"))
        assert not (service().root / "active.json").exists()
    engine.dispose()
