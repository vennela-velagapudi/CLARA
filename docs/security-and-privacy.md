# CLARA — Security, Privacy & Clinical Data Governance (Phases 0–6D)

This document summarizes the privacy, compliance, authentication, role-based access control, patient-level authorization, chat ownership, and frontend session security controls enforced across Phases 0–6D of CLARA.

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
- **Phase 6C Patient Assignment Authorization & Per-User Chat Ownership:**
  - **Clinician-to-Patient Assignments (`0005_patient_access_and_chat`):** `doctor_patient_assignments` enforces at most one active assignment per `(doctor_user_id, subject_id)` via partial unique index `uq_doctor_patient_assignments_active` (`WHERE is_active IS TRUE`) and preserves full revocation history (`is_active=false`, `revoked_at`).
  - **Centralized Patient Authorization (`require_patient_access`, `require_patient_generation_access`, `require_patient_chat_access`):** Applied across all 22 patient-specific endpoints. `doctor` and `auditor` accounts require an active assignment before any patient existence check executes (returning identical `403 Forbidden` for unassigned real and nonexistent `subject_id`s to prevent enumeration). `admin` accounts may access all demo patients and manage assignments.
  - **SQL-Scoped Patient Directory:** `GET /api/v1/patients` joins `doctor_patient_assignments` in SQL prior to total counts, gender filtering, and pagination so doctors and auditors never observe unassigned patients.
  - **Strict Request Schemas:** `ClinicianQuestionRequest`, `HybridRetrievalRequest`, and `PatientChatMessageRequest` set `extra="forbid"` so clients cannot inject `subject_id`, `session_id`, or `user_id` into request bodies.
  - **Per-User Chat Ownership & Legacy Safeguard:** `patient_chat_sessions` and `patient_chat_messages` enforce clinician ownership via `owner_user_id`, partial unique index `uq_patient_chat_sessions_owner_subject`, and composite foreign key `(session_id, subject_id, owner_user_id)`. Two doctors assigned to the same patient receive independent sessions and isolated histories; admins do not automatically inherit access to other clinicians' private chat sessions. All 9 pre-Phase-6C legacy sessions are preserved with `owner_user_id=NULL, is_legacy=true` and remain strictly unreachable through normal clinician endpoints.

---

## 4. Phase 6D Frontend Authentication & Cookie/CSRF Security (Implemented)

- **In-Memory Access Token Only:** `frontend/lib/api/client.ts` holds the short-lived Bearer JWT strictly in module/React memory—zero tokens are written to `localStorage` or `sessionStorage`.
- **HttpOnly Refresh Cookie (`clara_refresh_token`):** Issued exclusively via `Set-Cookie` (`HttpOnly`, `Path=/api/v1/auth`, `SameSite=Lax`, `Secure=true` in production / `false` in local HTTP development) and never returned in JSON response bodies. Production startup fails closed if `AUTH_COOKIE_SECURE=false` or wildcard `*` appears in `CORS_ORIGINS`.
- **Double-Submit CSRF & Origin/Referer Enforcement:** `POST /api/v1/auth/refresh`, `/logout`, and `/logout-all` verify `Origin`/`Referer` against explicit `CORS_ORIGINS` and require a constant-time match between the `clara_csrf_token` cookie and `X-CSRF-Token` header (`403` on failure).
- **Single-Flight Refresh & Protected Routes:** Concurrent `401` responses share one in-flight `POST /api/v1/auth/refresh` and retry eligible requests at most once (never retrying login, logout, or refresh). `ProtectedRoute` prevents open redirects via `sanitizeRedirectPath`, enforces role-aware views, and remounts the workspace by `user_id + sessionVersion` on logout or account switch so prior user clinical/chat state is never retained.
- **Remaining Phase 6 Scope:** Persistent tamper-evident audit logging (`audit_logs`, Phase 6E) and rate limiting / security response headers (Phase 6F) are not yet implemented.
