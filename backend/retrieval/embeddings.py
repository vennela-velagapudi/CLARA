"""Replaceable local embedding provider interface and honest pgvector status helper.

Phase 3A architectural boundaries:
- Local embedding models ONLY (e.g., Ollama `nomic-embed-text:latest` or local
  Sentence Transformers). Never sends clinical records to external APIs.
- Native Windows PostgreSQL 16 currently does NOT have `pgvector` installed;
  `clinical_embeddings.embedding` is a `DOUBLE PRECISION[]` (`_float8`) placeholder.
- Production vector similarity search is intentionally NOT implemented until
  verified `pgvector` storage and authorized clinical text sources are available.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import Engine

from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import LLMServiceError
from backend.db.session import check_pgvector_status

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True)
class VectorStorageStatus:
    """Honest status report for vector-search readiness."""

    pgvector_available: bool
    pgvector_available_version: str | None
    pgvector_enabled: bool
    pgvector_enabled_version: str | None
    embedding_column_type: str | None
    vector_search_ready: bool
    reason: str


def inspect_vector_storage_status(engine: Engine) -> VectorStorageStatus:
    """Inspect PostgreSQL honestly; never claim vector search is ready without pgvector."""
    pgv = check_pgvector_status(engine)
    available = bool(pgv["available_on_server"])
    available_ver = pgv.get("available_version")
    enabled = bool(pgv["enabled_in_database"])
    enabled_ver = pgv.get("enabled_version")
    col_type = pgv["clinical_embeddings_vector_column_type"]
    ready = available and enabled and col_type == "vector"

    if ready:
        ver_str = f" {enabled_ver}" if enabled_ver else ""
        reason = (
            f"pgvector{ver_str} extension is enabled and clinical_embeddings.embedding "
            "uses native vector(768) storage."
        )
    elif available and enabled:
        reason = (
            "pgvector extension is enabled, but clinical_embeddings.embedding is still "
            f"{col_type}; run Alembic migration 0003_enable_pgvector_768 to upgrade to vector(768)."
        )
    else:
        reason = (
            "pgvector is not installed/enabled on the active PostgreSQL server; "
            "clinical_embeddings.embedding is a DOUBLE PRECISION[] placeholder, not a vector index."
        )

    return VectorStorageStatus(
        pgvector_available=available,
        pgvector_available_version=available_ver,
        pgvector_enabled=enabled,
        pgvector_enabled_version=enabled_ver,
        embedding_column_type=col_type,
        vector_search_ready=ready,
        reason=reason,
    )


class EmbeddingProvider(ABC):
    """Replaceable interface for local text embedding providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Identifier for the local embedding runtime."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Configured local embedding model name."""

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate dense vector embeddings locally (never via external cloud APIs)."""


class OllamaEmbeddingProvider(EmbeddingProvider):
    """Local Ollama embedding client (`POST /api/embed`)."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or get_app_settings()
        self._external_client = http_client

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self.settings.ollama_embedding_model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        parsed = urlparse(self.settings.ollama_base_url)
        host = (parsed.hostname or "").lower()
        if not self.settings.allow_external_llm and host not in _LOCAL_HOSTS:
            raise LLMServiceError(
                "External embedding endpoints are blocked when ALLOW_EXTERNAL_LLM=false.",
                code="external_embedding_blocked",
            )

        url = f"{self.settings.ollama_base_url.rstrip('/')}/api/embed"
        payload: dict[str, Any] = {
            "model": self.model_name,
            "input": texts,
        }

        try:
            if self._external_client is not None:
                resp = self._external_client.post(url, json=payload, timeout=self.settings.llm_timeout_seconds)
            else:
                with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
                    resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        except httpx.TimeoutException:
            raise LLMServiceError("Local Ollama embedding request timed out.", code="embedding_timeout") from None
        except httpx.RequestError:
            raise LLMServiceError("Unable to connect to local Ollama embedding service.", code="embedding_unreachable") from None
        except httpx.HTTPStatusError as exc:
            raise LLMServiceError(
                f"Local Ollama embedding service returned HTTP {exc.response.status_code}.",
                code="embedding_http_error",
            ) from None

        embeddings = data.get("embeddings")
        if not isinstance(embeddings, list) or len(embeddings) != len(texts):
            raise LLMServiceError(
                "Local Ollama embedding service returned an unexpected embedding payload.",
                code="embedding_invalid_response",
            )
        return embeddings
