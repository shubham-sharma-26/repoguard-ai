"""Explicit lifecycle delivery with encrypted SMTP and an isolated test outbox."""

import asyncio
import json
import smtplib
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from threading import BoundedSemaphore, Lock
from typing import Literal, Protocol

import httpx

_smtp_slots = BoundedSemaphore(2)


def validate_delivery_config(settings):
    if settings.lifecycle_email_adapter == "brevo":
        from app.saas.lifecycle import normalize_email

        key = settings.brevo_api_key.get_secret_value()
        if not key or key != key.strip() or any(c.isspace() for c in key) or not key.isascii():
            raise RuntimeError("Brevo requires a valid server-side BREVO_API_KEY.")
        try:
            normalize_email(settings.email_from)
        except ValueError:
            raise RuntimeError("EMAIL_FROM must be a single supported verified sender.") from None
        return
    if settings.lifecycle_email_adapter != "smtp":
        return
    from app.saas.lifecycle import normalize_email

    host = settings.smtp_host
    if (
        not host
        or host != host.strip()
        or any(c.isspace() for c in host)
        or any(c in host for c in "/@?#")
    ):
        raise RuntimeError("SMTP_HOST must be a mail server hostname or IP address.")
    if not settings.smtp_username.strip() or not settings.smtp_password.get_secret_value():
        raise RuntimeError("SMTP requires SMTP_USERNAME and SMTP_PASSWORD.")
    try:
        normalize_email(settings.smtp_from_email)
    except ValueError:
        raise RuntimeError("SMTP_FROM_EMAIL must be a single supported email address.") from None


class SMTPDelivery:
    """One TLS-verified connection per message; no plaintext fallback or automatic retry."""

    def __init__(self, settings):
        validate_delivery_config(settings)
        self._settings = settings

    def send(self, message):
        from app.saas.lifecycle import normalize_email

        recipient = normalize_email(message.recipient)
        if message.purpose == "verify_email":
            subject = "Verify your RepoGuard AI email"
            instruction = "Verify your email address to use your RepoGuard AI account."
            expiry = "24 hours"
        elif message.purpose == "reset_password":
            subject = "Reset your RepoGuard AI password"
            instruction = "Use this link to reset your RepoGuard AI password."
            expiry = "15 minutes"
        else:
            raise ValueError("Unsupported lifecycle message purpose.")
        cfg = self._settings
        mail = EmailMessage()
        mail["From"] = normalize_email(cfg.smtp_from_email)
        mail["To"] = recipient
        mail["Subject"] = subject
        mail["Date"] = formatdate(localtime=False, usegmt=True)
        mail["Message-ID"] = make_msgid(domain=mail["From"].split("@", 1)[1])
        mail.set_content(
            f"{instruction}\n\n{message.action_url}\n\n"
            f"This single-use link expires in {expiry}.\n"
            "If you did not request this, you can ignore this email.\n"
        )
        if not _smtp_slots.acquire(blocking=False):
            raise RuntimeError("Email delivery capacity reached.")
        try:
            context = ssl.create_default_context()
            options = {"host": cfg.smtp_host, "port": cfg.smtp_port, "timeout": cfg.smtp_timeout}
            if cfg.smtp_security == "ssl":
                client = smtplib.SMTP_SSL(**options, context=context)
            else:
                client = smtplib.SMTP(**options)
            try:
                if cfg.smtp_security == "starttls":
                    client.ehlo()
                    client.starttls(context=context)
                    client.ehlo()
                client.login(cfg.smtp_username, cfg.smtp_password.get_secret_value())
                refused = client.send_message(mail, from_addr=mail["From"], to_addrs=[recipient])
                if refused:
                    raise RuntimeError("Email recipient was refused.")
            finally:
                # Closing cannot turn an already accepted message into a failed action.
                try:
                    client.close()
                except OSError:
                    pass
        finally:
            _smtp_slots.release()


@dataclass(frozen=True, repr=False)
class LifecycleMessage:
    recipient: str = field(repr=False)
    action_url: str = field(repr=False)
    purpose: Literal["verify_email", "reset_password"]


class EmailDelivery(Protocol):
    def send(self, message: LifecycleMessage) -> None:
        """Deliver without logging recipient, action URL or token; failure is sanitized upstream."""
        ...


class DeliveryFailure(Exception):
    """Only allowlisted categories escape the transport; no provider response data."""

    def __init__(self, category, ambiguous=False):
        super().__init__("Email delivery could not be confirmed.")
        self.category = category
        self.ambiguous = ambiguous


class BrevoDelivery:
    ENDPOINT = "https://api.brevo.com/v3/smtp/email"
    RESPONSE_LIMIT = 16_384

    def __init__(self, settings):
        validate_delivery_config(settings)
        self._settings = settings

    def send(self, message):
        # Lifecycle endpoints are synchronous and run in FastAPI's thread pool.
        # Async transport supplies a total deadline, including slow response bodies.
        try:
            return asyncio.run(self._bounded_send(message))
        except TimeoutError:
            raise DeliveryFailure("timeout", ambiguous=True) from None

    async def _bounded_send(self, message):
        async with asyncio.timeout(self._settings.email_timeout):
            return await self._send(message)

    async def _send(self, message):
        from app.saas.lifecycle import normalize_email

        cfg = self._settings
        recipient = normalize_email(message.recipient)
        if message.purpose == "verify_email":
            subject, instruction, expiry = (
                "Verify your RepoGuard AI email",
                "Verify your email address",
                "24 hours",
            )
        elif message.purpose == "reset_password":
            subject, instruction, expiry = (
                "Reset your RepoGuard AI password",
                "Reset your password",
                "15 minutes",
            )
        else:
            raise ValueError("Unsupported lifecycle message purpose.")
        if not _smtp_slots.acquire(blocking=False):
            raise DeliveryFailure("capacity")
        try:
            # No environment proxies, redirects, retries or configurable destination.
            async with httpx.AsyncClient(
                verify=ssl.create_default_context(),
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(cfg.email_timeout),
                limits=httpx.Limits(max_connections=1, max_keepalive_connections=0),
            ) as client:
                async with client.stream(
                    "POST",
                    self.ENDPOINT,
                    headers={
                        "api-key": cfg.brevo_api_key.get_secret_value(),
                        "accept": "application/json",
                        "accept-encoding": "identity",
                    },
                    json={
                        "sender": {
                            "name": "RepoGuard AI",
                            "email": normalize_email(cfg.email_from),
                        },
                        "to": [{"email": recipient}],
                        "subject": subject,
                        "textContent": f"{instruction}:\n\n{message.action_url}\n\n"
                        f"This single-use link expires in {expiry}.\n"
                        "If you did not request this, ignore this email.",
                    },
                ) as response:
                    status = response.status_code
                    if status != 201:
                        category = (
                            "authentication"
                            if status in {401, 403}
                            else "rate_limit"
                            if status == 429
                            else "sender_or_request"
                            if status in {400, 404, 422}
                            else "provider"
                        )
                        raise DeliveryFailure(
                            category, ambiguous=status >= 500 or 300 <= status < 400
                        )
                    body = bytearray()
                    async for part in response.aiter_raw(chunk_size=4096):
                        if len(body) + len(part) > self.RESPONSE_LIMIT:
                            raise DeliveryFailure("response_limit", ambiguous=True)
                        body.extend(part)
                    try:
                        payload = json.loads(body)
                        if (
                            not isinstance(payload, dict)
                            or not isinstance(payload.get("messageId"), str)
                            or not payload["messageId"]
                        ):
                            raise ValueError
                    except (ValueError, UnicodeDecodeError):
                        raise DeliveryFailure("invalid_response", ambiguous=True) from None
        except DeliveryFailure:
            raise
        except httpx.ConnectError:
            raise DeliveryFailure("connection") from None
        except httpx.HTTPError:
            raise DeliveryFailure("network", ambiguous=True) from None
        finally:
            _smtp_slots.release()


class ControlledOutbox:
    """Explicit in-memory testing adapter; never selectable in development or production."""

    def __init__(self, settings, capacity=100):
        if settings.app_environment != "testing" or settings.lifecycle_email_adapter != "test":
            raise RuntimeError("Controlled delivery requires explicit testing configuration.")
        self._messages = []
        self._capacity = min(max(1, capacity), 100)
        self._lock = Lock()

    def send(self, message):
        with self._lock:
            if len(self._messages) >= self._capacity:
                raise RuntimeError("Controlled email capacity reached.")
            self._messages.append(message)

    def take(self):
        with self._lock:
            messages, self._messages = self._messages, []
        return messages
