# CLARA — Phase 3D Patient-Specific Chatbot Implementation Report

**Phase:** 3D Enhancement — Dedicated Per-Patient Persistent Chatbot  
**Dataset:** MIMIC-IV Clinical Database Demo 2.2 (100 patients, 22 structured SQL tables; no `note/` module)  
**Privacy Notice:** Contains structural design, database schema, API contracts, and verification metadata only. Zero raw MIMIC-IV clinical records are included.

---

## 1. Objective & Architecture Summary

Phase 3D extends CLARA without altering or removing any existing functionality (Dashboard, Patients Directory, Patient Profile, Clinical Timeline, Lab Trends, Handoff Summary, or the standalone Clinical Assistant page remain intact).

A dedicated section titled **"Ask CLARA about this Patient"** is embedded directly below the existing clinical summary inside each patient's profile page (`/patients/[subject_id]`). Every patient has an independent persistent chat session backed by PostgreSQL, strictly isolated retrieval, same-patient follow-up context, local Ollama synthesis, deterministic fallback, and explicit `insufficient_evidence` safeguards.

---

## 2. Database Schema & Alembic Migration (`0002_patient_chat_tables`)

Added to `backend/db/models.py` and migrated via `alembic/versions/0002_patient_chat_tables.py` (`0001_initial_mimic_iv -> 0002_patient_chat_tables`):

1. **`patient_chat_sessions`**:
   - `session_id` (`BIGSERIAL`, primary key)
   - `subject_id` (`BIGINT`, `FK -> patients.subject_id`, `UNIQUE` — one dedicated session per patient)
   - `UNIQUE (session_id, subject_id)` (supports composite FK enforcement on messages)
   - `created_at`, `updated_at` (`TIMESTAMPTZ`)
2. **`patient_chat_messages`**:
   - `message_id` (`BIGSERIAL`, primary key)
   - `session_id` (`BIGINT`), `subject_id` (`BIGINT`, `FK -> patients.subject_id`)
   - **Composite Foreign Key:** `(session_id, subject_id) -> patient_chat_sessions(session_id, subject_id) ON DELETE CASCADE` — physically prevents inserting a message for one patient into another patient's session at the database constraint level.
   - `role` (`user` | `assistant`), `content` (`TEXT`), `answer_status`, `generation_mode`, `model_used`, `fallback_reason`
   - Structured grounding columns (`JSONB` in PostgreSQL / `JSON` in SQLite tests): `routed_domains_json`, `direct_facts_json`, `derived_observations_json`, `missing_info_json`, `cited_references_json`, `evidence_json`
   - Composite indexes on `(subject_id, created_at, message_id)` and `(session_id, created_at, message_id)`.

---

## 3. Backend Services & API Endpoints

- **Schemas (`backend/schemas/chat.py`):** `PatientChatMessageRequest`, `PatientChatMessageItem`, `PatientChatHistoryResponse`, `PatientChatTurnResponse`, `PatientChatClearResponse`.
- **Repository (`backend/retrieval/chat_repository.py`):** Validates `subject_id` exists (`404` otherwise), filters every query by both `subject_id` and `session_id`, verifies `session.subject_id == answer.subject_id == ev.subject_id` before committing, and scopes `DELETE` strictly to `(session_id, subject_id)`.
- **Conversation-Aware Q&A (`backend/services/qa_service.py` & `backend/services/chat_service.py`):**
  - Reuses `ClinicianQAService`, `ClinicalRepository`, `LabTrendRepository`, and local `OllamaClient`.
  - Added `missing_data` and `timeline` routing so all 10 clinical question categories (medical history, admissions, diagnoses, medications, recent labs, lab changes over time, procedures, ICU stays, clinical timeline, and missing records) return evidence-grounded answers with citations.
  - Loads up to 6 recent turns strictly from the **same** `subject_id`'s session for follow-up context (e.g., `"What about the previous admission?"`) while never overriding the `insufficient_evidence` guard for unavailable clinical notes/radiology/allergies.
- **API Routes (`backend/api/v1/chat.py`, CORS updated to include `DELETE`):**
  - `GET /api/v1/patients/{subject_id}/chat/history`
  - `POST /api/v1/patients/{subject_id}/chat`
  - `DELETE /api/v1/patients/{subject_id}/chat/history`

---

## 4. Frontend Integration

- **Component (`frontend/components/clinical/PatientChatbotSection.tsx`):** Embedded into `frontend/components/patients/PatientProfileView.tsx` with `key={detail.subject_id}` so switching patients immediately reloads the target patient's independent chat history.
- **UX Features:** Clear `Patient #{subjectId}` and session badge, welcome card with clickable starter prompts, distinct user/assistant message layout, `Enter` to send / `Shift+Enter` for newline, loading spinner, inline error banner with **Retry**, **Clear Chat** with inline confirmation dialog, `insufficient_evidence` notice, and expandable `EvidenceList` provenance citations.

---

## 5. Verification Results

| Check | Command | Observed Outcome |
| :--- | :--- | :--- |
| **Alembic Migration** | `.venv\Scripts\python.exe -m alembic upgrade head` | **PASSED** (`0001_initial_mimic_iv -> 0002_patient_chat_tables (head)`) |
| **Backend Pytest Suite** | `.venv\Scripts\python.exe -m pytest tests/ -v` | **PASSED** (`43/43` passed in `8.24s`, including 5 new Phase 3D isolation/follow-up tests and all 10 live PostgreSQL checks) |
| **Frontend TypeScript** | `npm --prefix frontend run typecheck` | **PASSED** (`0` errors) |
| **Frontend ESLint** | `npm --prefix frontend run lint` | **PASSED** (`0` errors, `0` warnings) |
| **Frontend Jest Suite** | `npm --prefix frontend run test:ci` | **PASSED** (`8/8` suites, `23/23` tests passed in `14.95s`, including patient switching, persistence across remount, Enter-to-send, Retry, and Clear Chat confirmation) |
| **Live Integration Check** | Live PostgreSQL (`:5433`) + FastAPI (`:8000`) + Next.js (`:3000`) | **PASSED** (separate sessions verified, CORS `DELETE` preflight verified, grounded & unsupported Q&A verified, cross-patient isolation verified, `DELETE /chat/history` cleanup verified, HTTP `200` on `/patients/{subject_id}`) |
