from pathlib import Path
from urllib.parse import quote

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[3]
SECRETS_DIR = Path("/run/secrets")


def database_secret_settings() -> dict[str, str]:
    """Compose database credentials; local DATABASE_URL still takes precedence."""
    path = SECRETS_DIR / "postgres_password"
    if not path.is_file():
        return {}
    password = path.read_text(encoding="utf-8").strip()
    if not password:
        raise ValueError("Database credential is empty.")
    encoded = quote(password, safe="")
    return {"database_url": f"postgresql+psycopg://radar:{encoded}@db:5432/molecule_radar"}



class Settings(BaseSettings):
    """Application settings."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        secrets_dir=SECRETS_DIR if SECRETS_DIR.is_dir() else None,
        case_sensitive=False,
        hide_input_in_errors=True,
    )

    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings,
        file_secret_settings,
    ):
        return (
            init_settings, env_settings, dotenv_settings,
            database_secret_settings, file_secret_settings,
        )

    # Application
    app_name: str = "Molecular Radar API"
    app_description: str = "API for the Molecular Radar application"
    app_version: str = "3.5.0"
    debug: bool = False
    api_prefix: str = "/api/v1"

    # Database
    database_url: str = Field(min_length=1, repr=False)
    db_echo: bool = False
    db_pool_size: int = Field(default=5, gt=0)
    db_max_overflow: int = Field(default=10, ge=0)
    db_pool_pre_ping: bool = True

    # CORS
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )
    # Authentication. Never fall back to a public or fixed signing secret.
    jwt_secret_key: SecretStr = Field(min_length=32, repr=False)
    jwt_audience: str = Field(default="molecular-radar", min_length=1, max_length=128)
    access_token_expire_minutes: int = Field(default=60, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=30)
    docs_enabled: bool = False

    # Redis / durable task queue. Password and URL are excluded from repr.
    redis_host: str = "127.0.0.1"
    redis_port: int = Field(default=6379, ge=1, le=65535)
    redis_db: int = Field(default=0, ge=0)
    redis_password: SecretStr | None = Field(default=None, repr=False)
    redis_url: SecretStr | None = Field(default=None, repr=False)
    redis_connect_timeout: float = Field(default=3, gt=0)
    redis_command_timeout: float = Field(default=5, gt=1)
    queue_name: str = Field(default="radar:runs", min_length=1)
    queue_group: str = Field(default="radar-workers", min_length=1)
    job_timeout: int = Field(default=900, ge=1)
    job_max_tries: int = Field(default=3, ge=1, le=10)
    job_retry_window_seconds: int = Field(default=3600, ge=1)
    retry_base_seconds: float = Field(default=5, gt=0)
    retry_cap_seconds: float = Field(default=120, gt=0)
    heartbeat_interval_seconds: int = Field(default=15, ge=1)
    heartbeat_expire_seconds: int = Field(default=90, ge=3)
    reconcile_interval_seconds: int = Field(default=15, ge=1)
    pending_requeue_seconds: int = Field(default=120, ge=1)
    reconcile_batch_size: int = Field(default=100, ge=1, le=1000)
    pipeline_factory: str = ""
    queue_smoke_enabled: bool = False

    # Production release pipeline. AI remains optional; the key stays in AI Service.
    ai_service_url: str = "http://127.0.0.1:8001"
    ai_service_token: SecretStr | None = Field(default=None, repr=False)
    pipeline_manifest: str = ""
    pipeline_offline: bool = False
    # Labeled control set; when set, each release of that disease reports statistics.quality.
    pipeline_benchmark: str = ""
    pipeline_ncbi_email: str = ""
    pipeline_record_limit: int = Field(default=250, ge=1, le=1000)
    pipeline_source_requests: int = Field(default=100, ge=1, le=500)
    pipeline_agent_mode: bool = True
    pipeline_live_budget_seconds: int = Field(default=600, ge=60, le=1800)
    pipeline_max_quota_wait_seconds: int = Field(default=65, ge=1, le=180)
    pipeline_gap_search: bool = True
    pipeline_agent_candidates: int = Field(default=3, ge=1, le=5)
    pipeline_browser_search: bool = True
    pipeline_embedding_model: str = "bge-m3"
    pipeline_rag_enabled: bool = False
    pipeline_ai_document_limit: int = Field(default=12, ge=-1)
    pipeline_ai_max_requests: int = Field(default=40, ge=1)
    pipeline_ai_max_tokens: int = Field(default=40000, ge=1000)
    pipeline_ai_max_tools: int = Field(default=8, ge=0, le=30)
    pipeline_ai_timeout: float = Field(default=135, gt=0, le=180)
    metrics_host: str = "127.0.0.1"
    api_metrics_port: int = Field(default=9101, ge=0, le=65535)
    worker_metrics_port: int = Field(default=9102, ge=0, le=65535)
    reconciler_metrics_port: int = Field(default=9103, ge=0, le=65535)

    @model_validator(mode="after")
    def validate_queue(self):
        if self.heartbeat_expire_seconds <= 2 * self.heartbeat_interval_seconds:
            raise ValueError("Heartbeat expiry must exceed twice its interval.")
        if self.retry_cap_seconds < self.retry_base_seconds:
            raise ValueError("Retry cap must be >= base.")
        if self.job_retry_window_seconds < self.job_timeout:
            raise ValueError("Retry window must be >= task timeout.")
        ports = [
            p
            for p in (
                self.api_metrics_port,
                self.worker_metrics_port,
                self.reconciler_metrics_port,
            )
            if p
        ]
        if len(ports) != len(set(ports)):
            raise ValueError("Metrics ports must differ.")
        return self

    @field_validator("jwt_secret_key")
    @classmethod
    def validate_jwt_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode("utf-8")) < 32:
            raise ValueError("JWT secret must be at least 32 bytes.")
        return value


settings = Settings()
