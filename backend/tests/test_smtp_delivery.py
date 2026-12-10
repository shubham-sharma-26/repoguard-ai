import smtplib
import ssl
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from test_account_lifecycle import life as lifecycle_context  # noqa: F401 -- pytest fixture
from test_saas import saas as saas

from app import database, main
from app.core.config import Settings
from app.saas import auth, email_delivery
from app.saas.email_delivery import LifecycleMessage, SMTPDelivery
from app.saas.models import AccountActionToken


@pytest.fixture
def life(request):
    return request.getfixturevalue("lifecycle_context")


def smtp_settings(**changes):
    return Settings(
        _env_file=None,
        **{
            "lifecycle_email_adapter": "smtp",
            "smtp_host": "smtp.example.invalid",
            "smtp_username": "mail-user",
            "smtp_password": "mail-secret",
            "smtp_from_email": "accounts@example.invalid",
            **changes,
        },
    )


@pytest.fixture
def transport(monkeypatch):
    events, messages = [], []
    state = {"fail": None, "refused": {}}

    class SMTP:
        def __init__(self, **kwargs):
            events.append(("connect", kwargs))
            if state["fail"] == "connect":
                raise TimeoutError("private-provider-detail")

        def ehlo(self):
            events.append(("ehlo",))

        def starttls(self, **kwargs):
            events.append(("tls", kwargs))
            if state["fail"] == "tls":
                raise smtplib.SMTPNotSupportedError("private-provider-detail")

        def login(self, username, password):
            events.append(("login", username, password))
            if state["fail"] == "login":
                raise smtplib.SMTPAuthenticationError(535, b"private-provider-detail")

        def send_message(self, message, **kwargs):
            events.append(("send", kwargs))
            messages.append(message)
            if state["fail"] == "send":
                raise smtplib.SMTPDataError(550, b"private-provider-detail")
            return state["refused"]

        def close(self):
            events.append(("close",))

    monkeypatch.setattr(email_delivery.smtplib, "SMTP", SMTP)
    monkeypatch.setattr(email_delivery.smtplib, "SMTP_SSL", SMTP)
    return events, messages, state


@pytest.mark.parametrize("security,port", [("starttls", 587), ("ssl", 465)])
@pytest.mark.parametrize(
    "purpose,expiry", [("verify_email", "24 hours"), ("reset_password", "15 minutes")]
)
def test_encrypted_delivery_and_message(transport, security, port, purpose, expiry):
    cfg = smtp_settings(smtp_security=security, smtp_port=port)
    url = "https://app.example.invalid/account/verify#token=private-token"
    SMTPDelivery(cfg).send(LifecycleMessage("reader@example.invalid", url, purpose))
    events, messages, _ = transport
    names = [event[0] for event in events]
    assert names == (
        ["connect", "ehlo", "tls", "ehlo", "login", "send", "close"]
        if security == "starttls"
        else ["connect", "login", "send", "close"]
    )
    options = events[0][1]
    assert options["host"] == cfg.smtp_host and options["port"] == port
    assert options["timeout"] == 10
    context = options["context"] if security == "ssl" else events[2][1]["context"]
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    mail = messages[0]
    assert mail["From"] == cfg.smtp_from_email and mail["To"] == "reader@example.invalid"
    assert mail["Date"] and mail["Message-ID"]
    assert url in mail.get_content() and expiry in mail.get_content()
    assert "private-token" not in str(mail.items())
    assert "mail-secret" not in repr(cfg)


@pytest.mark.parametrize("failure", ["connect", "tls", "login", "send"])
def test_failures_close_connection_and_release_capacity(transport, failure):
    events, messages, state = transport
    state["fail"] = failure
    adapter = SMTPDelivery(smtp_settings())
    message = LifecycleMessage(
        "reader@example.invalid", "https://app.invalid/#token=x", "verify_email"
    )
    with pytest.raises((OSError, smtplib.SMTPException)):
        adapter.send(message)
    names = [event[0] for event in events]
    if failure != "connect":
        assert names[-1] == "close"
    if failure in {"tls", "connect", "login"}:
        assert not messages
    state["fail"] = None
    adapter.send(message)


@pytest.mark.parametrize(
    "changes",
    [
        {"smtp_host": ""},
        {"smtp_host": "smtp://mail.invalid"},
        {"smtp_username": ""},
        {"smtp_password": ""},
        {"smtp_from_email": "bad\r\nBcc: victim@example.invalid"},
        {"smtp_from_email": "a@example.invalid,b@example.invalid"},
    ],
)
def test_missing_or_unsafe_smtp_configuration_is_rejected(changes):
    with pytest.raises(RuntimeError):
        auth.validate_config(smtp_settings(**changes))


@pytest.mark.parametrize(
    "changes", [{"smtp_security": "none"}, {"smtp_port": 0}, {"smtp_timeout": 0}]
)
def test_plaintext_and_unbounded_configuration_is_rejected(changes):
    with pytest.raises(ValidationError):
        smtp_settings(**changes)


def test_capacity_rejects_before_connecting_and_recovers(transport):
    slots = email_delivery._smtp_slots
    assert slots.acquire(blocking=False)
    assert slots.acquire(blocking=False)
    adapter = SMTPDelivery(smtp_settings())
    message = LifecycleMessage(
        "reader@example.invalid", "https://app.invalid/#token=x", "verify_email"
    )
    try:
        with pytest.raises(RuntimeError, match="capacity"):
            adapter.send(message)
        assert not transport[0]
    finally:
        slots.release()
        slots.release()
    adapter.send(message)


def test_recipient_header_injection_is_rejected_before_connecting(transport):
    with pytest.raises(ValueError):
        SMTPDelivery(smtp_settings()).send(
            LifecycleMessage(
                "reader@example.invalid\r\nBcc: victim@example.invalid",
                "https://app.invalid/#token=x",
                "verify_email",
            )
        )
    assert not transport[0]


def test_production_accepts_smtp_but_preserves_other_guards(tmp_path):
    cfg = smtp_settings(
        deployment_mode="saas",
        app_environment="production",
        app_origin="https://app.example.invalid",
        cors_origins="https://app.example.invalid",
        database_url="sqlite:///" + str(tmp_path / "production.db"),
    )
    auth.validate_config(cfg)  # Configuration validation must not connect to SMTP.
    for changes in (
        {"session_secure": False},
        {"offline_demo_enabled": True},
        {"cors_origins": "*"},
        {"lifecycle_email_adapter": "disabled"},
        {"lifecycle_email_adapter": "test"},
        {"app_origin": "http://app.example.invalid", "cors_origins": "http://app.example.invalid"},
    ):
        with pytest.raises(RuntimeError):
            auth.validate_config(cfg.model_copy(update=changes))


def smtp_lifecycle(life, monkeypatch):
    cfg = life["cfg"].model_copy(
        update=smtp_settings().model_dump(
            include={
                "lifecycle_email_adapter",
                "smtp_host",
                "smtp_port",
                "smtp_security",
                "smtp_username",
                "smtp_password",
                "smtp_from_email",
                "smtp_timeout",
            }
        )
    )
    monkeypatch.setattr(main, "settings", cfg)
    monkeypatch.setattr(database, "get_settings", lambda: cfg)
    return life["clients"][0]


def test_smtp_registration_verification_and_recovery(life, monkeypatch, transport):
    client = smtp_lifecycle(life, monkeypatch)
    assert client.get("/api/auth/config").json()["email_delivery_available"] is True
    response = client.post(
        "/api/auth/register",
        json={
            "handle": "smtp_reader",
            "email": "reader@example.invalid",
            "password": "a strong initial password 8821",
        },
    )
    assert response.status_code == 202
    mail = transport[1][-1]
    url = next(line for line in mail.get_content().splitlines() if "#token=" in line)
    assert not urlsplit(url).query
    token = parse_qs(urlsplit(url).fragment)["token"][0]
    assert token not in response.text
    assert client.post("/api/auth/verification/consume", json={"token": token}).status_code == 200
    assert client.post("/api/auth/verification/consume", json={"token": token}).status_code == 400
    known = client.post("/api/auth/recovery/request", json={"email": "reader@example.invalid"})
    mail = transport[1][-1]
    url = next(line for line in mail.get_content().splitlines() if "#token=" in line)
    token = parse_qs(urlsplit(url).fragment)["token"][0]
    count = len(transport[1])
    unknown = client.post("/api/auth/recovery/request", json={"email": "absent@example.invalid"})
    assert known.status_code == unknown.status_code == 202 and known.json() == unknown.json()
    assert len(transport[1]) == count
    password = "a new strong replacement password 8821"
    assert (
        client.post(
            "/api/auth/recovery/reset", json={"token": token, "password": password}
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/auth/recovery/reset", json={"token": token, "password": password}
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/auth/login", json={"handle": "smtp_reader", "password": password}
        ).status_code
        == 200
    )


@pytest.mark.parametrize("failure", ["tls", "login", "send", "refused"])
def test_smtp_api_failure_is_generic_and_invalidates_token(
    life, monkeypatch, transport, failure, caplog
):
    client = smtp_lifecycle(life, monkeypatch)
    if failure == "refused":
        transport[2]["refused"] = {"user_a@example.invalid": (550, b"private-provider-detail")}
    else:
        transport[2]["fail"] = failure
    response = client.post("/api/auth/recovery/request", json={"email": "user_a@example.invalid"})
    assert response.status_code == 202
    assert "private-provider-detail" not in response.text + caplog.text
    with database.SessionLocal() as session:
        assert not session.scalar(
            select(AccountActionToken).where(AccountActionToken.user_id == life["users"][0]["id"])
        )
