"""FastAPI dependency providers for database sessions and local Ollama client."""

from __future__ import annotations

from collections.abc import Iterator

from fastapi import Depends, Request
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from backend.core.config import AppSettings, get_app_settings
from backend.db.session import create_session_factory
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.embeddings import EmbeddingProvider, OllamaEmbeddingProvider


def get_db_engine(request: Request) -> Engine:
    """Return the application-scoped SQLAlchemy Engine initialized during lifespan."""
    return request.app.state.db_engine


def get_db_session_dep(engine: Engine = Depends(get_db_engine)) -> Iterator[Session]:
    """Provide a read/transactional SQLAlchemy Session per HTTP request."""
    factory = create_session_factory(engine)
    session = factory()
    try:
        yield session
    finally:
        session.close()


def get_ollama_client(
    settings: AppSettings = Depends(get_app_settings),
) -> OllamaClient:
    """Provide a configured local OllamaClient instance."""
    return OllamaClient(settings=settings)


def get_embedding_provider(
    settings: AppSettings = Depends(get_app_settings),
) -> EmbeddingProvider:
    """Provide a configured local-only EmbeddingProvider (Ollama nomic-embed-text)."""
    return OllamaEmbeddingProvider(settings=settings)
