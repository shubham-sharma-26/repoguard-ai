import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, select
from test_saas import saas as saas

from app import cloud, cloud_start, database, main
from app.core.config import Settings
from app.saas import auth, usage
from app.saas.context import principal, runtime
from app.saas.models import User
from app.spa import install_spa


def cloud_settings(tmp_path, **changes):
    (tmp_path / "index.html").write_text("<html>compiled app</html>")
    return Settings(
        _env_file=None,
        **{
            "deployment_profile": "render_free",
            "deployment_mode": "saas",
            "app_environment": "production",
            "database_url": "postgresql+psycopg://user:password@ep-beta.region.aws.neon.tech/beta?sslmode=verify-full",
            "app_origin": "https://beta.example.invalid",
            "cors_origins": "https://beta.example.invalid",
            "lifecycle_email_adapter": "brevo",
            "brevo_api_key": "test-key",
            "email_from": "sender@example.invalid",
            "rag_provider": "local",
            "embedding_provider": "none",
            "openai_api_key": None,
            "gemini_api_key": None,
            "frontend_dist_dir": str(tmp_path),
            "semantic_index_dir": str(tmp_path / "runtime"),
            "max_files": 150,
            "max_file_bytes": 64_000,
            "max_total_bytes": 1_000_000,
            "max_archive_bytes": 4_000_000,
            **changes,
        },
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"deployment_mode": "local"},
        {"app_environment": "development"},
        {"lifecycle_email_adapter": "disabled"},
        {"lifecycle_email_adapter": "test"},
        {"lifecycle_email_adapter": "smtp"},
        {"database_url": None},
        {"database_url": "sqlite:///new.db"},
        {
            "database_url": "postgresql+psycopg://user:password@ep-beta.neon.tech/beta?sslmode=require"
        },
        {
            "database_url": "postgresql+psycopg://user:password@ep-beta-pooler.neon.tech/beta?sslmode=verify-full"
        },
        {
            "database_url": "postgresql+psycopg://user:password@ep-beta.neon.tech/beta?sslmode=verify-full&host=evil.invalid"
        },
        {
            "database_url": "postgresql+psycopg://user:password@evil.invalid/beta?sslmode=verify-full"
        },
        {"embedding_provider": "local"},
        {"external_ai_enabled": True},
        {"rag_provider": "auto"},
        {"session_secure": False},
        {"offline_demo_enabled": True},
        {"cors_origins": "*"},
        {"max_files": 151},
        {"max_archive_bytes": 4_000_001},
        {"gemini_api_key": "not-allowed"},
        {"beta_registration_enabled": True},
        {"beta_allowed_emails": "invalid"},
    ],
)
def test_unsafe_cloud_profiles_are_rejected(tmp_path, changes):
    with pytest.raises(RuntimeError):
        auth.validate_config(cloud_settings(tmp_path, **changes))


def test_cloud_configuration_and_tls_pooling(tmp_path, monkeypatch):
    cfg = cloud_settings(tmp_path)
    auth.validate_config(cfg)
    captured = {}
    monkeypatch.setattr(database, "get_settings", lambda: cfg)
    monkeypatch.setattr(database, "create_engine", lambda url, **kw: captured.update(kw))
    database._make_engine()
    assert captured["pool_size"] == 3 and captured["max_overflow"] == 0
    assert captured["connect_args"]["sslmode"] == "verify-full"
    assert Path(captured["connect_args"]["sslrootcert"]).is_file()
    assert "lock_timeout=5000" in captured["connect_args"]["options"]
    assert cfg.beta_registration_enabled is False
    with pytest.raises(RuntimeError):
        auth.validate_config(
            cfg.model_copy(
                update={"beta_allowed_emails": ",".join(f"u{i}@example.invalid" for i in range(11))}
            )
        )


@pytest.mark.parametrize("value", ["0", "65536", "-1", "abc", "１２３", "80;cmd"])
def test_invalid_platform_port(value, monkeypatch):
    monkeypatch.setenv("PORT", value)
    with pytest.raises(RuntimeError):
        cloud.port_from_environment()


def test_cloud_entrypoint_uses_port_and_one_worker(tmp_path, monkeypatch):
    cfg = cloud_settings(tmp_path)
    monkeypatch.setenv("PORT", "12345")
    monkeypatch.setattr(cloud_start, "get_settings", lambda: cfg)
    captured = {}
    monkeypatch.setattr(cloud_start.uvicorn, "run", lambda *args, **kw: captured.update(kw))
    cloud_start.main()
    assert captured["host"] == "0.0.0.0" and captured["port"] == 12345
    assert captured["workers"] == 1 and captured["limit_concurrency"] == 8
    assert captured["proxy_headers"] is False and captured["access_log"] is False


def test_spa_static_delivery_refresh_and_api_404(tmp_path):
    (tmp_path / "index.html").write_text("<html>compiled app</html>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/app.js").write_text("console.log('asset')")
    (tmp_path / ".private").write_text("private")
    app = FastAPI()

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    install_spa(app, tmp_path)
    with TestClient(app) as client:
        assert "compiled app" in client.get("/").text
        assert "compiled app" in client.get("/account/reset").text
        assert "asset" in client.get("/assets/app.js").text
        assert client.get("/api/health").json() == {"status": "ok"}
        for path in ("/api/missing", "/api", "/assets/missing.js", "/.private", "/%2e%2e/private"):
            assert client.get(path).status_code == 404


class FakeConnection:
    def __init__(self, available=True):
        self.available, self.closed, self.invalidated, self.fail = available, False, False, False

    def execute(self, statement):
        if self.fail:
            raise RuntimeError("private database detail")
        return SimpleNamespace(
            scalar_one=lambda: self.available if "pg_try" in str(statement) else 1
        )

    def commit(self):
        pass

    def invalidate(self):
        self.invalidated = True

    def close(self):
        self.closed = True


def test_database_work_lease_releases_when_idle_and_latches_failure():
    connections = []

    def connect():
        conn = FakeConnection()
        connections.append(conn)
        return conn

    lease = cloud.CloudLease(
        SimpleNamespace(connect=connect), SimpleNamespace(startup_migrations=False)
    )
    lease.acquire()  # Native work retains ownership after an HTTP request times out.
    lease.release()
    assert not connections[0].closed
    lease.release()
    assert connections[0].closed and connections[0].invalidated
    lease.acquire()
    connections[1].fail = True
    with pytest.raises(RuntimeError, match="unavailable"):
        lease.check()
    lease.release()
    with pytest.raises(RuntimeError, match="unavailable"):
        lease.acquire()


def test_busy_database_lease_and_failed_migration_close_session(monkeypatch):
    conn = FakeConnection(available=False)
    with pytest.raises(RuntimeError):
        cloud.CloudLease(
            SimpleNamespace(connect=lambda: conn), SimpleNamespace(startup_migrations=False)
        )
    assert conn.closed and conn.invalidated
    conn = FakeConnection()
    monkeypatch.setattr(
        cloud.CloudLease,
        "_migrate",
        lambda _: (_ for _ in ()).throw(RuntimeError("migration failed")),
    )
    with pytest.raises(RuntimeError):
        cloud.CloudLease(
            SimpleNamespace(connect=lambda: conn), SimpleNamespace(startup_migrations=True)
        )
    assert conn.closed and conn.invalidated


def test_controlled_startup_migrates_fresh_schema_and_rejects_unversioned_data(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "isolated.db"))

    @event.listens_for(engine, "begin")
    def begin(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    lease = object.__new__(cloud.CloudLease)
    with engine.connect() as connection:
        lease.connection = connection
        lease._migrate()  # SQLite reproduction, not proof of PostgreSQL runtime.
        assert "account_action_tokens" in inspect(connection).get_table_names()
        connection.rollback()
        lease._migrate()  # Revision 0003 restart is idempotent.
    engine.dispose()
    other = create_engine("sqlite:///" + str(tmp_path / "unversioned.db"))
    with other.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE unrelated (id INTEGER)")
    with other.connect() as connection:
        lease.connection = connection
        with pytest.raises(RuntimeError, match="nonempty unversioned"):
            lease._migrate()
    other.dispose()


@pytest.fixture
def cloud_context(request, monkeypatch):
    context = request.getfixturevalue("saas")
    cfg = context["cfg"].model_copy(
        update={
            "deployment_profile": "render_free",
            "beta_allowed_emails": "allowed@example.invalid",
            "beta_registration_enabled": False,
        }
    )
    monkeypatch.setattr(main, "settings", cfg)
    monkeypatch.setattr(auth, "validate_config", lambda _: None)  # Config tested separately above.
    lease = SimpleNamespace(acquire=lambda: None, release=lambda: None, check=lambda: None)
    monkeypatch.setattr(main.app.state, "cloud_lease", lease, raising=False)
    return {**context, "cfg": cfg}


def test_beta_closed_and_unlisted_registration_does_not_create_accounts(cloud_context, monkeypatch):
    client = cloud_context["clients"][0]
    body = {
        "handle": "invited",
        "password": "safe beta registration password 2334",
        "email": "allowed@example.invalid",
    }
    assert client.get("/api/auth/config").json()["registration_open"] is False
    assert client.post("/api/auth/register", json=body).status_code == 403
    monkeypatch.setattr(
        main,
        "settings",
        cloud_context["cfg"].model_copy(update={"beta_registration_enabled": True}),
    )
    monkeypatch.setattr(
        auth, "register", lambda *a, **kw: pytest.fail("Unlisted signup reached account creation")
    )
    body["email"] = "unlisted@example.invalid"
    assert client.post("/api/auth/register", json=body).status_code == 202


def test_cloud_disabled_indexing_preserves_ownership(cloud_context):
    a, b = cloud_context["clients"]
    value = a.get("/api/analyses/a/index").json()
    assert value["state"] == "disabled" and value["configured"] is False
    assert a.post("/api/analyses/a/index").status_code == 403
    assert b.get("/api/analyses/a/index").status_code == 404
    assert a.get("/api/analyses/b").status_code == 404


def test_allowlisted_signup_still_requires_email_verification(cloud_context, monkeypatch):
    cfg = cloud_context["cfg"].model_copy(update={"beta_registration_enabled": True})
    monkeypatch.setattr(main, "settings", cfg)
    with cloud_context["engine"].connect() as connection:
        connection.connection.driver_connection.create_function(
            "pg_advisory_xact_lock", 1, lambda _: 1
        )
    client = cloud_context["clients"][0]
    body = {
        "handle": "allowed_reader",
        "password": "safe allowed beta password 1234",
        "email": "allowed@example.invalid",
    }
    assert client.post("/api/auth/register", json=body).status_code == 202
    assert client.post("/api/auth/login", json=body).status_code == 200
    assert client.get("/api/analyses").status_code == 403
    with database.SessionLocal() as session:
        user = session.scalar(select(User).where(User.handle_normalized == "allowed_reader"))
        assert user.email_normalized == body["email"] and user.email_verified_at is None


def test_cloud_quotas_do_not_enable_providers(cloud_context):
    cfg, user = cloud_context["cfg"], cloud_context["users"][0]
    policy = usage.policy(cfg)
    assert policy["global"]["active_analyses"] == 1
    assert policy["plans"]["free"]["generation_attempts_per_utc_day"] == 0
    token, user_token = runtime.set(cfg), principal.set(user)
    try:
        first = usage.admit(user, "analysis", "cloud-first", cfg)
        usage.finish(first)
        second = usage.admit(user, "analysis", "cloud-second", cfg)
        usage.finish(second)
        with pytest.raises(Exception) as failure:
            usage.admit(user, "analysis", "cloud-third", cfg)
        assert failure.value.status_code == 429
    finally:
        runtime.reset(token)
        principal.reset(user_token)


def test_beta_account_limit_is_transactionally_capped(cloud_context):
    engine = cloud_context["engine"]
    # SQLite stand-in for the PG transaction admission lock; not a PG runtime test.
    with engine.connect() as connection:
        connection.connection.driver_connection.create_function(
            "pg_advisory_xact_lock", 1, lambda _: 1
        )
    for index in range(12):
        auth.register(
            f"limit_{index}",
            "safe beta cap test password 1234",
            cfg=cloud_context["cfg"],
            email=f"limit_{index}@example.invalid",
            return_created=True,
        )
    with database.SessionLocal() as session:
        assert len(list(session.scalars(select(User)))) == 10


def test_cloud_static_is_public_while_api_keeps_authentication(cloud_context):
    cfg = cloud_context["cfg"].model_copy(update={"frontend_dist_dir": "unused"})
    seen = []

    async def response(request):
        from starlette.responses import Response

        seen.append(request.url.path)
        return Response("static")

    from starlette.requests import Request

    request = Request({"type": "http", "path": "/assets/app.js", "method": "GET", "headers": []})
    original = main.settings
    try:
        main.settings = cfg
        result = asyncio.run(main.account_boundary(request, response))
        assert result.status_code == 200 and seen == ["/assets/app.js"]
        assert cloud_context["anonymous"].get("/api/analyses").status_code == 401
    finally:
        main.settings = original


def test_free_runtime_pins_are_existing_dependencies():
    root = Path(__file__).resolve().parents[1]
    core = set((root / "requirements.txt").read_text().splitlines())
    free = {
        line
        for line in (root / "requirements-free.txt").read_text().splitlines()
        if line and not line.startswith("#")
    }
    assert free <= core
    assert not any("onnx" in line or "pytest" in line or "google-genai" in line for line in free)
