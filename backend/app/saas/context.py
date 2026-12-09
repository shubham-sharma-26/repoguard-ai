"""Trusted request context; values are set only by server session middleware."""

from contextvars import ContextVar

principal = ContextVar("principal", default=None)
runtime = ContextVar("saas_runtime", default=None)
operation = ContextVar("usage_operation", default=None)

generation_receipt = ContextVar("generation_receipt", default=None)
