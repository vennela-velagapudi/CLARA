# CLARA — Security, Privacy & Clinical Data Governance (Phases 0–6B)

This document summarizes the privacy, compliance, authentication, role-based access control, and security controls enforced across Phases 0–6B of CLARA.

---

## 1. Clinical Data Governance & MIMIC-IV Compliance

- **Dataset:** MIMIC-IV Clinical Database Demo 2.2 (`100` de-identified patients, `22` cleaned structured tables, no `note/` module).
- **DUA & License Compliance:** Contributors must comply with the applicable PhysioNet / MIMIC Data-Use Agreement and dataset license terms. Downloading via Kaggle does not grant permission for redistribution or third-party AI transmission.
- **Zero Clinical Data in Git:** Raw MIMIC-IV CSVs remain outside the Git repository. Cleaned Parquet files (`data/processed/`), local audit reports (`data/audit/`), PostgreSQL data directories (`~/.clara_pgdata`), and `.env` secrets are excluded from Git tracking via [`.gitignore`](../.gitignore).

---

## 2. Local-Only AI Processing Controls

| Control | Implementation |
| :--- | :--- |
| **External LLM Blocking** | `ALLOW_EXTERNAL_LLM=false` by default; `OllamaClient` raises `external_llm_blocked` if `OLLAMA_BASE_URL` points to any non-local host. |
| **Local Embeddings Only** | `OllamaEmbeddingProvider` calls local `http://127.0.0.1:11434/api/embed` exclusively; no external embedding APIs are configured or permitted. |
| **Deterministic Fallback** | When local Ollama is offline, times out, or fails schema validation, `LongitudinalSummaryService` returns a verified deterministic SQL summary rather than failing silently or routing to cloud APIs. |
| **Anti-Hallucination Grounding** | Structured LLM responses are validated via Pydantic (`StructuredClinicalSummary`), `source_references` are filtered strictly against retrieved PostgreSQL record IDs, and absence of `note/` clinical notes is always disclosed. |

---

## 3. Application & Database Security Controls

- **Zero Hardcoded Secrets:** Database credentials (`POSTGRES_PASSWORD`, `DATABASE_URL`) and optional API tokens (`API_AUTH_TOKEN`) are read exclusively from local Git-ignored `.env` via Pydantic Settings.
- **Localhost-Only Database Binding:** CLARA's local PostgreSQL 16 cluster binds strictly to `127.0.0.1:5433` with `scram-sha-256` authentication in `pg_hba.conf`.
- **SQL Injection Prevention:** All retrieval queries in `backend/retrieval/clinical_repository.py` use parameterized SQLAlchemy 2.0 `select()` queries with FastAPI `Path(gt=0)` / `Query(...)` parameter validation.
- **Patient-Level Data Isolation:** Every patient-scoped query filters strictly on `subject_id == requested_subject_id` at the SQL predicate level and is covered by automated cross-patient isolation tests (`tests/test_api_and_llm.py`).
- **Safe Logging & Error Handling:**
  - `backend/core/logging.py` installs `SensitiveDataRedactingFilter` to strip credential URLs, Bearer tokens, `X-API-Key` headers, JWTs (`eyJ...`), and sensitive key/value secrets from both `record.msg` and `record.args`, and never logs patient records or LLM prompt payloads (`LOG_CLINICAL_CONTENT=false`).
  - `backend/core/exceptions.py` returns sanitized JSON errors (`401`, `404`, `422`, `423`, `500`, `503`) without exposing database credentials, SQL statements, or Python stack traces.
- **Phase 6A Clinician Authentication & Session Management:**
  - **Clinician Accounts & Sessions:** Alembic migration `0004_auth_users_and_sessions` adds `users` and `auth_sessions` without modifying any MIMIC-IV clinical tables, embeddings, or chat history.
  - **Argon2id Password Security:** Passwords are validated for strength (>= 12 chars, upper/lower/digit/special, no leading/trailing spaces) and hashed exclusively with Argon2id (`pwdlib[argon2]`). Failed logins increment `failed_login_attempts` and trigger temporary lockout (`423 Locked`) after `AUTH_MAX_FAILED_LOGINS` (default `5`) for `AUTH_LOCKOUT_MINUTES` (default `15`). Unknown emails, wrong passwords, and inactive accounts return identical generic `401` errors (`"Invalid email or password."`) with constant-cost dummy Argon2 verification on unknown accounts.
  - **Short-Lived JWT Access Tokens & Single-Use Refresh Rotation:** Access tokens (`15 min`, configurable) are signed with PyJWT using pinned HMAC algorithms (`HS256`/`HS384`/`HS512`; `none` rejected) and require `iss`, `aud`, `exp`, `iat`, `nbf`, `sub`, `sid`, `role`, `jti`, and `type="access"`. Every authenticated request verifies both the JWT signature/claims and active server-side `auth_sessions` + `users.is_active` state so logout, logout-all, rotation, and account deactivation take effect immediately.
  - **Hashed Refresh Tokens & Replay Protection:** Opaque refresh tokens (`384`-bit cryptographic randomness) are stored exclusively as SHA-256 hex hashes (`auth_sessions.refresh_token_hash`). Rotating a refresh token revokes the predecessor and issues a replacement in the same `token_family_id`. Replaying any revoked/rotated refresh token immediately revokes the entire `token_family_id` (`revocation_reason="refresh_token_reuse_detected"`).
  - **Production Fail-Closed Startup:** `create_app()` calls `AppSettings.validate_security_posture()`, refusing startup in any non-development environment (`APP_ENV` outside `development`/`dev`/`local`/`test`) if `API_AUTH_ENABLED=false` or `JWT_SECRET_KEY` is missing, shorter than 32 characters, or contains placeholder markers.
  - **Local Clinician Seeding:** `scripts/auth/seed_local_users.py` prompts securely via `getpass.getpass()` (or `--password-env`) and never hardcodes credentials or accepts plaintext passwords as CLI arguments.
- **Phase 6B Role-Based Access Control (RBAC) & Admin Account Governance:**
  - **Centralized RBAC (`backend/core/rbac.py`):** Enforces `doctor`, `admin`, and `auditor` roles via reusable FastAPI dependencies (`require_authenticated_user`, `require_roles`, `require_admin`, `require_auditor_or_admin`, `require_clinical_read`, `require_clinical_generation`, `require_clinical_chat`).
  - **Authoritative Database Role Enforcement:** Every authenticated request resolves `AuthContext.role` directly from PostgreSQL `users.role` (never trusting frontend headers, request bodies, or stale JWT `role` claims), so role promotions and demotions take effect immediately even for existing access tokens.
  - **Least-Privilege Clinical Separation:** `auditor` accounts may view clinical records and read-only security metadata (`GET /api/v1/security/overview`) but receive `403 Forbidden` on summary generation (`/summary-preview`, `/handoff-summary`), clinical Q&A (`/ask`), patient chat (`/chat*`), and all `/api/v1/admin/*` endpoints. `doctor` accounts receive `403 Forbidden` on all `/api/v1/admin/*` and `/api/v1/security/*` endpoints before resource lookups occur (preventing account ID enumeration).
  - **Administrative Safeguards (`backend/services/admin_service.py`):** No public registration or unauthenticated admin bootstrap exists. Admin APIs prevent mass assignment (`extra="forbid"`), reject duplicate emails (`409`), block self-deactivation and self-demotion (`400`), protect the last active administrator (`409`), and immediately revoke all active `auth_sessions` upon account deactivation or `/revoke-sessions`.
  - **Known Limitation Prior to Phase 6C:** Patient-to-doctor assignment authorization (`doctor_patient_assignments`) and per-user patient chat ownership are **not yet enforced**; any authenticated `doctor` or `admin` can currently access all 100 demo patients until Phase 6C is implemented.

---

## 4. Phase 6D Frontend Authentication Contract (Planned)

Phase 6A establishes the backend authentication contract that `frontend/lib/api/client.ts` will integrate in Phase 6D:

- **Access Token Storage:** Store the short-lived Bearer JWT strictly in memory (React context/module state)—never in `localStorage` or `sessionStorage`.
- **Refresh Lifecycle (Phase 6D):** Move refresh-token transport for browser sessions to `HttpOnly`, `SameSite=Lax` (and `Secure` under HTTPS) cookies with `allow_credentials=True` on explicit CORS origins and CSRF double-submit/Origin verification for state-changing requests.
- **Unauthorized Handling:** On `401` from any `/api/v1/*` call, attempt a single coalesced `POST /api/v1/auth/refresh`; if refresh fails (expired or family revoked), clear in-memory auth state and redirect to `/login`.
- **Cache Control:** All `/api/v1/auth/*` responses emit `Cache-Control: no-store` and `Pragma: no-cache`.
