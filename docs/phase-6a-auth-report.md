# CLARA — Phase 6A Report: Doctor Authentication, Accounts & Session Management

## 1. Executive Summary

Phase 6A establishes real clinician identity, Argon2id password security, short-lived JWT access tokens bound to server-side sessions, single-use refresh-token rotation with replay-family revocation, and production fail-closed startup enforcement—without altering any of the 22 MIMIC-IV Demo 2.2 clinical tables, the `38,883` clinical embeddings, or existing patient chat history.

---

## 2. Database Schema & Migration (`0004_auth_users_and_sessions`)

- **Migration:** `alembic/versions/0004_auth_users_and_sessions.py` (revises `0003_enable_pgvector_768`).
- **ORM Models:** `User` (`users`) and `AuthSession` (`auth_sessions`) added to `backend/db/models.py` (with SQLite-compatible PK variants for in-memory unit tests).
- **Tables Created:**
  - `users`: `user_id` (PK), `email` (unique, indexed, lowercase normalized), `full_name`, `password_hash` (Argon2id PHC string), `role` (`CHECK (role IN ('doctor', 'admin', 'auditor'))`), `department`, `is_active`, `failed_login_attempts`, `locked_until`, `last_login_at`, `password_changed_at`, `created_at`, `updated_at`.
  - `auth_sessions`: `session_id` (UUID PK), `user_id` (FK `users.user_id` ON DELETE CASCADE), `token_family_id` (indexed UUID), `refresh_token_hash` (unique indexed SHA-256 hex digest), `replaced_by_session_id`, `expires_at`, `revoked_at`, `revocation_reason`, `ip_address`, `user_agent`, `created_at`, `last_used_at`, plus composite index `ix_auth_sessions_user_active (user_id, revoked_at, expires_at)`.
- **Migration Safety Verified on Live PostgreSQL (`clara_db`, `127.0.0.1:5433`):**
  - `alembic upgrade head` -> `0004_auth_users_and_sessions (head)`
  - `alembic downgrade 0003_enable_pgvector_768` -> cleanly dropped `auth_sessions` and `users`
  - `alembic upgrade head` -> cleanly recreated both tables (`public_tables=28`, `patients=100`, `clinical_embeddings=38,883`, `patient_chat_sessions=9`).

---

## 3. Security Controls Implemented

### 3.1 Password Security (`backend/core/auth_crypto.py`)
- **Argon2id Hashing:** `pwdlib[argon2]` (`PasswordHash((Argon2Hasher(),))`), never storing plaintext passwords.
- **Strength Validation:** Enforces 12–128 characters, uppercase, lowercase, digit, special character, and no leading/trailing whitespace.
- **Anti-Enumeration & Lockout:** Unknown emails, wrong passwords, and inactive accounts all return identical `401` (`"Invalid email or password."`) with constant-cost dummy Argon2id verification on unknown/inactive accounts. Repeated failed attempts (`AUTH_MAX_FAILED_LOGINS=5`) set `locked_until` for `AUTH_LOCKOUT_MINUTES=15` and return `423 Locked` (blocking even a valid password until lockout expires).

### 3.2 JWT Access Tokens & Refresh-Session Rotation (`backend/services/auth_service.py`, `backend/core/security.py`)
- **Short-Lived JWT Access Tokens (`15 min` default):** Signed via `PyJWT` with pinned algorithm (`HS256`/`HS384`/`HS512`; `none` rejected) and strict validation of `iss`, `aud`, `exp`, `iat`, `nbf`, `sub`, `sid`, `role`, `jti`, and `type="access"`.
- **Immediate Revocation Semantics:** Every authenticated request verifies both the JWT signature/claims and the backing `auth_sessions` row (`revoked_at IS NULL AND expires_at > now`) plus `users.is_active == True`.
- **Single-Use Refresh Rotation & Replay Detection:** Refresh tokens (`secrets.token_urlsafe(48)`) are stored strictly as SHA-256 hashes. Rotating marks the old session `revocation_reason="rotated"` and links `replaced_by_session_id` within the same `token_family_id`. Presenting any previously rotated or revoked refresh token immediately revokes every active session in that `token_family_id` (`revocation_reason="refresh_token_reuse_detected"`).

### 3.3 Fail-Closed Startup & Secret Redaction (`backend/core/config.py`, `backend/main.py`, `backend/core/logging.py`)
- `create_app()` invokes `AppSettings.validate_security_posture()`, raising `RuntimeError` at startup if any non-development environment (`APP_ENV` outside `development`/`dev`/`local`/`test`) has `API_AUTH_ENABLED=false` or a missing/weak/placeholder `JWT_SECRET_KEY` (`< 32` chars).
- `SensitiveDataRedactingFilter` redacts database URLs, Bearer tokens, `X-API-Key` headers, JWT strings (`eyJ...`), and sensitive key/value fields across both `record.msg` and `record.args`.
- All `/api/v1/auth/*` responses include `Cache-Control: no-store` and `Pragma: no-cache`.

### 3.4 Endpoints & Local Seeding Utility
- **API Routes (`backend/api/v1/auth.py`):**
  - `POST /api/v1/auth/login`
  - `POST /api/v1/auth/refresh`
  - `POST /api/v1/auth/logout`
  - `POST /api/v1/auth/logout-all`
  - `GET /api/v1/auth/me`
  - `POST /api/v1/auth/change-password`
- **Local Clinician Seeding CLI (`scripts/auth/seed_local_users.py`):** Prompts securely via `getpass.getpass()` (or `--password-env`), validates email & password policy, hashes with Argon2id, and prints only non-sensitive metadata.

---

## 4. Verification Results

| Check | Command | Result |
| :--- | :--- | :--- |
| **Alembic Upgrade / Downgrade / Re-Upgrade** | `.venv\Scripts\python.exe -m alembic upgrade head; downgrade 0003_enable_pgvector_768; upgrade head` | Passed (`0004_auth_users_and_sessions`) |
| **Backend Pytest Suite (74 existing + 11 Phase 6A)** | `.venv\Scripts\python.exe -m pytest tests/ -v` | **85 passed, 0 failed** |
| **Live PostgreSQL Auth Smoke Test** | Seed CLI -> `401` unauth -> login -> `/me` -> `/patients` -> `/refresh` rotation -> replay family revocation -> re-login -> `/logout` -> cleanup | **ALL_PASSED** (`patients=100`, `embeddings=38,883`, `users=0`, `auth_sessions=0`) |
| **Frontend Regression Checks** | `npm --prefix frontend run typecheck; lint; test:ci` | Typecheck clean, ESLint clean, **23/23 Jest passed** |

### Test Fixture Adjustments Triggered by Fail-Closed Guard
- `tests/test_api_and_llm.py::test_database_error_handler_exposes_safe_dev_diagnostics_only_in_dev` and `tests/test_phase5a_evaluation.py::robustness_client` previously initialized `AppSettings(app_env="production")` without authentication enabled. Both were updated to supply `api_auth_enabled=True` plus a synthetic 32+ character `jwt_secret_key` (with a synthetic `AuthContext` override on `require_clinical_access`) so production startup remains strictly fail-closed while preserving 100% of their original DB-error redaction assertions.

---

## 5. Remaining Phase 6 Roadmap (Not Included in Phase 6A)

- **Phase 6B:** Role-Based Access Control (RBAC) enforcement (`doctor`, `admin`, `auditor`) and admin clinician account management routes.
- **Phase 6C:** Patient-assignment authorization (`doctor_patient_assignments`) and per-user clinical chat ownership (`user_id` on `patient_chat_sessions`).
- **Phase 6D:** Frontend clinician authentication UI (`/login`, in-memory access-token auth context, `HttpOnly` `SameSite=Lax` refresh cookie & CSRF handling in `frontend/lib/api/client.ts`).
- **Phase 6E:** Tamper-evident clinical access & authentication audit log table (`audit_logs`) and privacy-safe audit reporting.
- **Phase 6F:** Rate limiting, security headers (CSP/HSTS/X-Frame-Options), and end-to-end security penetration test verification.
