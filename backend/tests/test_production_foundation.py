import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import database
from app.core.config import Settings
from app.core.observability import RequestTelemetry
from app.saas import auth
from app.saas.email_delivery import ControlledOutbox, LifecycleMessage


def test_postgres_engine_options_are_not_nested(monkeypatch):
    captured = {}
    cfg = Settings(_env_file=None, database_url="postgresql+psycopg://test@localhost/isolated")
    monkeypatch.setattr(database, "get_settings", lambda: cfg)
    monkeypatch.setattr(database, "create_engine", lambda url, **kw: captured.update(kw))
    database._make_engine()
    assert "connect_args" not in captured["connect_args"]
    assert captured["connect_args"]["connect_timeout"] == 20
    assert captured["connect_args"]["options"] == "-c statement_timeout=20000"
    assert captured["max_overflow"] == 0 and captured["pool_size"] == 5


@pytest.mark.parametrize("environment", ["development", "production"])
def test_test_delivery_cannot_be_used_outside_testing(environment):
    cfg = Settings(_env_file=None, app_environment=environment, lifecycle_email_adapter="test")
    with pytest.raises(RuntimeError):
        ControlledOutbox(cfg)
    with pytest.raises(RuntimeError):
        auth.validate_config(cfg)


def test_controlled_delivery_bounded_and_not_printable():
    cfg = Settings(_env_file=None, app_environment="testing", lifecycle_email_adapter="test")
    outbox = ControlledOutbox(cfg, capacity=1)
    message = LifecycleMessage(
        "private@example.invalid", "https://example.invalid/#secret", "verify_email"
    )
    assert "secret" not in repr(message) and "private" not in repr(message)
    outbox.send(message)
    with pytest.raises(RuntimeError, match="capacity"):
        outbox.send(message)
    assert outbox.take() == [message] and outbox.take() == []


@pytest.mark.parametrize("changes", [{}, {"offline_demo_enabled": True}, {"cors_origins": "*"}])
def test_production_gate_cannot_be_bypassed(changes):
    cfg = (
        Settings(
            _env_file=None,
            app_environment="production",
            deployment_mode="saas",
            database_url="sqlite:///isolated.db",
            app_origin="https://beta.example.invalid",
            cors_origins="https://beta.example.invalid",
            **changes,
        )
        if "cors_origins" not in changes
        else Settings(
            _env_file=None,
            app_environment="production",
            deployment_mode="saas",
            database_url="sqlite:///isolated.db",
            app_origin="https://beta.example.invalid",
            **changes,
        )
    )
    with pytest.raises(RuntimeError):
        auth.validate_config(cfg)


def test_request_telemetry_sanitizes_errors_queries_headers_and_ids(monkeypatch):
    from app.core import observability

    records = []
    monkeypatch.setattr(
        observability.logger, "info", lambda value: records.append(json.loads(value))
    )
    app = FastAPI()

    @app.get("/items/{item_id}")
    def fail(item_id: str):
        raise RuntimeError("password=do-not-log reset-token=secret")

    app.add_middleware(RequestTelemetry)
    with TestClient(app) as client:
        response = client.get(
            "/items/private-source?token=secret", headers={"X-Request-ID": "secret"}
        )
    assert response.status_code == 500
    assert len(response.headers["X-Request-ID"]) == 32
    serialized = json.dumps(records)
    assert "secret" not in serialized and "private-source" not in serialized
    assert "do-not-log" not in response.text
    assert records[-1]["route"] == "/items/{item_id}"
    assert records[0]["error_class"] == "RuntimeError"


def test_readiness_executes_query_and_sanitizes_failure(monkeypatch):
    from app import main

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def execute(self, statement):
            assert str(statement) == "SELECT 1"
            raise RuntimeError("sensitive database URL")

    monkeypatch.setattr(database.engine, "connect", lambda: Connection())
    with pytest.raises(Exception) as caught:
        main.readiness()
    assert caught.value.status_code == 503
    assert "sensitive" not in caught.value.detail
