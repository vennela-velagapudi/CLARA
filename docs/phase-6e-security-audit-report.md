# CLARA — Phase 6E Report: Tamper-Evident Audit Logging & Security Hardening

> **Research Prototype Notice:** CLARA is a research prototype built on MIMIC-IV Clinical Database Demo 2.2 (100 de-identified patients). It has **not** undergone independent security certification, external penetration testing, or clinical validation and is not intended for live clinical care.

---

## 1. Objective & Scope

Phase 6E builds cleanly on top of Phases 6A–6D (clinician Argon2id + JWT authentication, refresh rotation & replay revocation, RBAC, patient assignment authorization, per-user chat ownership, `HttpOnly` refresh cookies, and double-submit CSRF) without duplicating prior logic or modifying clinical data. Phase 6E adds:

1. Persistent, append-only, SHA-256 hash-chained security audit logging (`audit_logs`).
2. Read-only audit log query and hash-chain verification APIs (`/api/v1/security/audit-logs*`) plus read-only UI inside `/security`.
3. Shared PostgreSQL-backed fixed-window rate limiting (`rate_limit_buckets`) with identity-aware isolation and configurable fail-closed behavior.
4. Defensive HTTP security headers, `X-Request-ID` correlation across logs/audit/errors, conditional production-only HTTPS HSTS, `Cache-Control: no-store` on sensitive APIs, and Next.js security headers.

---

## 2. Database Schema & Alembic Migration (`0006_audit_and_rate_limits`)

- **Migration File:** `alembic/versions/0006_audit_logs_and_rate_limits.py` (`down_revision = "0005_patient_access_and_chat"`).
- **Verified Upgrade/Downgrade Cycle:** Executed `alembic upgrade head` (`0005 -> 0006`), `alembic downgrade 0005_patient_access_and_chat` (`0006 -> 0005`), and re-`alembic upgrade head` (`0005 -> 0006`) against live PostgreSQL 16 (`clara_db`) with exit code `0`.
- **New Tables:**
  - `audit_logs`: `id` (PK), `event_id` (unique UUID), `occurred_at` (UTC `TIMESTAMPTZ`), `actor_user_id` (`FK -> users.user_id ON DELETE SET NULL`), `actor_role`, `action`, `resource_type`, `resource_id`, `subject_id`, `outcome`, `http_status`, `request_id`, `ip_address`, `user_agent`, `details` (`JSONB` on PostgreSQL / `JSON` on SQLite), `previous_hash` (`CHAR(64)`), `event_hash` (`CHAR(64)`, unique), plus 6 query indexes (`occurred_at`, `(actor_user_id, occurred_at)`, `(action, outcome)`, `(subject_id, occurred_at)`, `request_id`, `(resource_type, resource_id)`).
  - `rate_limit_buckets`: `bucket_key` (PK), `window_start`, `window_seconds`, `request_count`, `updated_at` (indexed).
- **Database-Enforced Immutability:** PostgreSQL trigger `trg_audit_logs_immutable` (`prevent_audit_logs_mutation()`) raises an exception on any `UPDATE` or `DELETE` against `audit_logs`.
- **Existing Data Untouched:** All 22 MIMIC-IV clinical tables (`100` patients), `38,883` `clinical_embeddings`, and `9` preserved legacy chat sessions (`is_legacy=true, owner_user_id=NULL`) remain untouched.

---

## 3. Tamper-Evident Audit Logging Design & Event Coverage

- **Canonical SHA-256 Hash Chain (`backend/retrieval/audit_repository.py`, `backend/services/audit_service.py`):**
  - Chained from `GENESIS_HASH = "0" * 64` using deterministic canonical JSON (`sort_keys=True, separators=(",", ":"), ensure_ascii=True`) over all security-relevant columns (`event_id`, `occurred_at` UTC microseconds, `actor_user_id`, `actor_role`, `action`, `resource_type`, `resource_id`, `subject_id`, `outcome`, `http_status`, `request_id`, `ip_address`, `user_agent`, `details`, `previous_hash`).
  - Concurrency safety enforced via `pg_advisory_xact_lock(6142026)` on PostgreSQL and `_SQLITE_AUDIT_CHAIN_LOCK` on SQLite, writing inside an independent short-lived transaction so `401`/`403`/`423` aborts still durably persist their audit records.
- **Strict Privacy Sanitization:** `sanitize_audit_details()` strips forbidden secret/clinical keys (`password`, `token`, `jwt`, `cookie`, `authorization`, `prompt`, `question`, `answer`, `message`, `content`, `clinical`, `note`, `diagnosis`, `medication`, `lab_value`, `evidence`, `payload`, `body`, `raw`, `header`, `sql`) and redacts embedded Bearer/JWT tokens.
- **Fail-Closed Policy:** Critical security operations (`auth.*`, `authz.*`, `admin.*`) pass `critical=True`; when `AUDIT_FAIL_CLOSED_CRITICAL=true` (default), audit write failures raise `AuditWriteError` (`HTTP 503 audit_unavailable`).
- **Supported Audit Events (Emitted at Service/RBAC Layer with Zero Middleware Duplicates):**
  - **Authentication:** `auth.login.success`, `auth.login.failure`, `auth.login.locked`, `auth.refresh.success`, `auth.refresh.failure`, `auth.refresh.replay_detected`, `auth.logout.success`, `auth.logout_all.success`, `auth.password.change.success`, `auth.password.change.failure`.
  - **Authorization:** `authz.rbac.denied`, `authz.patient_access.denied`.
  - **Administration & Security Inspection:** `admin.user.created`, `admin.user.updated`, `admin.user.role_changed`, `admin.user.activated`, `admin.user.deactivated`, `admin.user.sessions_revoked`, `admin.assignment.created`, `admin.assignment.revoked`, `admin.assignment.restored`, `security.overview.viewed`, `security.audit_logs.viewed`, `security.audit_chain.verified`, `security.rate_limit.exceeded`.
  - **Clinical Access (Metadata Only):** `clinical.patient.viewed`, `clinical.summary.generated`, `clinical.qa.requested`, `clinical.retrieval.requested`, `clinical.chat.accessed`, `clinical.chat.message_sent`, `clinical.chat.cleared`.
- **Read-Only Audit APIs & UI:**
  - `GET /api/v1/security/audit-logs` (paginated `limit <= 100`, multi-field filtering) and `GET /api/v1/security/audit-logs/verify` (full chain verification reporting first invalid row & explicit hash-chain limitation note), strictly protected by `require_auditor_or_admin` with zero mutation routes.
  - Read-only **Tamper-Evident Security Audit Trail** panel and **Verify Hash Chain** action integrated into `frontend/components/admin/SecurityOverviewView.tsx`.

---

## 4. Shared Multi-Worker Rate Limiting (`backend/core/rate_limit.py`)

- **Shared Store Architecture:** Backed by PostgreSQL `rate_limit_buckets` using an atomic `INSERT ... ON CONFLICT (bucket_key) DO UPDATE ... RETURNING` upsert—fully multi-worker safe across Uvicorn/Gunicorn workers without requiring an external Redis daemon (Redis can replace the backing store behind `SharedRateLimiter` if needed later).
- **Default Configurable Limits (`.env`):**
  - `RATE_LIMIT_LOGIN_PER_MINUTE=10` (per hashed email) + `RATE_LIMIT_LOGIN_IP_PER_MINUTE=60` (per IP burst, preventing one client behind shared hospital NAT from trivially locking out other clinicians).
  - `RATE_LIMIT_REFRESH_PER_MINUTE=30` (per IP).
  - `RATE_LIMIT_PASSWORD_CHANGE_PER_HOUR=10` (per authenticated user).
  - `RATE_LIMIT_ADMIN_WRITE_PER_MINUTE=60` (per admin user).
  - `RATE_LIMIT_CLINICAL_AI_PER_MINUTE=30` (per authenticated clinician across handoff summary, summary preview, `/ask`, and `/chat`).
  - `RATE_LIMIT_RETRIEVAL_PER_MINUTE=60` (per authenticated clinician on `/retrieve`).
- **Behavior:** Returns `HTTP 429 Too Many Requests` with `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, and `request_id`. Shared-store errors fail closed (`HTTP 503 rate_limit_unavailable`) when `RATE_LIMIT_FAIL_CLOSED=true` (default).

---

## 5. Defensive Security Headers & Request Correlation

- **Backend ASGI Middleware (`backend/core/middleware.py`, `backend/core/request_context.py`):**
  - Propagates/generates `X-Request-ID` across responses, `audit_logs.request_id`, and JSON error bodies (`backend/core/exceptions.py`).
  - Sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=()`, and strict `Content-Security-Policy` (`default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'` on API routes; dev-safe Swagger CSP on `/docs`).
  - Emits `Strict-Transport-Security` ONLY in non-development HTTPS deployments (never on local HTTP development).
  - Enforces `Cache-Control: no-store` and `Pragma: no-cache` on `/api/v1/auth/*`, `/api/v1/patients/*`, `/api/v1/admin/*`, and `/api/v1/security/*`.
- **Frontend Next.js Headers (`frontend/next.config.ts`):** Disables `X-Powered-By` and configures `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and `Content-Security-Policy` (no `'unsafe-eval'` in production; HSTS opt-in only for production HTTPS). Confirmed zero access/refresh token storage in `localStorage`/`sessionStorage`.

---

## 6. Verification Summary

- **Backend Pytest:** `107 passed` (`tests/`, including 9 new Phase 6E tests covering hash-chain verification, tampering detection, concurrent chain inserts, secret/clinical sanitization, fail-closed critical audit policy, full event coverage with zero duplicates, RBAC/read-only APIs, per-account/per-IP/per-user rate-limit isolation, expiry, concurrency, store failure, security headers, conditional HSTS, and CORS/CSRF regression).
- **Frontend Verification:**
  - `npm --prefix frontend run typecheck`: `0` errors.
  - `npm --prefix frontend run lint`: `0` errors / `0` warnings.
  - `npm --prefix frontend run test:ci`: `10` suites, `33 passed` (including 3 new Phase 6E Jest tests in `frontend/__tests__/security-audit.test.tsx`).
  - `npm --prefix frontend run build`: Production Turbopack build succeeded cleanly (`8/8` static pages + dynamic patient routes).
- **Live PostgreSQL 16 Smoke Test (`clara_db`):**
  - Confirmed Alembic head `0006_audit_and_rate_limits`.
  - Verified live `audit_logs` hash chain (`valid=true`, `13` events checked).
  - Verified PostgreSQL trigger `trg_audit_logs_immutable` blocked both `UPDATE` and `DELETE` on live `audit_logs`.
  - Verified isolated tampering detection (`valid=false`, `failure_reason=event_hash_mismatch`).
  - Verified live atomic PostgreSQL `rate_limit_buckets` `429` + `Retry-After` + `X-RateLimit-*` + `request_id`.
  - Verified existing clinical data integrity untouched: `100` patients, `38,883` clinical embeddings, `9` legacy chat sessions (`is_legacy=true, owner_user_id=NULL`), `0` users.

---

## 7. Remaining Limitations

1. **Hash-Chain Threat Model:** Database-local SHA-256 hash chaining and triggers detect post-hoc tampering or deletion by application code or standard DB roles, but cannot prevent a privileged database superuser with full filesystem/DB control from truncating and recomputing the entire table. Production deployments require external WORM/append-only log shipping or off-host cryptographic hash anchoring.
2. **Research Prototype Status:** CLARA remains an academic/research prototype using MIMIC-IV Demo 2.2 and does **not** carry HIPAA compliance certification, independent penetration-testing sign-off, or clinical validation.
3. **Production Deployment Prerequisites:** Production operation requires TLS termination at a reverse proxy, trusted-proxy IP forwarding policy configuration, periodic pruning of expired `rate_limit_buckets` rows, automated encrypted backups, and external log aggregation.
