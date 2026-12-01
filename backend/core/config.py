"""Application settings for CLARA Phase 3A Backend.

Loads configuration strictly from environment variables / local `.env` without
hardcoding secrets or model assumptions throughout the codebase.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class AppSettings(BaseSettings):
    """Unified runtime configuration for FastAPI, Ollama, embeddings, auth, and privacy."""

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = Field(default="CLARA Clinical Longitudinal Analysis API")
    app_version: str = Field(default="0.3.0-phase3a")
    app_env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    backend_host: str = Field(default="127.0.0.1", alias="BACKEND_HOST")
    backend_port: int = Field(default=8000, alias="BACKEND_PORT")
    cors_origins_raw: str = Field(
        default="http://localhost:3000,http://127.0.0.1:3000",
        alias="CORS_ORIGINS",
    )

    # Local Ollama LLM settings (never external APIs)
    llm_provider: str = Field(default="ollama", alias="LLM_PROVIDER")
    ollama_base_url: str = Field(default="http://127.0.0.1:11434", alias="OLLAMA_BASE_URL")
    ollama_model: str = Field(default="llama3.2:latest", alias="OLLAMA_MODEL")
    ollama_embedding_model: str = Field(
        default="nomic-embed-text:latest",
        alias="OLLAMA_EMBEDDING_MODEL",
    )
    ollama_num_ctx: int = Field(default=6144, ge=2048, le=32768, alias="OLLAMA_NUM_CTX")
    ollama_num_predict: int = Field(default=1024, ge=256, le=4096, alias="OLLAMA_NUM_PREDICT")
    llm_timeout_seconds: float = Field(default=60.0, alias="LLM_TIMEOUT_SECONDS")
    enable_deterministic_fallback: bool = Field(
        default=True,
        alias="ENABLE_DETERMINISTIC_FALLBACK",
    )

    # Local embedding configuration
    embedding_provider: str = Field(default="ollama", alias="EMBEDDING_PROVIDER")
    embedding_dimension: int = Field(default=768, alias="EMBEDDING_DIMENSION")

    # Phase 4C Hybrid SQL + Vector Retrieval fusion weights, thresholds, and limits
    hybrid_sql_weight: float = Field(default=0.65, alias="HYBRID_SQL_WEIGHT")
    hybrid_vector_weight: float = Field(default=0.35, alias="HYBRID_VECTOR_WEIGHT")
    hybrid_overlap_bonus: float = Field(default=0.10, alias="HYBRID_OVERLAP_BONUS")
    hybrid_vector_similarity_threshold: float = Field(
        default=0.35,
        alias="HYBRID_VECTOR_SIMILARITY_THRESHOLD",
    )
    hybrid_default_sql_limit: int = Field(default=12, alias="HYBRID_DEFAULT_SQL_LIMIT")
    hybrid_default_vector_top_k: int = Field(default=10, alias="HYBRID_DEFAULT_VECTOR_TOP_K")
    hybrid_max_fused_items: int = Field(default=24, alias="HYBRID_MAX_FUSED_ITEMS")
    hybrid_max_context_chars: int = Field(default=10000, alias="HYBRID_MAX_CONTEXT_CHARS")

    # Authentication foundation (disabled by default for local dev; enforces Bearer/X-API-Key when enabled)
    api_auth_enabled: bool = Field(default=False, alias="API_AUTH_ENABLED")
    api_auth_token: str = Field(default="", alias="API_AUTH_TOKEN")

    # Strict privacy guardrails
    allow_external_llm: bool = Field(default=False, alias="ALLOW_EXTERNAL_LLM")
    log_clinical_content: bool = Field(default=False, alias="LOG_CLINICAL_CONTENT")

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins_raw.split(",") if o.strip()]

    def safe_public_config(self) -> dict[str, Any]:
        """Return non-sensitive runtime configuration (zero secrets/tokens)."""
        return {
            "app_env": self.app_env,
            "llm_provider": self.llm_provider,
            "ollama_base_url": self.ollama_base_url,
            "ollama_model": self.ollama_model,
            "ollama_embedding_model": self.ollama_embedding_model,
            "enable_deterministic_fallback": self.enable_deterministic_fallback,
            "api_auth_enabled": self.api_auth_enabled,
            "allow_external_llm": self.allow_external_llm,
            "log_clinical_content": self.log_clinical_content,
        }


@lru_cache(maxsize=1)
def get_app_settings() -> AppSettings:
    """Return cached AppSettings instance."""
    return AppSettings()
