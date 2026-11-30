#!/usr/bin/env python3
"""Initialize or upgrade the CLARA PostgreSQL schema using Alembic migrations."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.db.session import check_db_connection, check_pgvector_status, create_db_engine


def run_alembic_upgrade(revision: str = "head") -> None:
    """Run Alembic upgrade to target revision."""
    alembic_cfg = Config(str(REPO_ROOT / "alembic.ini"))
    command.upgrade(alembic_cfg, revision)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Alembic migrations and inspect PostgreSQL / pgvector status."
    )
    parser.add_argument(
        "--revision",
        default="head",
        help="Target Alembic revision (default: head).",
    )
    args = parser.parse_args(argv)

    engine = create_db_engine()
    try:
        conn_info = check_db_connection(engine)
        print(f"Connected to database : {conn_info['database']} (user: {conn_info['user']})")
        print(f"PostgreSQL server     : {conn_info['server_version']}")

        run_alembic_upgrade(args.revision)
        print(f"Alembic upgrade       : {args.revision} (complete)")

        pgvec = check_pgvector_status(engine)
        print(f"pgvector available    : {pgvec['available_on_server']}")
        print(f"pgvector enabled      : {pgvec['enabled_in_database']}")
        print(f"embeddings col type   : {pgvec['clinical_embeddings_vector_column_type']}")
    finally:
        engine.dispose()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
