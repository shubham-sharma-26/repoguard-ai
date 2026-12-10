from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "RepoGuard AI"
    deployment_mode: Literal["local", "saas"] = "local"
    app_environment: Literal["development", "testing", "production"] = "development"
    deployment_profile: Literal["standard", "render_free"] = "standard"
    frontend_dist_dir: str | None = None
    startup_migrations: bool = False
    beta_registration_enabled: bool = False
    beta_allowed_emails: str = Field(default="", max_length=2600, repr=False)
    lifecycle_email_adapter: Literal["disabled", "test", "smtp", "brevo"] = "disabled"
    brevo_api_key: SecretStr = Field(default_factory=lambda: SecretStr(""), max_length=500)
    email_from: str = Field(default="", max_length=254)
    email_timeout: float = Field(default=8.0, ge=1.0, le=15.0)
    smtp_host: str = Field(default="", max_length=253)
    smtp_port: int = Field(default=587, ge=1, le=65535)
    smtp_security: Literal["starttls", "ssl"] = "starttls"
    smtp_username: str = Field(default="", max_length=500, repr=False)
    smtp_password: SecretStr = Field(default_factory=lambda: SecretStr(""))
    smtp_from_email: str = Field(default="", max_length=254)
    smtp_timeout: float = Field(default=10.0, ge=1.0, le=30.0)
    app_origin: str = "http://127.0.0.1:5174"
    session_secure: bool = True
    session_absolute_seconds: int = Field(default=43200, ge=300, le=604800)
    session_idle_seconds: int = Field(default=1800, ge=60, le=86400)
    external_ai_enabled: bool = False
    plan_entitlements_file: str | None = None
    analysis_deadline_seconds: int = Field(default=90, ge=1, le=300)
    indexing_deadline_seconds: int = Field(default=120, ge=1, le=600)
    auth_requests_per_minute: int = Field(default=10, ge=1, le=60)
    api_requests_per_minute: int = Field(default=120, ge=1, le=1000)
    database_url: str | None = None
    offline_demo_enabled: bool = False
    cors_origins: str = "http://localhost:5173"
    github_token: str | None = None
    openai_api_key: str | None = Field(default=None, max_length=500)
    gemini_api_key: str | None = Field(default=None, max_length=500)
    gemini_model: str = Field(default="gemini-3.1-flash-lite", min_length=1, max_length=200)
    rag_provider: Literal["auto", "local", "openai", "gemini"] = "auto"
    embedding_provider: Literal["auto", "none", "local", "openai"] = "auto"
    local_embedding_model: str = "BAAI/bge-small-en-v1.5"
    local_embedding_model_dir: str | None = None
    semantic_index_dir: str | None = None
    rag_embedding_model: str = Field(default="text-embedding-3-small", min_length=1, max_length=200)
    rag_chat_model: str = Field(default="gpt-4o-mini", min_length=1, max_length=200)
    rag_embedding_dimensions: int = Field(default=1536, ge=1, le=4096)
    rag_embedding_batch_size: int = Field(default=32, ge=1, le=64)
    rag_embedding_max_chunks: int = Field(default=256, ge=1, le=2000)
    rag_chunk_max_chars: int = Field(default=8000, ge=128, le=16000)
    rag_retrieved_chunks: int = Field(default=5, ge=1, le=10)
    rag_context_max_chars: int = Field(default=12000, ge=1000, le=30000)
    rag_min_similarity: float = Field(default=0.2, ge=-1.0, le=1.0)
    rag_provider_timeout: float = Field(default=12.0, ge=1.0, le=60.0)
    rag_request_timeout: float = Field(default=20.0, ge=1.0, le=90.0)
    rag_provider_response_bytes: int = Field(default=2_000_000, ge=1024, le=5_000_000)
    max_files: int = 2500
    max_file_bytes: int = 500_000
    max_total_bytes: int = 25_000_000
    max_archive_bytes: int = Field(default=30_000_000, ge=100_000, le=30_000_000)
    request_timeout: float = 20.0
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
