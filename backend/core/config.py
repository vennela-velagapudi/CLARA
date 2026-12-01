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
    ollama_num_ctx: int = Field(default=4096, ge=2048, le=32768, alias="OLLAMA_NUM_CTX")
    ollama_num_predict: int = Field(default=700, ge=128, le=4096, alias="OLLAMA_NUM_PREDICT")
    ollama_qa_num_predict: int = Field(
        default=700,
        ge=256,
        le=2048,
        alias="OLLAMA_QA_NUM_PREDICT",
    )
    ollama_handoff_num_predict: int = Field(
        default=768,
        ge=256,
        le=2048,
        alias="OLLAMA_HANDOFF_NUM_PREDICT",
    )
    ollama_keep_alive: str = Field(default="15m", alias="OLLAMA_KEEP_ALIVE")
    llm_connect_timeout_seconds: float = Field(
        default=10.0,
        ge=1.0,
        le=60.0,
        alias="LLM_CONNECT_TIMEOUT_SECONDS",
    )
    llm_timeout_seconds: float = Field(default=90.0, alias="LLM_TIMEOUT_SECONDS")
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
    hybrid_default_sql_limit: int = Field(default=8, alias="HYBRID_DEFAULT_SQL_LIMIT")
    hybrid_default_vector_top_k: int = Field(default=6, alias="HYBRID_DEFAULT_VECTOR_TOP_K")
    hybrid_max_fused_items: int = Field(default=10, alias="HYBRID_MAX_FUSED_ITEMS")
    hybrid_max_context_chars: int = Field(default=3600, alias="HYBRID_MAX_CONTEXT_CHARS")

    # Authentication foundation (Phase 6A clinician JWT + refresh-session auth)
    api_auth_enabled: bool = Field(default=False, alias="API_AUTH_ENABLED")
    api_auth_token: str = Field(default="", alias="API_AUTH_TOKEN")
    jwt_secret_key: str = Field(default="", alias="JWT_SECRET_KEY")
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    jwt_issuer: str = Field(default="clara-local-api", alias="JWT_ISSUER")
    jwt_audience: str = Field(default="clara-web-client", alias="JWT_AUDIENCE")
    access_token_expire_minutes: int = Field(
        default=15,
        ge=1,
        le=60,
        alias="ACCESS_TOKEN_EXPIRE_MINUTES",
    )
    refresh_token_expire_days: int = Field(
        default=7,
        ge=1,
        le=30,
        alias="REFRESH_TOKEN_EXPIRE_DAYS",
    )
    auth_max_failed_logins: int = Field(
        default=5,
        ge=3,
        le=20,
        alias="AUTH_MAX_FAILED_LOGINS",
    )
    auth_lockout_minutes: int = Field(
        default=15,
        ge=1,
        le=1440,
        alias="AUTH_LOCKOUT_MINUTES",
    )

    # Phase 6D HttpOnly refresh cookie & double-submit CSRF settings
    auth_refresh_cookie_name: str = Field(
        default="clara_refresh_token",
        alias="AUTH_REFRESH_COOKIE_NAME",
    )
    auth_csrf_cookie_name: str = Field(
        default="clara_csrf_token",
        alias="AUTH_CSRF_COOKIE_NAME",
    )
    auth_cookie_path: str = Field(
        default="/api/v1/auth",
        alias="AUTH_COOKIE_PATH",
    )
    auth_cookie_samesite: str = Field(
        default="lax",
        alias="AUTH_COOKIE_SAMESITE",
    )
    auth_cookie_secure: bool | None = Field(
        default=None,
        alias="AUTH_COOKIE_SECURE",
    )

    # Phase 6E Audit Logging, Shared Rate Limiting & Security Headers
    audit_fail_closed_critical: bool = Field(
        default=True,
        alias="AUDIT_FAIL_CLOSED_CRITICAL",
    )
    rate_limit_enabled: bool = Field(
        default=True,
        alias="RATE_LIMIT_ENABLED",
    )
    rate_limit_fail_closed: bool = Field(
        default=True,
        alias="RATE_LIMIT_FAIL_CLOSED",
    )
    rate_limit_login_per_minute: int = Field(
        default=10,
        ge=1,
        le=1000,
        alias="RATE_LIMIT_LOGIN_PER_MINUTE",
    )
    rate_limit_login_ip_per_minute: int = Field(
        default=60,
        ge=1,
        le=5000,
        alias="RATE_LIMIT_LOGIN_IP_PER_MINUTE",
    )
    rate_limit_refresh_per_minute: int = Field(
        default=30,
        ge=1,
        le=1000,
        alias="RATE_LIMIT_REFRESH_PER_MINUTE",
    )
    rate_limit_password_change_per_hour: int = Field(
        default=10,
        ge=1,
        le=500,
        alias="RATE_LIMIT_PASSWORD_CHANGE_PER_HOUR",
    )
    rate_limit_register_per_hour: int = Field(
        default=20,
        ge=1,
        le=500,
        alias="RATE_LIMIT_REGISTER_PER_HOUR",
    )
    auto_assign_demo_patients_on_signup: bool = Field(
        default=True,
        alias="AUTO_ASSIGN_DEMO_PATIENTS_ON_SIGNUP",
    )
    rate_limit_admin_write_per_minute: int = Field(
        default=60,
        ge=1,
        le=1000,
        alias="RATE_LIMIT_ADMIN_WRITE_PER_MINUTE",
    )
    rate_limit_clinical_ai_per_minute: int = Field(
        default=30,
        ge=1,
        le=1000,
        alias="RATE_LIMIT_CLINICAL_AI_PER_MINUTE",
    )
    rate_limit_retrieval_per_minute: int = Field(
        default=60,
        ge=1,
        le=1000,
        alias="RATE_LIMIT_RETRIEVAL_PER_MINUTE",
    )
    security_hsts_max_age: int = Field(
        default=31536000,
        ge=0,
        alias="SECURITY_HSTS_MAX_AGE",
    )

    # Strict privacy guardrails
    allow_external_llm: bool = Field(default=False, alias="ALLOW_EXTERNAL_LLM")
    log_clinical_content: bool = Field(default=False, alias="LOG_CLINICAL_CONTENT")

    _ALLOWED_DEV_ENVS: tuple[str, ...] = ("development", "dev", "local", "test")
    _ALLOWED_JWT_ALGS: tuple[str, ...] = ("HS256", "HS384", "HS512")
    _ALLOWED_SAMESITE: tuple[str, ...] = ("lax", "strict", "none")
    _PLACEHOLDER_SECRET_MARKERS: tuple[str, ...] = (
        "change_me",
        "changeme",
        "replace_me",
        "your_secret",
        "your-secret",
        "example",
        "placeholder",
        "insecure",
    )

    @property
    def is_local_dev_env(self) -> bool:
        return self.app_env.strip().lower() in self._ALLOWED_DEV_ENVS

    @property
    def effective_cookie_secure(self) -> bool:
        if self.auth_cookie_secure is not None:
            return self.auth_cookie_secure
        return not self.is_local_dev_env

    @property
    def effective_cookie_samesite(self) -> str:
        return self.auth_cookie_samesite.strip().lower()

    @property
    def has_valid_jwt_secret(self) -> bool:
        secret = self.jwt_secret_key.strip()
        if len(secret) < 32:
            return False
        lowered = secret.lower()
        return not any(marker in lowered for marker in self._PLACEHOLDER_SECRET_MARKERS)

    def validate_security_posture(self) -> None:
        """Fail closed at startup on insecure production, cookie, CORS, or JWT configuration."""
        if self.jwt_algorithm not in self._ALLOWED_JWT_ALGS:
            raise RuntimeError(
                f"Unsupported JWT_ALGORITHM '{self.jwt_algorithm}'. "
                f"Allowed algorithms: {', '.join(self._ALLOWED_JWT_ALGS)}."
            )

        if self.effective_cookie_samesite not in self._ALLOWED_SAMESITE:
            raise RuntimeError(
                f"Unsupported AUTH_COOKIE_SAMESITE '{self.auth_cookie_samesite}'. "
                f"Allowed values: {', '.join(self._ALLOWED_SAMESITE)}."
            )

        if "*" in self.cors_origins:
            raise RuntimeError(
                "Wildcard '*' is forbidden in CORS_ORIGINS when credentialed cookies are enabled."
            )

        if not self.is_local_dev_env:
            if not self.api_auth_enabled:
                raise RuntimeError(
                    "Refusing to start CLARA in a non-development environment with "
                    "API_AUTH_ENABLED=false. Enable authentication before startup."
                )
            if not self.has_valid_jwt_secret:
                raise RuntimeError(
                    "Refusing to start CLARA in a non-development environment without a "
                    "strong JWT_SECRET_KEY (at least 32 non-placeholder characters)."
                )
            if not self.effective_cookie_secure:
                raise RuntimeError(
                    "Refusing to start CLARA in a non-development environment with "
                    "AUTH_COOKIE_SECURE=false. Refresh cookies must require HTTPS in production."
                )

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins_raw.split(",") if o.strip()]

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
            "jwt_auth_configured": self.has_valid_jwt_secret,
            "access_token_expire_minutes": self.access_token_expire_minutes,
            "refresh_token_expire_days": self.refresh_token_expire_days,
            "allow_external_llm": self.allow_external_llm,
            "log_clinical_content": self.log_clinical_content,
            "audit_logging_enabled": True,
            "rate_limit_enabled": self.rate_limit_enabled,
        }


@lru_cache(maxsize=1)
def get_app_settings() -> AppSettings:
    """Return cached AppSettings instance."""
    return AppSettings()
