"""Database configuration loaded strictly from environment variables / local .env.

Never hardcodes real database passwords or credentials.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


class DatabaseSettings(BaseSettings):
    """PostgreSQL and local dataset path settings sourced from environment / .env."""

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    postgres_host: str = Field(default="localhost", alias="POSTGRES_HOST")
    postgres_port: int = Field(default=5432, alias="POSTGRES_PORT")
    postgres_db: str = Field(default="clara_db", alias="POSTGRES_DB")
    postgres_user: str = Field(default="clara_user", alias="POSTGRES_USER")
    postgres_password: str = Field(default="", alias="POSTGRES_PASSWORD")
    database_url: str | None = Field(default=None, alias="DATABASE_URL")

    clara_processed_dir: str = Field(default="data/processed", alias="CLARA_PROCESSED_DIR")
    embedding_model: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2",
        alias="EMBEDDING_MODEL",
    )
    embedding_dimension: int = Field(default=384, alias="EMBEDDING_DIMENSION")

    def build_database_url(self) -> str:
        """Return explicit DATABASE_URL or construct one safely from POSTGRES_* env vars."""
        if self.database_url:
            return self.database_url
        encoded_user = quote_plus(self.postgres_user)
        encoded_pass = quote_plus(self.postgres_password)
        return (
            f"postgresql+psycopg://{encoded_user}:{encoded_pass}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    def safe_connection_summary(self) -> dict[str, object]:
        """Return non-sensitive connection metadata (never includes passwords)."""
        return {
            "host": self.postgres_host,
            "port": self.postgres_port,
            "database": self.postgres_db,
            "user": self.postgres_user,
            "driver": "postgresql+psycopg",
        }

    def resolved_processed_dir(self) -> Path:
        path = Path(self.clara_processed_dir)
        if not path.is_absolute():
            path = (REPO_ROOT / path).resolve()
        return path


@lru_cache(maxsize=1)
def get_db_settings() -> DatabaseSettings:
    """Return cached DatabaseSettings instance."""
    return DatabaseSettings()
