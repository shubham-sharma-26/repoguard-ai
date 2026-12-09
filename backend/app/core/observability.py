"""Allowlisted operational events. Never serialize requests or exception messages."""

import json
import logging
import time
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime

request_id = ContextVar("request_id", default=None)
logger = logging.getLogger("repoguard.operations")
FIELDS = {
    "method",
    "route",
    "status",
    "duration_ms",
    "error_class",
    "kind",
    "state",
    "provider",
    "category",
}


def configure():
    # HTTP client debug/info records may include provider URLs. Only application
    # allowlisted diagnostics are suitable for lifecycle/provider operations.
    for name in ("httpx", "httpcore", "urllib3", "google_genai", "google.genai"):
        logging.getLogger(name).disabled = True
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False


def emit(event, **fields):
    payload = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": event,
        "request_id": request_id.get(),
        **{k: v for k, v in fields.items() if k in FIELDS},
    }
    logger.info(json.dumps(payload, separators=(",", ":")))


class RequestTelemetry:
    """Pure ASGI middleware: tracks complete responses without buffering source/export data."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        ident = uuid.uuid4().hex  # Do not trust client IDs or include arbitrary path/query values.
        token = request_id.set(ident)
        started, status, sent = time.perf_counter(), 500, False

        async def tracked(message):
            nonlocal status, sent
            if message["type"] == "http.response.start":
                status, sent = message["status"], True
                message["headers"] = [
                    (k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"
                ] + [(b"x-request-id", ident.encode())]
            await send(message)

        try:
            await self.app(scope, receive, tracked)
        except Exception as exc:
            emit("request_error", error_class=type(exc).__name__)
            if not sent:
                from starlette.responses import JSONResponse

                await JSONResponse(
                    {"detail": "Request failed. Contact support with the request ID."},
                    status_code=500,
                    headers={"Cache-Control": "no-store"},
                )(scope, receive, tracked)
            # If headers were already sent, terminate the stream; never replace a partial
            # source/export response with misleading success or log exception content.
        finally:
            route = scope.get("route")
            if status == 429:
                emit("quota_or_capacity_rejection", route=getattr(route, "path", "unmatched"))
            emit(
                "http_request",
                method=scope["method"],
                route=getattr(route, "path", "unmatched"),
                status=status,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            request_id.reset(token)
