import asyncio

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr, field_validator
from sqlalchemy.exc import SQLAlchemyError

from app.saas import auth, lifecycle, usage
from app.saas.context import principal, runtime

router = APIRouter(prefix="/api")


class Credentials(BaseModel):
    handle: str = Field(min_length=3, max_length=32)
    password: SecretStr = Field(min_length=15, max_length=128)
    email: str | None = Field(default=None, max_length=254)

    @field_validator("email")
    @classmethod
    def email_valid(cls, value):
        return lifecycle.normalize_email(value) if value is not None else None

    @field_validator("handle")
    @classmethod
    def handle_valid(cls, value):
        return auth.validate_handle(value)

    @field_validator("password")
    @classmethod
    def password_valid(cls, value):
        if len(value.get_secret_value().encode("utf-8")) > 512:
            raise ValueError("Password exceeds bounds.")
        return value


def enabled():
    cfg = runtime.get()
    if cfg is None or cfg.deployment_mode != "saas":
        raise HTTPException(404, "Not available in local mode.")
    return cfg


@router.get("/auth/config")
def auth_config():
    cfg = runtime.get()
    return {
        "mode": cfg.deployment_mode,
        "external_ai_enabled": cfg.external_ai_enabled if cfg.deployment_mode == "saas" else None,
        "email_delivery_available": cfg.lifecycle_email_adapter in {"smtp", "brevo"}
        or (cfg.app_environment == "testing" and cfg.lifecycle_email_adapter == "test"),
        "email_delivery_testing": cfg.app_environment == "testing"
        and cfg.lifecycle_email_adapter == "test",
        "registration_open": cfg.deployment_profile != "render_free" or cfg.beta_registration_enabled,
    }


@router.post("/auth/register", status_code=202)
def register(body: Credentials):
    cfg = enabled()
    if cfg.deployment_profile == "render_free":
        if not cfg.beta_registration_enabled:
            raise HTTPException(403, "Beta registration is closed.")
        allowed = {value.strip().lower() for value in cfg.beta_allowed_emails.split(",")}
        if not body.email or body.email not in allowed:
            return lifecycle.GENERIC.copy()
    ident = auth.register(body.handle, body.password.get_secret_value(), return_created=True, cfg=cfg, email=body.email)
    if body.email:
        lifecycle.action_request(body.email, "verify_email", cfg, user_id=ident or "")
    return lifecycle.GENERIC.copy()


@router.post("/auth/login")
def login(body: Credentials, request: Request, response: Response):
    return auth.login(body.handle, body.password.get_secret_value(), request, response, enabled())


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    return auth.logout(request, response, enabled())


@router.get("/auth/me")
def me():
    enabled()
    return principal.get()


@router.get("/usage")
def user_usage():
    return usage.overview(principal.get(), enabled())


async def security(request, call_next, cfg):
    runtime_token = runtime.set(cfg)
    user_token = principal.set(None)
    try:
        auth.validate_config(cfg)
        if cfg.deployment_mode == "local":
            if not auth.local_peer(request) or any(
                h in request.headers for h in ("forwarded", "x-forwarded-for", "x-forwarded-host")
            ):
                raise HTTPException(403, "Local mode accepts loopback connections only.")
        else:
            path = request.url.path
            auth.limiter.check(
                ("ip", request.client.host if request.client else "unknown"),
                cfg.api_requests_per_minute,
            )
            if path.startswith("/api/auth/") and request.method == "POST":
                auth.require_origin(request, cfg)
                if (
                    path != "/api/auth/logout"
                    and request.headers.get("content-type", "").split(";")[0] != "application/json"
                ):
                    raise HTTPException(415, "JSON is required.")
                try:
                    body = await request.json()
                    handle = (
                        body.get("email", body.get("handle", "")) if isinstance(body, dict) else ""
                    )
                except ValueError:
                    handle = ""
                if isinstance(handle, str) and handle and len(handle) <= 254:
                    auth.limiter.check(
                        ("handle", auth.digest(handle.strip().lower())),
                        cfg.auth_requests_per_minute,
                    )
                # Bounded minute buckets never store raw account identifiers.
                auth.limiter.check(
                    ("auth", request.client.host if request.client else "unknown"),
                    cfg.auth_requests_per_minute,
                )
            public = path in {
                "/api/health",
                "/api/readiness",
                "/api/auth/config",
                "/api/auth/login",
                "/api/auth/register",
                "/api/auth/verification/request",
                "/api/auth/verification/consume",
                "/api/auth/recovery/request",
                "/api/auth/recovery/reset",
            }
            if not public:
                user = await asyncio.to_thread(auth.authenticate, request, cfg)
                principal.set(user)
                auth.limiter.check(("user", user["id"]), cfg.api_requests_per_minute)
                if (
                    path.startswith("/api/analyses")
                    and request.method != "DELETE"
                    and not user["email_verified"]
                ):
                    raise HTTPException(403, "Verify your email before using repository resources.")
        response = await call_next(request)
    except HTTPException as exc:
        from fastapi.responses import JSONResponse

        response = JSONResponse(
            {"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers
        )
    except SQLAlchemyError:
        from fastapi.responses import JSONResponse

        response = JSONResponse({"detail": "Storage is temporarily unavailable."}, status_code=503)
    finally:
        principal.reset(user_token)
        runtime.reset(runtime_token)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Cookie, Origin"
    return response


class EmailRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)

    @field_validator("email")
    @classmethod
    def email_valid(cls, value):
        return lifecycle.normalize_email(value)


class ActionToken(BaseModel):
    token: SecretStr = Field(min_length=43, max_length=43)


class ResetRequest(ActionToken):
    password: SecretStr = Field(min_length=15, max_length=128)

    @field_validator("password")
    @classmethod
    def bounded_password(cls, value):
        return Credentials.password_valid(value)


class PasswordConfirmation(BaseModel):
    password: SecretStr = Field(min_length=15, max_length=128)

    @field_validator("password")
    @classmethod
    def bounded_password(cls, value):
        return Credentials.password_valid(value)


class PasswordChange(PasswordConfirmation):
    new_password: SecretStr = Field(min_length=15, max_length=128)

    @field_validator("new_password")
    @classmethod
    def bounded_new_password(cls, value):
        return Credentials.password_valid(value)


class EnrollRequest(EmailRequest, PasswordConfirmation):
    pass


class DeletionRequest(PasswordConfirmation):
    confirmation: str = Field(min_length=1, max_length=64)


@router.post("/auth/verification/request", status_code=202)
def verification_request(body: EmailRequest):
    return lifecycle.action_request(body.email, "verify_email", enabled())


@router.post("/auth/verification/consume")
def verification_consume(body: ActionToken):
    enabled()
    return lifecycle.consume(body.token.get_secret_value(), "verify_email")


@router.post("/auth/recovery/request", status_code=202)
def recovery_request(body: EmailRequest):
    return lifecycle.action_request(body.email, "reset_password", enabled())


@router.post("/auth/recovery/reset")
def recovery_reset(body: ResetRequest):
    enabled()
    return lifecycle.consume(
        body.token.get_secret_value(), "reset_password", body.password.get_secret_value()
    )


@router.post("/auth/account/email", status_code=202)
def enroll_email(body: EnrollRequest, request: Request):
    return lifecycle.enroll(
        principal.get(), body.email, body.password.get_secret_value(), request, enabled()
    )


@router.post("/auth/account/password")
def account_password(body: PasswordChange, request: Request, response: Response):
    return lifecycle.change_password(
        principal.get(),
        body.password.get_secret_value(),
        body.new_password.get_secret_value(),
        request,
        response,
        enabled(),
    )


@router.post("/auth/account/delete")
def delete_account(body: DeletionRequest, request: Request, response: Response):
    from app.main import get_indexer

    return lifecycle.request_deletion(
        principal.get(),
        body.password.get_secret_value(),
        body.confirmation,
        request,
        response,
        enabled(),
        get_indexer(),
    )
