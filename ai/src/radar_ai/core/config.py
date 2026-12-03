from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_file_encoding="utf-8",
        secrets_dir=Path("/run/secrets") if Path("/run/secrets").is_dir() else None,
        extra="ignore",
        hide_input_in_errors=True,
    )
    ai_app_name: str = "Molecular Radar AI"
    ai_host: str = "127.0.0.1"
    ai_port: int = 8001
    ai_service_token: SecretStr = Field(min_length=32)
    ai_provider: str = "groq-tavily"
    groq_api_key: SecretStr | None = None
    tavily_api_key: SecretStr | None = None
    ai_primary_model: str = "qwen/qwen3.8-27b"
    ai_fast_model: str = "openai/gpt-oss-20b"
    ai_complex_model: str = "openai/gpt-oss-120b"
    ai_embedding_model: str = "bge-m3"
    ai_embeddings_enabled: bool = False
    ai_tavily_daily_limit: int = Field(default=30, ge=1, le=1000)
    ai_timeout_seconds: float = Field(default=120, gt=0, le=300)
    ai_max_iterations: int = Field(default=10, ge=1, le=30)
    ai_max_tool_calls: int = Field(default=8, ge=0, le=30)
    ai_max_requests_per_run: int = Field(default=40, ge=1)
    ai_max_tokens_per_run: int = Field(default=40000, ge=1000)
    ai_concurrency: int = Field(default=1, ge=1, le=4)
    ai_tpm: int = Field(default=8000, ge=1000)
    ai_rpm: int = Field(default=30, ge=1)
    ai_rpd: int = Field(default=1000, ge=1)
    ai_tpd: int = Field(default=200000, ge=1000)
    ai_max_output_tokens: int = Field(default=1800, ge=256, le=4000)
    ai_max_context_bytes: int = Field(default=14000, ge=1000, le=40000)
    ai_response_cache_enabled: bool = True
    ai_response_cache_size: int = Field(default=64, ge=1, le=1024)
    ai_response_cache_ttl_seconds: float = Field(default=1800, gt=0, le=86400)
    ai_compact_evidence: bool = True
    ai_docs_enabled: bool = False
