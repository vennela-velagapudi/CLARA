# CLARA — System Architecture

This document defines the target architecture and engineering constraints established in **Phase 0** for **CLARA (Clinical Longitudinal Analysis and Retrieval Assistant)**. No application runtime code is implemented in Phase 0; this blueprint governs Phases 1–4.

---

## 1. Architectural Objectives

1. **Longitudinal Continuity:** Reconstruct clear, chronological patient histories across admissions (`hadm_id`) for each patient (`subject_id`) to support physician handoffs and care transitions.
2. **Evidence-Grounded Retrieval:** Combine exact relational queries (SQL) with semantic vector retrieval (`pgvector` + Sentence Transformers) strictly scoped to a single patient.
3. **Clinical Safety & Honesty:** Preserve missing clinical data explicitly, never fabricate medical records, attach verifiable source references to every generated statement, and provide a deterministic non-LLM fallback when local inference is unavailable.
4. **Local-First Privacy:** Keep all MIMIC-IV clinical data local, outside Git, and processed through local models (Ollama + local Sentence Transformers) by default.

---

## 2. High-Level System Architecture

```text
+-----------------------------------------------------------------------+
|                    Frontend (Next.js 16 / React 19)                   |
|   TypeScript | Tailwind CSS v4 | Recharts | Lucide React | Jest       |
|   - Patient Selector & Handoff Overview                               |
|   - Longitudinal Timeline & Lab/Vital Trend Charts                    |
|   - Patient-Scoped Clinical Q&A with Source Citations                 |
+-----------------------------------+-----------------------------------+
                                    | HTTPS / JSON (Localhost)
                                    v
+-----------------------------------------------------------------------+
|                  Backend API & AI Service (FastAPI)                   |
|   Python | SQLAlchemy | Pydantic | Pytest                             |
|   - Patient-Scoped Query Router (enforces subject_id / hadm_id scope) |
|   - Structured SQL Retrieval Service                                  |
|   - Vector Retrieval Service (when unstructured text is available)    |
|   - Evidence Grounding & Source Citation Formatter                    |
|   - Local LLM Adapter (Ollama) + Deterministic Fallback Engine        |
+------------------+----------------------------------+-----------------+
                   |                                  |
                   v                                  v
+-------------------------------------+   +-----------------------------+
|     PostgreSQL + pgvector           |   |   Local AI Runtime          |
|  - Verified MIMIC-IV Relational     |   |  - Ollama (Local LLM)       |
|    Tables (subject_id, hadm_id)     |   |  - Sentence Transformers    |
|  - Clinical Text Embeddings         |   |    (Local Embeddings)       |
|    (pgvector, patient-indexed)      |   +-----------------------------+
+------------------+------------------+
                   ^
                   | Validated ETL (Phase 1+)
+-----------------------------------------------------------------------+
|              Data Engineering & Validation Layer                      |
|   Pandas | NumPy | PyArrow | Python Validation Scripts                |
|   - Phase 0: scripts/inspect_dataset.py (metadata-only inventory)     |
|   - Phase 1: Schema verification, integrity checks, local ingestion   |
+------------------+----------------------------------------------------+
                   ^
                   | Read-Only Local Access
+-----------------------------------------------------------------------+
|          External Raw Dataset (OUTSIDE Git Repository)                |
|   Local MIMIC-IV Directory (e.g., mimic-iv-clinical-database-demo-2.2)|
+-----------------------------------------------------------------------+
```

---

## 3. Component Breakdown

### 3.1 Frontend (Implemented in Phase 3C — `frontend/`)
- **Framework:** Next.js 16 (App Router) with React 19 and strict TypeScript.
- **Styling & Icons:** Tailwind CSS v4 (clinical light-neutral palette with muted teal accents) and Lucide React.
- **Visualization:** Recharts for chronological lab trend charts with explicit mixed-unit chart suppression, non-numeric missing-value guards, and source reference-range lines only when consistent bounds exist.
- **Pages & Routing:** Dashboard (`/`, `/dashboard`), Patient Directory (`/patients`), Patient Profile (`/patients/[subject_id]`, including the embedded Phase 3D **"Ask CLARA about this Patient"** persistent chatbot), Clinical Timeline (`/patients/[subject_id]/timeline`), Laboratory Trends (`/patients/[subject_id]/labs`), Longitudinal Handoff Summary (`/patients/[subject_id]/handoff`), and Clinical Assistant Q&A (`/patients/[subject_id]/assistant`).
- **Centralized Typed API Client (`frontend/lib/api/client.ts` & `frontend/lib/types/api.ts`):** Connects exclusively to the local FastAPI backend (`NEXT_PUBLIC_API_BASE_URL`, defaulting to `http://127.0.0.1:8000`) with explicit `ApiError` handling and zero direct database or external LLM calls.
- **Testing:** Jest + React Testing Library (`frontend/__tests__/`, 8 suites / 23 tests).
- **Design Principle:** Display expandable traceable `EvidenceItem` provenance alongside every AI-assisted summary and Q&A response, clearly separate direct database facts from derived observations and LLM synthesis, disclose historical-medication and MIMIC-IV Demo 2.2 limitations, and surface `deterministic_fallback` and `insufficient_evidence` states transparently.

### 3.2 Backend & API
- **Framework:** FastAPI with Pydantic request/response schemas and SQLAlchemy ORM/Core.
- **Patient-Scoping Enforcement:** Every clinical endpoint and retrieval call requires an explicit `subject_id` (and optional `hadm_id`), enforced at the database query predicate level—never solely in application post-filtering.
- **Testing:** Pytest.

### 3.3 Data Storage (`PostgreSQL` + `pgvector`-ready Schema — Implemented in Phase 2)
- **Normalized Relational Schema (`backend/db/models.py`, `alembic/`):** Implements all 22 cleaned MIMIC-IV Demo 2.2 clinical and dictionary tables (`patients`, `admissions`, `d_icd_diagnoses`, `diagnoses_icd`, `drgcodes`, `d_labitems`, `labevents`, `pharmacy`, `prescriptions`, `emar`, `d_icd_procedures`, `procedures_icd`, `icustays`, `d_items`, `icu_chartevents`, `icu_inputevents`, `icu_outputevents`, `icu_procedureevents`, `transfers`, `services`, `omr`, `microbiologyevents`) managed exclusively through Alembic migrations (`0001_initial_mimic_iv`).
- **Relational Integrity & Nullable Linkages:** Enforces foreign keys on `subject_id`, `hadm_id`, `stay_id`, `itemid`, and `(icd_code, icd_version)` while keeping `hadm_id` explicitly nullable on `labevents`, `emar`, `transfers`, and `microbiologyevents` (and absent on outpatient `omr`) so outpatient/ED-adjacent events are preserved.
- **Clinical Code & Missingness Preservation:** Stores `icd_code`, `drg_code`, `ndc`, `gsn`, `formulary_drug_cd`, `emar_id`, and `poe_id` as `VARCHAR`/`TEXT` (preserving leading zeros and multi-code `gsn` strings) and retains SQL `NULL` values without zero-imputation.
- **Query Optimization:** Uses targeted composite indexes on `(subject_id, charttime/starttime/intime/admittime)`, `(hadm_id, ...)`, `(stay_id, itemid, charttime)`, `(stay_id, starttime, endtime)`, `(icd_code, icd_version)`, and `storetime`.
- **Vector Storage (`clinical_embeddings` — Populated in Phase 4B):** Provisioned via Alembic (`0001_initial_mimic_iv` -> `0003_enable_pgvector_768`) on Docker `pgvector/pgvector:pg16` (`PostgreSQL 16.16`, `pgvector 0.8.7`). Uses native `vector(768)` (local Ollama `nomic-embed-text:latest`) with an HNSW cosine index (`ix_clinical_embeddings_embedding_hnsw_cosine` using `vector_cosine_ops`) and patient-scoped `subject_id`/`hadm_id`/`stay_id` foreign keys. Phase 4B indexed `38,883` structured clinical documents across 10 domains covering all `100` patients (`338 MB` total table + TOAST + HNSW index; no clinical `note/` module exists in Demo 2.2).
- **Reproducible Ingestion (`scripts/database/ingest_parquet.py`):** Loads Parquet files in strict FK topological order using transactional `psycopg` `COPY` into temp staging tables + `INSERT ... ON CONFLICT DO NOTHING` for safe idempotent reruns.
- **Patient-Specific Persistent Chatbot Storage (`0002_patient_chat_tables` -> `0005_patient_access_and_chat` — Phases 3D & 6C):** `patient_chat_sessions` and `patient_chat_messages` enforce strict per-clinician, per-patient ownership via `owner_user_id`, partial unique index `uq_patient_chat_sessions_owner_subject` (`WHERE owner_user_id IS NOT NULL`), and dual composite foreign keys `(session_id, subject_id)` and `(session_id, subject_id, owner_user_id) ON DELETE CASCADE`. Pre-Phase-6C legacy chat sessions are preserved explicitly with `owner_user_id=NULL, is_legacy=true` and isolated from ordinary clinician endpoints.
- **Authentication, RBAC, Patient Assignment & Frontend Session Security (`0004_auth_users_and_sessions` & `0005_patient_access_and_chat` — Phases 6A–6D):** Adds `users` (Argon2id password hashes, `doctor`/`admin`/`auditor` roles, lockout state), `auth_sessions` (SHA-256 refresh tokens with single-use rotation & replay-family revocation), and `doctor_patient_assignments` (partial unique index on active rows, soft-revocation history). Every patient-specific route enforces authentication, authoritative DB role checks (`backend/core/rbac.py`), and active clinician-to-patient assignment authorization (`require_patient_access`), while `GET /api/v1/patients` filters by assignment in SQL before pagination. The Next.js frontend authenticates with in-memory Bearer access tokens, `HttpOnly` `SameSite=Lax` refresh cookies, double-submit `X-CSRF-Token`, and single-flight token refresh.
- **Tamper-Evident Audit Logging, Shared Rate Limiting & Defensive Headers (`0006_audit_and_rate_limits` — Phase 6E):** Adds append-only, SHA-256 hash-chained `audit_logs` protected by PostgreSQL trigger `trg_audit_logs_immutable` (blocking `UPDATE`/`DELETE`), `pg_advisory_xact_lock` concurrency ordering, strict secret/clinical sanitization, configurable fail-closed persistence on critical security events, and read-only `/api/v1/security/audit-logs*` endpoints; adds PostgreSQL-backed `rate_limit_buckets` with atomic `INSERT ... ON CONFLICT DO UPDATE` upserts and identity-aware throttling across login, refresh, password change, admin writes, clinical AI/chat, and hybrid retrieval; and enforces defensive HTTP security headers + `X-Request-ID` correlation via `backend/core/middleware.py` and `frontend/next.config.ts`.

### 3.4 Data Engineering Pipeline
- **Tools:** Pandas, NumPy, PyArrow, and standalone Python validation scripts.
- **Schema-First Rule:** Preprocessing scripts may only be written after reviewing the metadata-only audit generated by `scripts/inspect_dataset.py`. Table and column names must never be assumed from generic Kaggle examples.

### 3.5 AI, Hybrid Retrieval & Grounding (Phase 3A, 3B, 4B & 4C Implemented)
- **Structured SQL Retrieval & Clinical Intelligence (Phase 3A & 3B):**
  - **Patient-scoped SQL repositories (`backend/retrieval/clinical_repository.py`, `backend/retrieval/lab_repository.py`):** Exact parameterized retrieval across all 10 clinical domains plus chronological lab trend aggregation (`labs/history`, `labs/recent`, `labs/trends`, `labs/trends/{itemid}`).
  - **Clinical Handoff Summary (`backend/services/handoff_service.py`):** Retrieves 9 structured clinical sections + traceable `EvidenceItem` provenance + derived unit-safe lab deltas + explicit historical-medication disclaimers, synthesizes via local Ollama `llama3.2:latest` with native JSON Schema validation, and falls back deterministically on timeout/error.
- **Vector Embeddings & Patient-Scoped Semantic Search (Phase 4B):**
  - Local-only `OllamaEmbeddingProvider` (`backend/retrieval/embeddings.py`, blocks non-local endpoints when `ALLOW_EXTERNAL_LLM=false`) + deterministic null-preserving `clinical_text_builder.py` + resumable/idempotent `ClinicalEmbeddingPipeline` (`backend/retrieval/embedding_pipeline.py`).
  - `38,883 / 38,883` (`100.00%`) structured clinical embeddings stored in `clinical_embeddings` (`vector(768)` + HNSW cosine index) with strictly patient-scoped `search_patient_embeddings()` (`WHERE subject_id = :subject_id`) and live coverage reporting at `GET /api/v1/health/embeddings`.
- **Hybrid SQL + pgvector Retrieval Fusion (Implemented in Phase 4C):**
  - **Deterministic Query Router (`backend/retrieval/query_router.py`):** Classifies clinician questions into 10 explicit intents (`exact_factual`, `historical_longitudinal`, `lab_trend`, `diagnosis_medication`, `timeline`, `broad_summary`, `semantic_clinical_context`, `missing_data`, `unsupported_clinical_notes`, `out_of_scope`) and selects `sql`, `hybrid`, or `none` (guarding unsupported clinical notes/radiology/allergies).
  - **Hybrid Retrieval & Fusion (`backend/retrieval/hybrid_retrieval.py`, `POST /api/v1/patients/{subject_id}/retrieve`):** Combines exact SQL results with local `pgvector` cosine matches (`WHERE subject_id = :subject_id`), deduplicates on canonical `(source_table, source_record_id)` while preserving exact SQL fields, and ranks via configurable weighted fusion (`fused_score = min(1.0, 0.65 * sql_score + 0.35 * vector_score + 0.10 * I[both])`). Gracefully degrades to SQL with explicit `vector_fallback_reason` if local embeddings or pgvector are unavailable.
  - **Evidence Context Builder & Grounded Prompting (`backend/retrieval/evidence_context.py`, `backend/llm/intelligence_prompts.py` — Enhanced in Phase 5B):** Verifies single-patient identity on every item, assigns stable `E1..En` provenance IDs mapped 1-to-1 to exact `source_reference`, renders compact `EXACT_SQL` / `HYBRID_SQL_AND_VECTOR` / `SEMANTIC_VECTOR` formatted evidence blocks with explicit `NULL`/`MISSING` values and exact SQL domain counts, filters `direct_database_facts` post-truncation so evicted references never leak, enforces `OLLAMA_NUM_CTX=6144` and item/character budgets, and expands valid `[E#]` citations strictly against retrieved evidence in `ClinicianQAService` (`POST /ask`) and `PatientChatService` (`POST /chat`).
- **Deterministic Fallback:**
  - Whenever local Ollama is unavailable, times out, or fails Pydantic validation, CLARA returns a deterministic, template-structured clinical handoff or Q&A response built directly from the verified PostgreSQL evidence with full `EvidenceItem` citations.
- **Offline Evaluation & Dual-Score Benchmarking (Implemented in Phases 5A & 5B — `scripts/evaluation/`):**
  - Phase 5A benchmarks `sql_only`, `vector_only`, `hybrid`, and `auto_routed` retrieval across 33 SQL-derived cases and 11 clinical categories (`tests/test_phase5a_evaluation.py`). Phase 5B adds strict **Pure LLM vs. Fallback-Assisted** answer-quality scoring, local Ollama model hardware comparisons (`llama3.2:latest` default on 6 GB GPU vs. `llama3:latest` optional for higher VRAM), a fresh patient-disjoint 11-case holdout split, and 10 grounding/robustness tests (`tests/test_phase5b_grounding.py`). Exports strictly sanitized, clinical-text-free JSON results to `docs/evaluation/` and keeps local ground-truth datasets in gitignored `data/evaluation/`. CLARA is a research prototype and is not clinically validated.

---

## 4. Security & Privacy Boundaries

| Boundary | Enforcement |
| :--- | :--- |
| **Git Repository** | Protected by `.gitignore` (`data/*`, `!data/README.md`, `*.csv`, `*.csv.gz`, `*.parquet`, `*.db`, `.env`). Raw MIMIC-IV data stays in an external local folder. |
| **External AI APIs** | Disabled by default (`ALLOW_EXTERNAL_LLM=false`). Permitted only after explicit verification against the applicable MIMIC data-use agreement. |
| **Logging & Telemetry** | `LOG_CLINICAL_CONTENT=false`. Never print patient records, clinical text, or row values in logs, exceptions, or audit reports. |
| **Coding Agents** | Raw clinical records must never be read into or shared with coding agents; agents work exclusively from schemas, code, and metadata-only inventories. |
