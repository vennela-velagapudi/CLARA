# CLARA — Phase 6B Report: Role-Based Access Control (RBAC) & Admin Account Management

## 1. Pre-Implementation Audit Summary

Before modifying any files, the existing Phase 6A authentication stack, routers, schemas, and Alembic migrations were audited:

1. **Authenticated Principal & Role Loading:** `backend/core/security.py` loads `AuthSession` and `User` from PostgreSQL on every JWT request (`_authenticate_jwt_bearer`) and populates `AuthContext.role = user.role` from the authoritative `users` table rather than trusting a potentially stale JWT `role` claim.
2. **Missing Role Enforcement:** Prior to Phase 6B, no RBAC role checks existed; any authenticated user—including an `auditor`—could access summary generation (`/summary-preview`, `/handoff-summary`), clinical Q&A (`/ask`), and patient chatbot (`/chat*`) routes.
3. **Missing Admin APIs:** Only the local CLI utility (`scripts/auth/seed_local_users.py`) existed; no `/api/v1/admin/*` or `/api/v1/security/*` endpoints were implemented.
4. **Schema Readiness:** Existing Phase 6A tables (`users` with `CHECK (role IN ('doctor', 'admin', 'auditor'))` and `ix_users_role_active`, plus `auth_sessions` with `ix_auth_sessions_user_active`) already satisfy 100% of Phase 6B requirements. **No new Alembic migration was required**; Alembic remains cleanly at `0004_auth_users_and_sessions (head)`.
5. **CORS Method Gap:** `backend/main.py` omitted `"PATCH"` from CORS `allow_methods`; `"PATCH"` was added alongside `GET`, `POST`, `DELETE`, `OPTIONS`.

---

## 2. Role Definitions & Permission Matrix

Centralized RBAC dependencies live in `backend/core/rbac.py` and directly reuse Phase 6A's `get_current_user` and `require_clinical_access` without duplicating token or session verification logic:

- `require_authenticated_user` (strict JWT + active session + active user; never bypassed)
- `require_roles(*roles)`
- `require_admin` (`admin` only)
- `require_auditor_or_admin` (`admin` or `auditor`, read-only metadata)
- `require_clinical_read` (`doctor`, `admin`, `auditor`)
- `require_clinical_generation` (`doctor`, `admin` only — denies `auditor` with `403`)
- `require_clinical_chat` (`doctor`, `admin` only — denies `auditor` with `403`)

| Operation | `doctor` | `admin` | `auditor` |
| :--- | :---: | :---: | :---: |
| Login, `/auth/me`, logout, logout-all, change own password | Yes | Yes | Yes |
| View clinical patient records & labs (`/patients/*`, `/retrieve`) | Yes* | Yes | Yes |
| Generate summaries & ask clinical questions (`/summary-preview`, `/handoff-summary`, `/ask`) | Yes* | Yes | No (`403`) |
| Use patient chatbot (`/chat/history`, `/chat`, `DELETE /chat/history`) | Yes* | Yes | No (`403`) |
| Create / list / view / update / activate / deactivate / revoke-sessions (`/api/v1/admin/*`) | No (`403`) | Yes | No (`403`) |
| Admin overview (`GET /api/v1/admin/overview`) | No (`403`) | Yes | No (`403`) |
| Read-only security/account metadata (`GET /api/v1/security/overview`) | No (`403`) | Yes | Yes |

> *\*Explicit Phase 6C Boundary:* Patient-to-doctor assignment authorization is **not yet implemented**. Any authenticated `doctor` or `admin` can currently review all 100 MIMIC-IV Demo 2.2 patients until Phase 6C adds `doctor_patient_assignments` and per-user chat ownership.

---

## 3. Admin Account Management & Security Metadata Endpoints

Implemented in `backend/api/v1/admin.py`, `backend/services/admin_service.py`, and `backend/schemas/admin.py`:

| Endpoint | Access | Safeguards & Behavior |
| :--- | :--- | :--- |
| `POST /api/v1/admin/users` | `admin` | Creates account (`201`), hashes password with Argon2id (`hash_password`), rejects weak passwords (`422`), invalid roles (`422`), extra fields (`422`), and duplicate emails (`409`). Never exposes `password_hash` or tokens. |
| `GET /api/v1/admin/users` | `admin` | Paginated (`limit` 1..100, `offset >= 0`) with optional parameterized filters (`role`, `is_active`, `department`, `search`). |
| `GET /api/v1/admin/users/{user_id}` | `admin` | Safe account detail with lockout status and active session count (`404` if absent; non-admins get `403` before lookup). |
| `PATCH /api/v1/admin/users/{user_id}` | `admin` | Updates only permitted fields (`full_name`, `role`, `department`, `unlock_account`; `extra="forbid"`). Prevents self-demotion (`400`) and demoting the last active admin (`409`). |
| `POST /api/v1/admin/users/{user_id}/activate` | `admin` | Activates account and clears lockout counters. |
| `POST /api/v1/admin/users/{user_id}/deactivate` | `admin` | Prevents self-deactivation (`400`) and deactivating the last active admin (`409`); sets `is_active=false` and immediately revokes all active `auth_sessions` (`revocation_reason="admin_deactivated"`). |
| `POST /api/v1/admin/users/{user_id}/revoke-sessions` | `admin` | Immediately revokes all active `auth_sessions` (`revocation_reason="admin_revoked"`). |
| `GET /api/v1/admin/overview` | `admin` | Aggregate account & session counts by role/status and security posture flags (`patient_assignment_enforced=false`). Zero clinical data or PII. |
| `GET /api/v1/security/overview` | `admin`, `auditor` | Read-only security & account metadata matching the overview schema. Zero clinical data or PII. |

### Error & Security Behavior
- `401 Unauthorized`: Unauthenticated request, expired/invalid JWT, or revoked/inactive session.
- `403 Forbidden`: Authenticated user lacks required RBAC role (checked before resource ID lookup to prevent account enumeration).
- `400 Bad Request`: Self-deactivation or self-demotion attempt by an administrator.
- `409 Conflict`: Duplicate account email or attempting to deactivate/demote the last active administrator.
- `422 Unprocessable Content`: Invalid role, weak password, malformed email, pagination limit > 100, or unpermitted extra body fields.
- Immediate reflection: Changing a user's role takes effect on the very next request even with an existing un-expired access token because `AuthContext.role` is resolved directly from PostgreSQL `users.role`.
- No public registration and no unauthenticated admin bootstrap endpoint were added; initial local admin creation continues to use `scripts/auth/seed_local_users.py`.

---

## 4. Verification Results

| Check | Command / Scope | Observed Result |
| :--- | :--- | :--- |
| **Backend Pytest Suite** | `.venv\Scripts\python.exe -m pytest tests/ -v` | **90 passed, 0 failed** (`20.02s`; includes all 85 existing tests + 5 comprehensive Phase 6B RBAC/admin suites in `tests/test_phase6b_rbac.py`) |
| **Live PostgreSQL RBAC Smoke Test** | Seed admin via CLI -> login -> create doctor & auditor -> verify `403`/`200` matrix across live MIMIC-IV patient -> immediate role change on existing JWT -> deactivate & immediate `401` -> self-deactivation `400` -> cleanup | **ALL_PASSED** (`public_tables=28`, `patients=100`, `embeddings=38,883`, `chat_sessions=9`, `users=0`, `auth_sessions=0`, `alembic=0004_auth_users_and_sessions`) |
| **Frontend Regression Checks** | `npm --prefix frontend run typecheck; lint; test:ci` | Typecheck clean, ESLint clean, **23/23 Jest passed** (`8/8` suites) |

---

## 5. Remaining Phase 6 Scope (Not Started in Phase 6B)

- **Phase 6C:** Patient-to-doctor assignment authorization (`doctor_patient_assignments`) and per-user clinical chat session ownership.
- **Phase 6D:** Frontend clinician login UI, in-memory access-token auth context, and `HttpOnly` `SameSite=Lax` refresh cookie integration.
- **Phase 6E:** Persistent tamper-evident audit logging (`audit_logs`) for authentication, admin actions, and clinical record access.
- **Phase 6F:** Rate limiting, security headers, and end-to-end security hardening.
