"""Secure interactive CLI utility for seeding local CLARA clinician accounts.

Security guarantees:
- Never hardcodes passwords or default credentials in source code.
- Never accepts plaintext passwords as CLI arguments (avoiding shell-history exposure).
- Prompts securely via `getpass.getpass()` (or reads from a caller-specified env var via
  `--password-env` for controlled local automation).
- Enforces CLARA's strong password policy and stores only Argon2id password hashes.
- Prints only non-sensitive account metadata (never passwords or password hashes).

Example usage:
    .venv\\Scripts\\python.exe scripts/auth/seed_local_users.py \\
        --email dr.patel@clara-hospital.org \\
        --full-name "Dr. Maya Patel" \\
        --role doctor \\
        --department "Internal Medicine"
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.core.auth_crypto import PasswordPolicyError, hash_password  # noqa: E402
from backend.db.models import User  # noqa: E402
from backend.db.session import create_db_engine, create_session_factory  # noqa: E402

ALLOWED_ROLES = ("doctor", "admin", "auditor")


def _prompt_password(password_env: str | None) -> str:
    if password_env:
        val = os.getenv(password_env, "")
        if not val:
            raise SystemExit(f"Environment variable '{password_env}' is empty or unset.")
        return val

    first = getpass.getpass("Enter clinician password (min 12 chars, upper/lower/digit/symbol): ")
    second = getpass.getpass("Confirm clinician password: ")
    if first != second:
        raise SystemExit("Error: Passwords do not match.")
    return first


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Create or update a local CLARA clinician account using Argon2id hashing.",
    )
    parser.add_argument("--email", required=True, help="Unique clinician email address.")
    parser.add_argument("--full-name", required=True, help="Clinician full display name.")
    parser.add_argument(
        "--role",
        default="doctor",
        choices=ALLOWED_ROLES,
        help="Account role (default: doctor).",
    )
    parser.add_argument(
        "--department",
        default=None,
        help="Optional clinical department (e.g., 'Internal Medicine', 'ICU').",
    )
    parser.add_argument(
        "--inactive",
        action="store_true",
        help="Create or update the account in an inactive state.",
    )
    parser.add_argument(
        "--update-existing",
        action="store_true",
        help="Update an existing account with matching email instead of failing.",
    )
    parser.add_argument(
        "--password-env",
        default=None,
        help=(
            "Optional environment variable name containing the password for non-interactive "
            "local automation. Do NOT pass plaintext passwords on the command line."
        ),
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()

    try:
        validated = validate_email(args.email.strip(), check_deliverability=False)
        normalized_email = validated.normalized.lower()
    except EmailNotValidError as exc:
        print(f"Invalid email address: {exc}", file=sys.stderr)
        return 2

    full_name = args.full_name.strip()
    if not full_name:
        print("Error: --full-name must not be empty.", file=sys.stderr)
        return 2

    department = args.department.strip() if args.department else None
    is_active = not args.inactive

    password = _prompt_password(args.password_env)
    try:
        password_hash = hash_password(password)
    except PasswordPolicyError as exc:
        print(f"Password policy error: {exc}", file=sys.stderr)
        return 2
    finally:
        # Avoid retaining plaintext longer than necessary
        password = ""

    engine = create_db_engine()
    session_factory = create_session_factory(engine)

    try:
        with session_factory() as db:
            existing = db.execute(
                select(User).where(User.email == normalized_email)
            ).scalar_one_or_none()

            if existing is not None:
                if not args.update_existing:
                    print(
                        f"Account already exists for '{normalized_email}' (user_id={existing.user_id}). "
                        "Re-run with --update-existing to update it.",
                        file=sys.stderr,
                    )
                    return 1
                existing.full_name = full_name
                existing.role = args.role
                existing.department = department
                existing.is_active = is_active
                existing.password_hash = password_hash
                existing.failed_login_attempts = 0
                existing.locked_until = None
                db.commit()
                db.refresh(existing)
                print(
                    f"Updated clinician account: user_id={existing.user_id}, "
                    f"email={existing.email}, role={existing.role}, "
                    f"department={existing.department or 'N/A'}, is_active={existing.is_active}"
                )
                return 0

            user = User(
                email=normalized_email,
                full_name=full_name,
                password_hash=password_hash,
                role=args.role,
                department=department,
                is_active=is_active,
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            print(
                f"Created clinician account: user_id={user.user_id}, "
                f"email={user.email}, role={user.role}, "
                f"department={user.department or 'N/A'}, is_active={user.is_active}"
            )
            return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
