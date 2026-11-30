"""SQLAlchemy engine, session management, connectivity, and pgvector introspection."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from backend.db.config import DatabaseSettings, get_db_settings


def create_db_engine(
    settings: DatabaseSettings | None = None,
    *,
    database_url: str | None = None,
    echo: bool = False,
    connect_timeout: int = 5,
) -> Engine:
    """Create a configured SQLAlchemy 2.0 Engine for PostgreSQL."""
    cfg = settings or get_db_settings()
    url = database_url or cfg.build_database_url()
    connect_args: dict[str, Any] = {}
    if url.startswith("postgresql"):
        connect_args["connect_timeout"] = connect_timeout
    return create_engine(
        url,
        echo=echo,
        pool_pre_ping=True,
        connect_args=connect_args,
        future=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a session factory bound to an engine."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


@contextmanager
def get_db_session(engine: Engine | None = None) -> Iterator[Session]:
    """Transactional session context manager with automatic rollback on exception."""
    local_engine = engine or create_db_engine()
    factory = create_session_factory(local_engine)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
        if engine is None:
            local_engine.dispose()


def check_db_connection(engine: Engine) -> dict[str, Any]:
    """Verify PostgreSQL connectivity and return server version metadata (no credentials)."""
    with engine.connect() as conn:
        version_str = conn.execute(text("SELECT version();")).scalar_one()
        current_db = conn.execute(text("SELECT current_database();")).scalar_one()
        current_user = conn.execute(text("SELECT current_user;")).scalar_one()
    return {
        "connected": True,
        "database": str(current_db),
        "user": str(current_user),
        "server_version": str(version_str),
    }


def check_pgvector_status(engine: Engine) -> dict[str, Any]:
    """Accurately inspect whether pgvector is available and enabled on the PostgreSQL server."""
    with engine.connect() as conn:
        avail_row = conn.execute(
            text(
                "SELECT default_version, installed_version "
                "FROM pg_available_extensions WHERE name = 'vector';"
            )
        ).first()

        ext_row = conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector';")
        ).first()

        col_type_row = conn.execute(
            text(
                "SELECT udt_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'clinical_embeddings' "
                "AND column_name = 'embedding';"
            )
        ).first()

    available = avail_row is not None
    enabled = ext_row is not None
    return {
        "available_on_server": available,
        "available_version": str(avail_row[0]) if avail_row and avail_row[0] else None,
        "enabled_in_database": enabled,
        "enabled_version": str(ext_row[0]) if ext_row and ext_row[0] else None,
        "clinical_embeddings_vector_column_type": str(col_type_row[0]) if col_type_row else None,
    }
