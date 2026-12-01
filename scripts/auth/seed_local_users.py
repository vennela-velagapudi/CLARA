"""Secure interactive CLI utility for provisioning and managing local CLARA clinician accounts.

Security guarantees:
- Never hardcodes passwords or default credentials in source code.
- Never accepts plaintext passwords as CLI arguments (avoiding shell-history exposure).
- Prompts securely via `getpass.getpass()` (or reads from a caller-specified env var via
  `--password-env` for controlled local automation).
- Enforces CLARA's strong password policy and stores only Argon2id password hashes.
- Immediately revokes active `auth_sessions` on password reset or account deactivation.
- Prints only non-sensitive account metadata (never passwords or password hashes).

Example usage:
    # Create initial administrator
    .venv\\Scripts\\python.exe scripts/auth/seed_local_users.py \\
        --email admin@clara-hospital.org \\
        --full-name "CLARA Administrator" \\
        --role admin \\
        --department "Clinical Informatics"

    # Create doctor account
    .venv\\Scripts\\python.exe scripts/auth/seed_local_users.py \\
        --email dr.patel@clara-hospital.org \\
        --full-name "Dr. Maya Patel" \\
        --role doctor \\
        --department "Internal Medicine"

    # Reset an existing user's password (revokes active sessions and clears lockout)
    .venv\\Scripts\\python.exe scripts/auth/seed_local_users.py \\
        --email dr.patel@clara-hospital.org \\
        --reset-password

    # Deactivate an account (revokes active sessions immediately)
    .venv\\Scripts\\python.exe scripts/auth/seed_local_users.py \\
        --email dr.patel@clara-hospital.org \\
        --deactivate
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.core.auth_crypto import PasswordPolicyError, hash_password  # noqa: E402
from backend.db.models import AuthSession, User  # noqa: E402
from backend.db.session import create_db_engine, create_session_factory  # noqa: E402
from backend.services.assignment_provisioning import assign_all_demo_patients_to_doctor  # noqa: E402

ALLOWED_ROLES = ("doctor", "admin", "auditor")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _revoke_active_sessions(db: Session, *, user_id: int, reason: str, now: datetime) -> int:
    sessions = db.execute(
        select(AuthSession).where(
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
        )
    ).scalars().all()
    for sess in sessions:
        sess.revoked_at = now
        sess.revocation_reason = reason
    return len(sessions)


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


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Provision, reset password, or activate/deactivate a local CLARA clinician account "
            "using Argon2id hashing."
        ),
    )
    parser.add_argument("--email", required=True, help="Unique clinician email address.")
    parser.add_argument(
        "--full-name",
        default=None,
        help="Clinician full display name (required when creating a new account).",
    )
    parser.add_argument(
        "--role",
        default="doctor",
        choices=ALLOWED_ROLES,
        help="Account role for account creation or --update-existing (default: doctor).",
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
        "--reset-password",
        action="store_true",
        help="Reset password for an existing account, clear lockout, and revoke active sessions.",
    )
    parser.add_argument(
        "--deactivate",
        action="store_true",
        help="Deactivate an existing account and immediately revoke all active sessions.",
    )
    parser.add_argument(
        "--activate",
        action="store_true",
        help="Activate an existing account and clear temporary lockout state.",
    )
    parser.add_argument(
        "--password-env",
        default=None,
        help=(
            "Optional environment variable name containing the password for non-interactive "
            "local automation. Do NOT pass plaintext passwords on the command line."
        ),
    )
    return parser.parse_args(argv)


def run_cli(argv: list[str] | None = None, *, session_factory=None) -> int:
    args = _parse_args(argv)

    mode_flags = sum(bool(x) for x in (args.reset_password, args.deactivate, args.activate))
    if mode_flags > 1:
        print(
            "Error: Choose only one of --reset-password, --deactivate, or --activate.",
            file=sys.stderr,
        )
        return 2

    try:
        validated = validate_email(args.email.strip(), check_deliverability=False)
        normalized_email = validated.normalized.lower()
    except EmailNotValidError as exc:
        print(f"Invalid email address: {exc}", file=sys.stderr)
        return 2

    needs_password = not (args.deactivate or args.activate)
    password_hash: str | None = None
    if needs_password:
        if not args.reset_password:
            if not args.full_name or not args.full_name.strip():
                print(
                    "Error: --full-name is required when creating or updating an account.",
                    file=sys.stderr,
                )
                return 2
        password = _prompt_password(args.password_env)
        try:
            password_hash = hash_password(password)
        except PasswordPolicyError as exc:
            print(f"Password policy error: {exc}", file=sys.stderr)
            return 2
        finally:
            password = ""

    owned_engine = None
    if session_factory is None:
        owned_engine = create_db_engine()
        session_factory = create_session_factory(owned_engine)

    try:
        with session_factory() as db:
            existing = db.execute(
                select(User).where(User.email == normalized_email)
            ).scalar_one_or_none()
            now = _utc_now()

            if args.deactivate:
                if existing is None:
                    print(f"Error: Account not found for '{normalized_email}'.", file=sys.stderr)
                    return 1
                existing.is_active = False
                revoked = _revoke_active_sessions(
                    db,
                    user_id=existing.user_id,
                    reason="admin_cli_deactivated",
                    now=now,
                )
                db.commit()
                print(
                    f"Deactivated clinician account: user_id={existing.user_id}, "
                    f"email={existing.email}, role={existing.role}, revoked_sessions={revoked}"
                )
                return 0

            if args.activate:
                if existing is None:
                    print(f"Error: Account not found for '{normalized_email}'.", file=sys.stderr)
                    return 1
                existing.is_active = True
                existing.failed_login_attempts = 0
                existing.locked_until = None
                db.commit()
                print(
                    f"Activated clinician account: user_id={existing.user_id}, "
                    f"email={existing.email}, role={existing.role}, is_active={existing.is_active}"
                )
                return 0

            if args.reset_password:
                if existing is None:
                    print(f"Error: Account not found for '{normalized_email}'.", file=sys.stderr)
                    return 1
                assert password_hash is not None
                existing.password_hash = password_hash
                existing.password_changed_at = now
                existing.failed_login_attempts = 0
                existing.locked_until = None
                revoked = _revoke_active_sessions(
                    db,
                    user_id=existing.user_id,
                    reason="admin_cli_password_reset",
                    now=now,
                )
                db.commit()
                print(
                    f"Reset password for clinician account: user_id={existing.user_id}, "
                    f"email={existing.email}, role={existing.role}, revoked_sessions={revoked}"
                )
                return 0

            full_name = (args.full_name or "").strip()
            department = args.department.strip() if args.department else None
            is_active = not args.inactive
            assert password_hash is not None

            if existing is not None:
                if not args.update_existing:
                    print(
                        f"Account already exists for '{normalized_email}' (user_id={existing.user_id}). "
                        "Re-run with --update-existing or --reset-password.",
                        file=sys.stderr,
                    )
                    return 1
                existing.full_name = full_name
                existing.role = args.role
                existing.department = department
                existing.is_active = is_active
                existing.password_hash = password_hash
                existing.password_changed_at = now
                existing.failed_login_attempts = 0
                existing.locked_until = None
                revoked = _revoke_active_sessions(
                    db,
                    user_id=existing.user_id,
                    reason="admin_cli_updated" if is_active else "admin_cli_deactivated",
                    now=now,
                )
                db.commit()
                db.refresh(existing)
                print(
                    f"Updated clinician account: user_id={existing.user_id}, "
                    f"email={existing.email}, role={existing.role}, "
                    f"department={existing.department or 'N/A'}, is_active={existing.is_active}, "
                    f"revoked_sessions={revoked}"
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
            db.flush()
            assigned_count = 0
            if args.role == "doctor":
                assigned_count = assign_all_demo_patients_to_doctor(
                    db,
                    doctor_user_id=user.user_id,
                    assigned_by_user_id=None,
                    now=now,
                )
            db.commit()
            db.refresh(user)
            print(
                f"Created clinician account: user_id={user.user_id}, "
                f"email={user.email}, role={user.role}, "
                f"department={user.department or 'N/A'}, is_active={user.is_active}, "
                f"assigned_demo_patients={assigned_count}"
            )
            return 0
    finally:
        if owned_engine is not None:
            owned_engine.dispose()


def main() -> int:
    return run_cli()


if __name__ == "__main__":
    raise SystemExit(main())
