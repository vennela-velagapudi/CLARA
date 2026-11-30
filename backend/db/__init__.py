"""CLARA Database Layer (SQLAlchemy 2.0, PostgreSQL, pgvector-ready)."""

from backend.db.config import DatabaseSettings, get_db_settings
from backend.db.models import Base
from backend.db.session import (
    check_db_connection,
    check_pgvector_status,
    create_db_engine,
    get_db_session,
)

__all__ = [
    "Base",
    "DatabaseSettings",
    "check_db_connection",
    "check_pgvector_status",
    "create_db_engine",
    "get_db_session",
    "get_db_settings",
]
