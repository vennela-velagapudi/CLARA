# CLARA — Phase 6C Report: Patient Assignment Authorization & Per-User Chat Ownership

## 1. Pre-Implementation Audit Summary

Before modifying any files, all patient-scoped routes, retrieval repositories, chat tables, and legacy records were audited:

1. **Patient-Specific Endpoints Identified:** `22` patient-specific routes (`12` in `patients.py`, `6` in `intelligence.py`, `1` in `retrieval.py`, `3` in `chat.py`) plus the paginated directory `GET /api/v1/patients`.
2. **Legacy Chat State Verified:** Live PostgreSQL contained `9` pre-Phase-6C rows in `patient_chat_sessions` constrained by single-column `uq_patient_chat_sessions_subject_id`, which prevented two clinicians from owning independent chat sessions for the same patient.
3. **Frontend Compatibility:** `frontend/lib/api/client.ts` invokes `/api/v1/patients`, `/api/v1/patients/{subject_id}/chat/history`, `POST /chat`, and `DELETE /chat/history` without assuming global shared sessions—enabling backend per-clinician ownership with zero frontend regressions.

---

## 2. Database Schema & Migration (`0005_patient_access_and_chat`)

- **Migration File:** `alembic/versions/0005_patient_assignments_and_chat_ownership.py` (revision `0005_patient_access_and_chat`, revises `0004_auth_users_and_sessions`).
- **New Table `doctor_patient_assignments` (`DoctorPatientAssignment`):**
  - Columns: `assignment_id` (PK), `doctor_user_id` (FK `users.user_id` ON DELETE CASCADE), `subject_id` (FK `patients.subject_id`), `assigned_by_user_id` (FK `users.user_id` ON DELETE SET NULL), `assigned_at`, `revoked_at`, `is_active`, `created_at`, `updated_at`.
  - Concurrency-safe partial unique index `uq_doctor_patient_assignments_active` on `(doctor_user_id, subject_id) WHERE is_active IS TRUE` prevents duplicate active assignments while preserving revoked historical rows.
  - Lookup indexes: `ix_doctor_patient_assignments_doctor_active`, `ix_doctor_patient_assignments_subject_active`, `ix_doctor_patient_assignments_assigned_by`.
- **Upgraded Chat Ownership Tables (`patient_chat_sessions`, `patient_chat_messages`):**
  - Added `owner_user_id` (nullable FK `users.user_id` ON DELETE CASCADE) and `is_legacy` (`Boolean`, default `false`) to `patient_chat_sessions`, plus `owner_user_id` to `patient_chat_messages`.
  - Replaced single-column `uq_patient_chat_sessions_subject_id` with:
    - Partial unique index `uq_patient_chat_sessions_owner_subject` on `(owner_user_id, subject_id) WHERE owner_user_id IS NOT NULL`.
    - Partial unique index `uq_patient_chat_sessions_dev_subject` on `(subject_id) WHERE owner_user_id IS NULL AND is_legacy IS FALSE`.
    - Unique constraint `uq_patient_chat_sessions_session_subject_owner` on `(session_id, subject_id, owner_user_id)`.
    - Composite foreign key `fk_patient_chat_messages_session_subject_owner` enforcing `(session_id, subject_id, owner_user_id)` consistency on every message (alongside retained `(session_id, subject_id)` composite FK).
- **Migration Safety Verified on Live PostgreSQL (`clara_db`, `127.0.0.1:5433`):**
  - `alembic upgrade head` -> `0005_patient_access_and_chat (head)`
  - `alembic downgrade 0004_auth_users_and_sessions` -> cleanly reversed
  - `alembic upgrade head` -> `0005_patient_access_and_chat (head)`

---

## 3. Legacy Chat Migration Safeguard

- During migration `0005`, all `9` pre-existing rows in `patient_chat_sessions` were explicitly flagged `UPDATE patient_chat_sessions SET is_legacy = true WHERE owner_user_id IS NULL`.
- No legacy chat sessions or messages were deleted or silently assigned to any clinician or administrator.
- Every query in `PatientChatRepository` (`get_or_create_session`, `get_owned_session_by_id`, `append_turn`, `clear_messages`) enforces `is_legacy IS FALSE` and `owner_user_id == caller_user_id`, ensuring legacy sessions remain completely preserved in PostgreSQL and unreachable through clinician or admin chat APIs.

---

## 4. Authorization Rules, Directory Scoping & Admin Assignment APIs

### Centralized Patient Authorization (`backend/core/rbac.py`)
- `require_patient_access`, `require_patient_generation_access`, and `require_patient_chat_access` guard **all 22 patient-specific endpoints** across `patients.py`, `intelligence.py`, `retrieval.py`, and `chat.py` (plus `GET /api/v1/patients/{subject_id}/chat/sessions/{session_id}`).
- **`doctor`:** Allowed only when an active `doctor_patient_assignments` row exists for `(user_id, subject_id)`. Denied with identical `403 Forbidden` for both real unassigned and nonexistent `subject_id`s (anti-enumeration).
- **`admin`:** Authorized for all 100 demo patients and all assignment management endpoints, while still isolated to their own private chat sessions (cannot view another doctor's private chat).
- **`auditor`:** Allowed read-only access strictly to assigned patients; denied summary generation, Q&A, chatbot, and assignment writes (`403 Forbidden`).
- **SQL-Scoped Patient Directory (`GET /api/v1/patients`):** `ClinicalRepository.list_patients()` joins `doctor_patient_assignments` directly in SQL prior to total counts, gender filtering, and pagination (`LIMIT`/`OFFSET`), ensuring unassigned patients never leak into counts or pages.
- **Anti-Smuggling Request Schemas:** `ClinicianQuestionRequest`, `HybridRetrievalRequest`, and `PatientChatMessageRequest` enforce `ConfigDict(extra="forbid")` so clients cannot smuggle `subject_id`, `session_id`, or `user_id` via JSON bodies.

### Admin Assignment Endpoints (`backend/api/v1/admin.py`, `backend/services/admin_service.py`)
1. `POST /api/v1/admin/assignments` (`201`): Assigns `subject_id` to an active `doctor` or `auditor`, recording `assigned_by_user_id`. Rejects inactive/ineligible accounts (`400`), missing user/patient (`404`), and duplicate active assignments (`409`).
2. `GET /api/v1/admin/assignments`: Paginated listing (`limit` 1..100) with filters for `doctor_user_id`, `subject_id`, and `is_active`.
3. `GET /api/v1/admin/users/{user_id}/assignments`: Lists active and historical assignments for a clinician.
4. `DELETE /api/v1/admin/assignments/{assignment_id}`: Soft-revokes (`is_active=false`, `revoked_at=now`), preserving history and immediately blocking access.
5. `POST /api/v1/admin/assignments/{assignment_id}/restore`: Restores a revoked assignment when valid and non-conflicting (`409` if another active assignment exists).

---

## 5. Verification Results

| Check | Scope / Command | Observed Result |
| :--- | :--- | :--- |
| **Alembic `0005` Upgrade / Downgrade / Re-Upgrade** | `.venv\Scripts\python.exe -m alembic upgrade head; downgrade 0004_auth_users_and_sessions; upgrade head` | Passed cleanly (`0005_patient_access_and_chat (head)`) |
| **Backend Pytest Suite** | `.venv\Scripts\python.exe -m pytest tests/ -v` (`tests/test_phase6c_patient_access.py` + all 90 existing tests) | **95 passed, 0 failed** (`27.42s`) |
| **Live PostgreSQL Isolation Smoke Test** | 2 doctors + 1 admin + 1 auditor on live `clara_db`; same patient with legacy session assigned to both doctors; verified isolated chat histories, session-ID guessing `404` (doctor & admin), legacy session `404`, immediate revocation `403`, unaffected second doctor, auditor read-only, restore `200`, clean teardown | **ALL_PASSED** (`public_tables=29`, `patients=100`, `embeddings=38,883`, `legacy_chat_sessions=9`, `users=0`, `assignments=0`, `alembic=0005_patient_access_and_chat`) |
| **Frontend Regression Checks** | `npm --prefix frontend run typecheck; lint; test:ci` | Typecheck clean, ESLint clean, **23/23 Jest passed** (`8/8` suites) |

---

## 6. Remaining Phase 6 Scope (Not Started in Phase 6C)

- **Phase 6D (Not Yet Implemented):** Frontend clinician login UI (`/login`), in-memory access-token auth context, and `HttpOnly` `SameSite=Lax` refresh cookie + CSRF integration in `frontend/lib/api/client.ts`.
- **Phase 6E (Not Yet Implemented):** Persistent tamper-evident audit logging (`audit_logs`) for authentication, administrative changes, and clinical data access.
- **Phase 6F (Not Yet Implemented):** Rate limiting, security response headers (CSP/HSTS/X-Frame-Options), and end-to-end security hardening.
