# CLARA — API Documentation (Phases 3A–6F)

Base URL (local development): `http://127.0.0.1:8000`

Interactive OpenAPI / Swagger UI (when running locally): `http://127.0.0.1:8000/docs`

All clinical responses are strictly scoped to the requested patient (`subject_id`), preserve nullable clinical fields and textual clinical codes, and attach `source_reference` identifiers pointing to the underlying PostgreSQL records.

---

## 1. Running the API Locally

```powershell
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

---

## 2. Health Endpoints

### `GET /health`
Returns application liveness, active dataset metadata (`MIMIC-IV Clinical Database Demo 2.2`), `notes_module_available: false`, and local-only privacy flags.

### `GET /api/v1/health/database`
Checks PostgreSQL connectivity (`clara_db`), verifies all `22` clinical/dictionary tables are accessible, and reports honest `pgvector` status (`available_on_server`, `enabled_in_database`, `clinical_embeddings_vector_column_type`, `vector_search_ready`). Returns `503` if PostgreSQL is unreachable.

### `GET /api/v1/health/llm`
Queries local Ollama (`GET /api/tags`) and reports `status` (`healthy`, `degraded`, or `unavailable`), `reachable`, `configured_model`, `configured_model_available`, `configured_embedding_model`, `configured_embedding_model_available`, `available_models`, and `deterministic_fallback_enabled`.

### `GET /api/v1/health/embeddings`
Reports aggregate Phase 4B clinical embedding coverage across all 10 supported structured source tables (`embedding_model`, `embedding_dimension=768`, `total_eligible`, `total_embedded`, `total_coverage_pct`, `distinct_patients_covered`, `notes_module_available=false`, and per-table counts). Outputs aggregate metadata only—zero clinical content.

---

## 2B. Clinician Authentication & Session Endpoints (`/api/v1/auth` — Phases 6A & 6D)

All `/api/v1/auth/*` responses set `Cache-Control: no-store` and `Pragma: no-cache`. Endpoints marked **Bearer JWT Required** enforce `get_current_user` (valid signed access JWT + active non-revoked `auth_sessions` row + active `users.is_active=true`) regardless of `API_AUTH_ENABLED`.

**Phase 6D HttpOnly Cookie & CSRF Contract:**
- `POST /api/v1/auth/login` and `POST /api/v1/auth/refresh` return `access_token` and `csrf_token` in JSON; the opaque refresh token is **never** returned in JSON and is transmitted exclusively via the `clara_refresh_token` `HttpOnly` cookie (`Path=/api/v1/auth`, `SameSite=Lax`, `Secure=true` in production / `false` in local HTTP dev).
- A companion double-submit CSRF cookie (`clara_csrf_token`, `HttpOnly=false`, `Path=/`, `SameSite=Lax`) is set alongside `clara_refresh_token`.
- Cookie-authenticated calls (`POST /refresh`, `POST /logout`, `POST /logout-all`) validate `Origin`/`Referer` against explicit `CORS_ORIGINS` and require a constant-time match between `clara_csrf_token` cookie and `X-CSRF-Token` header (`403` on mismatch/missing).

| Method & Path | Auth Required | Request / Purpose |
| :--- | :--- | :--- |
| `POST /api/v1/auth/login` | Public (+ Origin check) | Body: `{"email", "password"}`. Verifies Argon2id hash, tracks failed attempts/lockout (`423` on lockout, generic `401` on wrong password/unknown/inactive account), creates an `auth_sessions` family, sets `clara_refresh_token` (`HttpOnly`) + `clara_csrf_token` cookies, and returns `access_token`, `csrf_token`, `session_id`, and non-sensitive `user` profile. |
| `POST /api/v1/auth/refresh` | HttpOnly Refresh Cookie + `X-CSRF-Token` | Reads `clara_refresh_token` from cookie, validates Origin/Referer and double-submit CSRF (`403`), rotates single-use refresh token (SHA-256 hashed in DB), and sets rotated cookies. Replaying any previously rotated/revoked cookie immediately revokes the entire `token_family_id` (`401`) and clears cookies. |
| `POST /api/v1/auth/logout` | Bearer JWT or Refresh Cookie (+ `X-CSRF-Token`) | Revokes the caller's current session and clears both `clara_refresh_token` and `clara_csrf_token` cookies. |
| `POST /api/v1/auth/logout-all` | Bearer JWT (+ `X-CSRF-Token` when cookies present) | Revokes all active sessions belonging to the authenticated clinician and clears auth cookies. |
| `GET /api/v1/auth/me` | Bearer JWT | Returns the authenticated clinician's non-sensitive account profile (`user_id`, `email`, `full_name`, `role`, `department`, `is_active`, timestamps). |
| `POST /api/v1/auth/change-password` | Bearer JWT | Body: `{"current_password", "new_password"}`. Verifies current password, enforces strong password policy, re-hashes with Argon2id, and revokes all other active sessions for the account. |

### Frontend Auth Integration (Implemented in Phase 6D)

- `frontend/lib/api/client.ts` keeps short-lived `access_token` and `csrf_token` strictly in memory (never `localStorage` or `sessionStorage`), sends `credentials: "include"`, attaches `Authorization: Bearer <access_token>` and `X-CSRF-Token`, coalesces concurrent `401` refreshes into a single `POST /api/v1/auth/refresh`, and retries eligible requests at most once.
- `frontend/lib/auth/AuthProvider.tsx` attempts one safe startup refresh -> `GET /api/v1/auth/me`, clears all state on logout/expiry, and remounts protected pages cleanly across account switches.

---

## 2C. Role-Based Access Control (RBAC) & Admin Account Management (Phase 6B)

CLARA enforces three clinician/staff roles loaded authoritatively from PostgreSQL `users.role` on every authenticated request (so role changes take effect immediately, even for existing un-expired access tokens):

| Operation | `doctor` | `admin` | `auditor` |
| :--- | :---: | :---: | :---: |
| Login, `/auth/me`, logout, change own password | Yes | Yes | Yes |
| View clinical patient records & labs (`/patients/*`, `/retrieve`) | Assigned Only | Yes (All) | Assigned Only (Read-Only) |
| Generate summaries & ask clinical questions (`/summary-preview`, `/handoff-summary`, `/ask`) | Assigned Only | Yes (All) | No (`403`) |
| Use patient chatbot (`/chat/history`, `/chat`, `DELETE /chat/history`, `/chat/sessions/{id}`) | Assigned & Own Session Only | Own Session Only | No (`403`) |
| Admin account & assignment management (`/api/v1/admin/*`) | No (`403`) | Yes | No (`403`) |
| Read-only security/account metadata (`GET /api/v1/security/overview`) | No (`403`) | Yes | Yes |

> *Phases 6C–6E Enforced:* `doctor` and `auditor` accounts require an active `doctor_patient_assignments` record for every patient-specific route, `GET /api/v1/patients` applies the assignment filter in SQL prior to pagination and total counts, the Next.js frontend enforces clinician login, protected routes, and role-aware navigation, all security/clinical-access events are written to the SHA-256 hash-chained `audit_logs` table, and shared PostgreSQL-backed rate limiting + defensive HTTP security headers are enforced across routes.

All `/api/v1/admin/*` and `/api/v1/security/*` endpoints strictly require a verified Bearer JWT backed by an active database session (never bypassed in local dev) and emit `Cache-Control: no-store` and `Pragma: no-cache`.

| Method & Path | Role Required | Description |
| :--- | :--- | :--- |
| `POST /api/v1/admin/users` | `admin` | Create a clinician account (`201`). Validates email uniqueness (`409`), role (`doctor`/`admin`/`auditor`), and strong password policy (`422`), storing only an Argon2id hash. Rejects extra fields (mass-assignment protection). |
| `GET /api/v1/admin/users` | `admin` | Paginated clinician account listing (`limit` 1..100, `offset >= 0`) with optional filters: `role`, `is_active`, `department`, `search`. Never returns password hashes or tokens. |
| `GET /api/v1/admin/users/{user_id}` | `admin` | Retrieve safe account details, lockout state, and active session count (`404` if not found). |
| `PATCH /api/v1/admin/users/{user_id}` | `admin` | Update permitted fields (`full_name`, `role`, `department`, `unlock_account`). Prevents self-demotion (`400`) and demoting the last active admin (`409`). Role changes take effect immediately. |
| `POST /api/v1/admin/users/{user_id}/activate` | `admin` | Activate a clinician account and reset lockout counters. |
| `POST /api/v1/admin/users/{user_id}/deactivate` | `admin` | Deactivate a clinician account and immediately revoke all active sessions. Prevents self-deactivation (`400`) and deactivating the last active admin (`409`). |
| `POST /api/v1/admin/users/{user_id}/revoke-sessions` | `admin` | Immediately revoke all active sessions for the specified account. |
| `GET /api/v1/admin/overview` | `admin` | Safe aggregate account statistics (`total_accounts`, `active_accounts`, `inactive_accounts`, `locked_accounts`, `accounts_by_role`, `active_sessions`, security flags). Zero clinical patient data. |
| `GET /api/v1/security/overview` | `admin`, `auditor` | Read-only aggregate account and security posture metadata (zero clinical patient data, zero PII/secrets). |

---

## 2D. Admin Patient Assignment Management (`/api/v1/admin/assignments` — Phase 6C)

All patient assignment management routes require `admin` privileges (`require_admin`) and emit `Cache-Control: no-store`.

| Method & Path | Role Required | Description |
| :--- | :--- | :--- |
| `POST /api/v1/admin/assignments` | `admin` | Assign a patient (`subject_id`) to an active `doctor` or `auditor` (`doctor_user_id`), recording `assigned_by_user_id`. Rejects inactive/ineligible users (`400`), missing user/patient (`404`), and duplicate active assignments (`409`, reinforced by partial unique index). |
| `GET /api/v1/admin/assignments` | `admin` | Paginated assignment listing (`limit` 1..100, `offset >= 0`) with optional filters `doctor_user_id`, `subject_id`, and `is_active`. |
| `GET /api/v1/admin/users/{user_id}/assignments` | `admin` | List all active/revoked patient assignments for a specific clinician. |
| `DELETE /api/v1/admin/assignments/{assignment_id}` | `admin` | Soft-revoke an assignment (`is_active=false`, `revoked_at=now`), preserving history and immediately blocking subsequent clinician access (`403`). |
| `POST /api/v1/admin/assignments/{assignment_id}/restore` | `admin` | Restore a revoked assignment if the clinician is still active/eligible and no conflicting active assignment exists (`409` on conflict). |

---

## 3. Patient & Clinical Retrieval Endpoints (`/api/v1/patients`)

All patient endpoints validate `subject_id > 0` (`422` on non-integer or `<= 0`; `404` when `subject_id` does not exist in `patients`). Paginated endpoints accept `limit` (`1..200`) and `offset` (`>= 0`) and return `{ "items": [...], "pagination": { "total", "limit", "offset", "has_more" } }`.

| Method & Path | Query Parameters | Description |
| :--- | :--- | :--- |
| `GET /api/v1/patients` | `limit` (default `20`), `offset` (default `0`), `gender` (`M`/`F`, optional) | Paginated patient directory with admission and ICU stay counts |
| `GET /api/v1/patients/{subject_id}` | — | Patient demographics, structured record counts across all clinical tables, and explicit missing-data notices |
| `GET /api/v1/patients/{subject_id}/admissions` | `limit` (`50`), `offset` (`0`) | Chronological hospital encounters (`admittime DESC`) preserving nullable `deathtime`, `discharge_location`, `edregtime`, `edouttime` |
| `GET /api/v1/patients/{subject_id}/diagnoses` | `hadm_id` (optional), `limit` (`50`), `offset` (`0`) | ICD-9/ICD-10 diagnoses joined with `d_icd_diagnoses.long_title`, preserving string `icd_code` |
| `GET /api/v1/patients/{subject_id}/labs` | `hadm_id` (optional), `abnormal_only` (`false`), `limit` (`50`), `offset` (`0`) | Laboratory results joined with `d_labitems`, preserving nullable `hadm_id` (outpatient/ED labs) and nullable `valuenum` |
| `GET /api/v1/patients/{subject_id}/medications` | `hadm_id` (optional), `limit` (`50`), `offset` (`0`) | Prescriptions preserving string `ndc`, `gsn`, `formulary_drug_cd`, and `is_stoptime_before_starttime` |
| `GET /api/v1/patients/{subject_id}/procedures` | `hadm_id` (optional), `limit` (`50`), `offset` (`0`) | Combined hospital ICD procedures (`procedures_icd` + `d_icd_procedures`) and ICU bedside procedures (`icu_procedureevents` + `d_items`) |
| `GET /api/v1/patients/{subject_id}/timeline` | `hadm_id` (optional), `limit` (`50`), `offset` (`0`) | Unified chronological timeline (`event_time DESC`) across admissions, ICU stays, transfers, service handoffs, procedures, and microbiology |
| `GET /api/v1/patients/{subject_id}/icu-stays` | `limit` (`50`), `offset` (`0`) | Patient-scoped ICU stays (`icustays`) |
| `GET /api/v1/patients/{subject_id}/transfers` | `limit` (`50`), `offset` (`0`) | Patient-scoped care-unit and ED transfers (`transfers`, nullable `hadm_id` preserved) |
| `GET /api/v1/patients/{subject_id}/services` | `limit` (`50`), `offset` (`0`) | Clinical service transitions (`services`) reflecting physician team handoffs |
| `GET /api/v1/patients/{subject_id}/microbiology` | `limit` (`50`), `offset` (`0`) | Culture specimens, organisms, susceptibilities, and comments (`microbiologyevents`, nullable `hadm_id` preserved) |
| `GET /api/v1/patients/{subject_id}/summary-preview` | `use_llm` (default `true`) | Phase 3A longitudinal summary foundation using local Ollama with strict Pydantic validation and deterministic fallback |
| `GET /api/v1/patients/{subject_id}/handoff-summary` | `use_llm` (default `true`) | **Phase 3B:** Complete 9-section longitudinal physician handoff summary distinguishing database facts, LLM summary, derived lab trends, historical medication disclaimers, missingness, and verifiable `EvidenceItem` provenance |
| `GET /api/v1/patients/{subject_id}/labs/history` | `start_time`, `end_time`, `itemid`, `hadm_id`, `abnormal_only`, `ascending` (`true`), `limit` (`50`), `offset` (`0`) | **Phase 3B:** Date-range filtered, paginated laboratory history strictly scoped to `subject_id` |
| `GET /api/v1/patients/{subject_id}/labs/recent` | `hadm_id` (optional), `limit` (`50`), `offset` (`0`) | **Phase 3B:** Most recent recorded result per distinct laboratory `itemid` |
| `GET /api/v1/patients/{subject_id}/labs/trends` | `start_time`, `end_time`, `hadm_id`, `limit` (`50`), `offset` (`0`) | **Phase 3B:** Catalog of laboratory tests observed for this patient with measurement counts and latest values |
| `GET /api/v1/patients/{subject_id}/labs/trends/{itemid}` | `start_time`, `end_time`, `hadm_id`, `limit` (`100`), `offset` (`0`) | **Phase 3B:** Chronological trend series for one `itemid` with duplicate-timestamp detection, missing-numeric preservation, source-flag vs. derived-range distinction, and unit-safe delta calculation |
| `POST /api/v1/patients/{subject_id}/retrieve` | JSON body: `{"question": "...", "top_k": 10, "retrieval_mode": "auto\|sql\|vector\|hybrid", "sql_limit_per_domain": 12, "similarity_threshold": null, "hadm_id": null}` | **Phase 4C:** Patient-scoped hybrid retrieval returning SQL candidates, `pgvector` semantic matches, deduplicated weighted-fusion evidence, provenance references, retrieval metadata, and stage latency timings |
| `POST /api/v1/patients/{subject_id}/ask` | JSON body: `{"question": "...", "hadm_id": null, "use_llm": true, "retrieval_mode": "auto"}` | **Phase 3B + 4C + 5B:** Grounded clinician Q&A powered by hybrid SQL + `pgvector` retrieval fusion -> `[E#]`-indexed truncation-safe evidence context -> local Ollama (`llama3.2:latest`, configurable via `OLLAMA_MODEL` / `OLLAMA_NUM_CTX`) with strict `[E#]`-to-`source_reference` allowlist verification (or deterministic fallback / `insufficient_evidence_guard` for unavailable clinical notes, radiology reports, drug allergies, and social history) |
| `GET /api/v1/patients/{subject_id}/chat/history` | — | **Phase 3D + 6C:** Retrieve or initialize the authenticated clinician's isolated persistent chat session and chronological history strictly for `(owner_user_id, subject_id)`. Legacy pre-auth sessions (`is_legacy=true`) are never exposed. |
| `GET /api/v1/patients/{subject_id}/chat/sessions/{session_id}` | — | **Phase 6C:** Retrieve a specific chat session by ID strictly if owned by `(owner_user_id, subject_id)` and not legacy (`404` for other clinicians' sessions, even for admins). |
| `POST /api/v1/patients/{subject_id}/chat` | JSON body: `{"message": "...", "hadm_id": null, "use_llm": true}` (`extra="forbid"`) | **Phase 3D + 4C + 6C:** Send a patient-scoped chat message using same-clinician, same-patient follow-up context -> hybrid SQL + `pgvector` retrieval -> local Ollama (or deterministic fallback) -> persist strictly under `(session_id, subject_id, owner_user_id)`. |
| `DELETE /api/v1/patients/{subject_id}/chat/history` | — | **Phase 3D + 6C:** Clear ONLY the authenticated clinician's persistent chat messages for `subject_id` without affecting any other clinician's or legacy session. |

### Example `POST /api/v1/patients/{subject_id}/ask` Request & Response Structure

**Request:**
```json
{
  "question": "What were this patient's previous hospital admissions and diagnoses?",
  "hadm_id": null,
  "use_llm": true
}
```

**Response structure (fields only — no real patient values shown):**
```json
{
  "subject_id": 10000032,
  "hadm_id_filter": null,
  "routed_domains": ["admissions", "diagnoses"],
  "answer_status": "supported | partially_supported | insufficient_evidence",
  "generation_mode": "ollama_local | deterministic_fallback | insufficient_evidence_guard",
  "model_used": "llama3.2:latest",
  "fallback_reason": null,
  "answer": "Concise evidence-grounded clinical answer...",
  "direct_database_facts": ["... [admissions:<hadm_id>]"],
  "derived_observations": [],
  "missing_or_unavailable_information": ["..."],
  "cited_references": ["admissions:<hadm_id>", "diagnoses_icd:..."],
  "evidence": [
    {
      "source_table": "admissions",
      "source_record_id": "<hadm_id>",
      "source_reference": "admissions:<hadm_id>",
      "subject_id": 10000032,
      "hadm_id": 12345678,
      "stay_id": null,
      "event_time": "ISO-8601 timestamp",
      "description": "Structured database fact summary",
      "value": null,
      "unit": null,
      "evidence_kind": "database_fact"
    }
  ],
  "dataset_limitations": [
    "Dataset is MIMIC-IV Clinical Database Demo 2.2 (100 patients, 22 structured tables; not full MIMIC-IV).",
    "No note/ module exists in this dataset: discharge summaries, radiology reports, and clinical notes are unavailable."
  ],
  "retrieval_metadata": {
    "requested_mode": "auto",
    "executed_mode": "hybrid",
    "query_intent": "diagnosis_medication",
    "sql_result_count": 12,
    "vector_result_count": 4,
    "fused_result_count": 15,
    "deduplicated_overlap_count": 1,
    "context_truncated": false,
    "timing": {
      "sql_ms": 38.2,
      "vector_embed_ms": 310.5,
      "vector_search_ms": 11.4,
      "vector_total_ms": 321.9,
      "fusion_ms": 0.2,
      "total_ms": 390.1
    }
  }
}
```

### Example `POST /api/v1/patients/{subject_id}/retrieve` Request & Response Structure

**Request:**
```json
{
  "question": "Does this patient have kidney or cardiac failure?",
  "top_k": 10,
  "retrieval_mode": "auto",
  "sql_limit_per_domain": 12,
  "similarity_threshold": 0.35,
  "hadm_id": null
}
```

**Response structure (fields only — no real patient values shown):**
```json
{
  "subject_id": 10000032,
  "hadm_id_filter": null,
  "retrieval_mode": "sql | vector | hybrid | none",
  "sql_results": [],
  "vector_results": [],
  "fused_evidence": [
    {
      "source_table": "diagnoses_icd",
      "source_record_id": "<hadm_id>:<seq_num>",
      "source_reference": "diagnoses_icd:<subject_id>:<hadm_id>:<seq_num>",
      "subject_id": 10000032,
      "hadm_id": 12345678,
      "stay_id": null,
      "event_time": "ISO-8601 timestamp or null",
      "description": "Structured database fact or semantic snippet",
      "retrieval_method": "sql | vector | hybrid",
      "sql_score": 1.0,
      "vector_score": 0.84,
      "cosine_similarity": 0.84,
      "fused_score": 1.0
    }
  ],
  "source_references": ["diagnoses_icd:..."],
  "retrieval_metadata": {
    "requested_mode": "auto",
    "executed_mode": "hybrid",
    "query_intent": "semantic_clinical_context",
    "sql_weight": 0.65,
    "vector_weight": 0.35,
    "overlap_bonus": 0.1,
    "similarity_threshold": 0.35,
    "sql_result_count": 0,
    "vector_result_count": 2,
    "fused_result_count": 2,
    "deduplicated_overlap_count": 0,
    "vector_fallback_reason": null,
    "notes_module_available": false
  },
  "timing": {
    "sql_ms": 0.0,
    "vector_embed_ms": 320.0,
    "vector_search_ms": 12.1,
    "vector_total_ms": 332.1,
    "fusion_ms": 0.05,
    "total_ms": 365.4
  }
}
```

---

## 4. Phase 6E — Tamper-Evident Security Audit Endpoints (Admin & Auditor Only)

All `/api/v1/security/audit-logs*` endpoints require an authenticated `admin` or `auditor` JWT (`require_auditor_or_admin`), set `Cache-Control: no-store`, and are strictly **read-only** (zero update or delete endpoints exist).

| Method | Path | Role | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/v1/security/audit-logs` | `admin`, `auditor` | Paginated (`limit` 1–100, `offset >= 0`) security audit log viewer with filters: `actor_user_id`, `action`, `outcome`, `resource_type`, `subject_id`, `request_id`, `start_time`, `end_time`. |
| `GET` | `/api/v1/security/audit-logs/verify` | `admin`, `auditor` | Runs full SHA-256 hash-chain verification across all `audit_logs` rows ordered by `id ASC`, reporting `valid`, `checked_count`, `latest_event_id`, `latest_event_hash`, `first_invalid_id`, `first_invalid_event_id`, `failure_reason`, `verified_at`, and `chain_limitation_note`. |

---

## 5. Standard Error Responses

Internal stack traces, SQL queries, and credentials are never returned to clients. Every JSON error payload includes `request_id` matching the `X-Request-ID` response header.

| HTTP Status | `error` Code | Trigger |
| :--- | :--- | :--- |
| `400` | `http_error` | Disallowed self-targeted administrative operation (e.g., admin attempting to deactivate or demote their own account, or reusing current password) |
| `401` | `http_error` | Missing, expired, revoked, or invalid Bearer JWT / refresh token (or `X-API-Key` if legacy service token is configured) |
| `403` | `http_error` | Authenticated caller lacks required RBAC role permission, lacks active patient assignment, or failed Origin/CSRF validation |
| `404` | `patient_not_found` / `http_error` | Requested `subject_id` (clinical routes) or `user_id` (admin routes) does not exist |
| `409` | `http_error` | Conflict such as duplicate account email, duplicate active assignment, or attempting to deactivate/demote the last active administrator |
| `422` | `validation_error` | Invalid path/query/body parameter type, range, email format, role value, extra mass-assignment field, or password-policy violation |
| `423` | `http_error` | Clinician account temporarily locked after repeated failed login attempts |
| `429` | `rate_limit_exceeded` | Caller exceeded configured shared fixed-window rate limit (includes `Retry-After` and `X-RateLimit-*` headers) |
| `503` | `database_error` / `llm_*` / `audit_unavailable` / `rate_limit_unavailable` | Local PostgreSQL or local Ollama unavailable, or fail-closed critical audit/rate-limit storage error |
| `500` | `internal_server_error` | Generic safe fallback for unexpected server errors |
