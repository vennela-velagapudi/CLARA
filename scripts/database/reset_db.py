#!/usr/bin/env python3
"""Safe local development database reset helper (Alembic downgrade base -> upgrade head).

Refuses to run against non-local database hosts as a safety guardrail.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.db.config import get_db_settings

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Safely reset the local CLARA PostgreSQL development database via Alembic."
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Confirm destructive reset of the local development schema.",
    )
    args = parser.parse_args(argv)

    settings = get_db_settings()
    if settings.postgres_host.lower() not in LOCAL_HOSTS:
        print(
            f"Refusing to reset non-local database host: {settings.postgres_host}",
            file=sys.stderr,
        )
        return 1

    if not args.yes:
        print("Pass --yes to confirm resetting the local development database.", file=sys.stderr)
        return 1

    alembic_cfg = Config(str(REPO_ROOT / "alembic.ini"))
    command.downgrade(alembic_cfg, "base")
    command.upgrade(alembic_cfg, "head")
    print(f"Local database '{settings.postgres_db}' reset cleanly to Alembic head.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
