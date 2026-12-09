"""Lifecycle delivery boundary; no external provider is connected or authorized."""

from dataclasses import dataclass, field
from threading import Lock
from typing import Literal, Protocol


@dataclass(frozen=True, repr=False)
class LifecycleMessage:
    recipient: str = field(repr=False)
    action_url: str = field(repr=False)
    purpose: Literal["verify_email", "reset_password"]


class EmailDelivery(Protocol):
    def send(self, message: LifecycleMessage) -> None:
        """Deliver without logging recipient, action URL or token; failure is sanitized upstream."""
        ...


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
