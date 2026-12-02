from pathlib import Path
from typing import Literal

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
    ai_provider: str = "qwen-perplexity"
    qwen_api_key: SecretStr | None = None
    perplexity_api_key: SecretStr | None = None
    qwen_base_url: str = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
    perplexity_mode: Literal["agent", "search"] = "search"
    perplexity_effort: str = "fast"
    ai_primary_model: str = "qwen3.5-plus"
    ai_fast_model: str = "qwen3.5-flash"
    qwen_embedding_model: str = "text-embedding-v4"
    ai_timeout_seconds: float = Field(default=120, gt=0, le=300)
    ai_max_iterations: int = Field(default=10, ge=1, le=30)
    ai_max_tool_calls: int = Field(default=8, ge=0, le=30)
    ai_max_requests_per_run: int = Field(default=40, ge=1)
    ai_max_tokens_per_run: int = Field(default=40000, ge=1000)
    ai_concurrency: int = Field(default=1, ge=1, le=4)
    ai_tpm: int = Field(default=16000, ge=1000)
    ai_rpm: int = Field(default=30, ge=1)
    ai_rpd: int = Field(default=1000, ge=1)
    ai_tpd: int = Field(default=200000, ge=1000)
    ai_max_output_tokens: int = Field(default=1800, ge=256, le=4000)
    ai_max_context_bytes: int = Field(default=14000, ge=1000, le=40000)
    ai_docs_enabled: bool = False
