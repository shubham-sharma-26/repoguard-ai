import asyncio
import json
import ssl
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import select
from test_account_lifecycle import life as lifecycle_fixture  # noqa: F401 -- pytest fixture
from test_saas import saas as saas

from app import database, main
from app.core.config import Settings
from app.saas import auth, email_delivery, lifecycle
from app.saas.email_delivery import BrevoDelivery, DeliveryFailure, LifecycleMessage
from app.saas.models import AccountActionToken


@pytest.fixture
def life(request):
    return request.getfixturevalue("lifecycle_fixture")


def brevo_settings(**changes):
    return Settings(
        _env_file=None,
        **{
            "lifecycle_email_adapter": "brevo",
            "brevo_api_key": "test-private-key",
            "email_from": "sender@example.invalid",
            **changes,
        },
    )


@pytest.fixture
def mail_transport(monkeypatch):
    calls, options = [], []
    state = {"status": 201, "body": b'{"messageId":"test-id"}', "exception": None}
    client_type = httpx.AsyncClient

    async def handler(request):
        calls.append(request)
        if state["exception"]:
            raise state["exception"]
        return httpx.Response(
            state["status"],
            stream=httpx.ByteStream(state["body"]),
            headers={"location": "https://untrusted.invalid/"},
        )

    def client(**kwargs):
        options.append(kwargs)
        return client_type(**kwargs, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(email_delivery.httpx, "AsyncClient", client)
    return state, calls, options


def message(purpose="verify_email"):
    return LifecycleMessage(
        "reader@example.invalid", "https://app.invalid/account/verify#token=private-token", purpose
    )


@pytest.mark.parametrize(
    "purpose,expiry", [("verify_email", "24 hours"), ("reset_password", "15 minutes")]
)
def test_https_email_success_security_and_content(mail_transport, purpose, expiry):
    BrevoDelivery(brevo_settings()).send(message(purpose))
    _, calls, options = mail_transport
    assert len(calls) == 1 and str(calls[0].url) == BrevoDelivery.ENDPOINT
    assert calls[0].headers["api-key"] == "test-private-key"
    payload = json.loads(calls[0].content)
    assert payload["to"] == [{"email": "reader@example.invalid"}]
    assert "private-token" in payload["textContent"] and expiry in payload["textContent"]
    assert options[0]["follow_redirects"] is False and options[0]["trust_env"] is False
    assert options[0]["verify"].check_hostname
    assert options[0]["verify"].verify_mode == ssl.CERT_REQUIRED
    assert options[0]["timeout"].read == 8
    assert "test-private-key" not in repr(brevo_settings())


@pytest.mark.parametrize(
    "status,category,ambiguous",
    [
        (400, "sender_or_request", False),
        (401, "authentication", False),
        (403, "authentication", False),
        (422, "sender_or_request", False),
        (429, "rate_limit", False),
        (500, "provider", True),
        (302, "provider", True),
    ],
)
def test_http_failures_do_not_retry_redirect_or_expose_body(
    mail_transport, status, category, ambiguous, caplog
):
    state, calls, _ = mail_transport
    state.update(status=status, body=b"private-provider-body reader@example.invalid")
    with pytest.raises(DeliveryFailure) as failure:
        BrevoDelivery(brevo_settings()).send(message())
    assert failure.value.category == category and failure.value.ambiguous == ambiguous
    assert len(calls) == 1
    assert "private-provider-body" not in str(failure.value) + caplog.text


@pytest.mark.parametrize(
    "exception",
    [
        httpx.ConnectError("TLS private detail"),
        httpx.ReadTimeout("private detail"),
        httpx.WriteError("private detail"),
    ],
)
def test_tls_and_network_failures_are_sanitized(mail_transport, exception):
    mail_transport[0]["exception"] = exception
    with pytest.raises(DeliveryFailure) as failure:
        BrevoDelivery(brevo_settings()).send(message())
    assert "private" not in str(failure.value) and len(mail_transport[1]) == 1


@pytest.mark.parametrize("body", [b"not-json", b"{}", b"[]", b'{"messageId":0}', b"x" * 20_000])
def test_malformed_or_oversized_acceptance_is_ambiguous(mail_transport, body):
    mail_transport[0]["body"] = body
    with pytest.raises(DeliveryFailure) as failure:
        BrevoDelivery(brevo_settings()).send(message())
    assert failure.value.ambiguous


def test_total_deadline_cancels_slow_body(monkeypatch):
    real_client = httpx.AsyncClient

    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            await asyncio.sleep(2)
            yield b'{"messageId":"late"}'

    monkeypatch.setattr(
        email_delivery.httpx,
        "AsyncClient",
        lambda **kw: real_client(
            **kw,
            transport=httpx.MockTransport(lambda request: httpx.Response(201, stream=SlowBody())),
        ),
    )
    with pytest.raises(DeliveryFailure) as failure:
        BrevoDelivery(brevo_settings(email_timeout=1)).send(message())
    assert failure.value.category == "timeout" and failure.value.ambiguous


@pytest.mark.parametrize(
    "changes",
    [
        {"brevo_api_key": ""},
        {"brevo_api_key": "bad\r\nkey"},
        {"email_from": ""},
        {"email_from": "a@example.invalid,b@example.invalid"},
    ],
)
def test_invalid_provider_configuration(changes):
    with pytest.raises(RuntimeError):
        auth.validate_config(brevo_settings(**changes))


def enable_brevo(life, monkeypatch):
    cfg = life["cfg"].model_copy(
        update=brevo_settings().model_dump(
            include={"lifecycle_email_adapter", "brevo_api_key", "email_from", "email_timeout"}
        )
    )
    monkeypatch.setattr(main, "settings", cfg)
    monkeypatch.setattr(database, "get_settings", lambda: cfg)
    return cfg, life["clients"][0]


def sent_token(mail_transport):
    body = json.loads(mail_transport[1][-1].content)["textContent"]
    url = next(line for line in body.splitlines() if "#token=" in line)
    assert urlsplit(url).query == ""
    return parse_qs(urlsplit(url).fragment)["token"][0]


def test_https_verification_recovery_and_session_revocation(life, monkeypatch, mail_transport):
    cfg, client = enable_brevo(life, monkeypatch)
    with auth.transaction() as session:
        from app.saas.models import User

        session.get(User, life["users"][0]["id"]).email_verified_at = None
    assert (
        client.post(
            "/api/auth/verification/request", json={"email": "user_a@example.invalid"}
        ).status_code
        == 202
    )
    token = sent_token(mail_transport)
    assert cfg.app_origin in json.loads(mail_transport[1][-1].content)["textContent"]
    assert client.post("/api/auth/verification/consume", json={"token": token}).status_code == 200
    assert client.post("/api/auth/verification/consume", json={"token": token}).status_code == 400
    assert (
        client.post(
            "/api/auth/recovery/request", json={"email": "user_a@example.invalid"}
        ).status_code
        == 202
    )
    token = sent_token(mail_transport)
    response = client.post(
        "/api/auth/recovery/reset",
        json={"token": token, "password": "new safe password for mail test 9912"},
    )
    assert response.status_code == 200 and token not in response.text
    assert client.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("status", [400, 401, 429, 500])
def test_replacement_failure_preserves_previous_link(life, monkeypatch, mail_transport, status):
    _, client = enable_brevo(life, monkeypatch)
    response = client.post("/api/auth/recovery/request", json={"email": "user_a@example.invalid"})
    token = sent_token(mail_transport)
    mail_transport[0]["status"] = status
    failed = client.post("/api/auth/recovery/request", json={"email": "user_a@example.invalid"})
    unknown = client.post("/api/auth/recovery/request", json={"email": "absent@example.invalid"})
    assert failed.status_code == unknown.status_code == 202
    assert failed.json() == unknown.json() == response.json()
    with database.SessionLocal() as session:
        assert session.get(AccountActionToken, auth.digest(token)) is not None
        assert len(list(session.scalars(select(AccountActionToken)))) == 1
    assert (
        client.post(
            "/api/auth/recovery/reset",
            json={"token": token, "password": "safe replacement password 7878"},
        ).status_code
        == 200
    )


def test_consumption_during_delivery_cannot_resurrect_token(life, monkeypatch):
    from test_account_lifecycle import action

    old = action(life)

    def consume_while_sending(message):
        lifecycle.consume(old, "reset_password", "safe concurrent reset password 1122")

    monkeypatch.setattr(life["outbox"], "send", consume_while_sending)
    lifecycle.action_request("user_a@example.invalid", "reset_password", life["cfg"])
    with database.SessionLocal() as session:
        assert not list(session.scalars(select(AccountActionToken)))


def test_concurrent_replacements_install_one_winner(life, monkeypatch):
    import threading

    barrier, issued = threading.Barrier(2), []

    def deliver(message):
        issued.append(parse_qs(urlsplit(message.action_url).fragment)["token"][0])
        barrier.wait(timeout=5)

    monkeypatch.setattr(life["outbox"], "send", deliver)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _: lifecycle.action_request(
                    "user_a@example.invalid", "reset_password", life["cfg"]
                ),
                range(2),
            )
        )
    assert all(result == lifecycle.GENERIC for result in results)
    with database.SessionLocal() as session:
        rows = list(session.scalars(select(AccountActionToken)))
        assert len(rows) == 1 and rows[0].token_hash in {auth.digest(token) for token in issued}
