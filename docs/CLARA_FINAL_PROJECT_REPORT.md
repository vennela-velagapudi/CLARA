# CLARA: Clinical Longitudinal Analysis and Retrieval Assistant — Final Project Report

**Repository:** `https://github.com/vennela-velagapudi/CLARA`  
**Date:** December 1, 2026  
**Dataset:** MIMIC-IV Clinical Database Demo 2.2 (`100` de-identified patients, structured `hosp/` and `icu/` modules only)  
**Project Status:** Finalized Research Prototype (Phases 0 through 6F Verified)

> **Academic & Clinical Disclaimer:** CLARA is an academic research and software-engineering prototype built exclusively on the de-identified MIMIC-IV Clinical Database Demo 2.2 dataset. CLARA is **not** clinically validated, does **not** perform medical diagnosis or treatment recommendations, does **not** retrieve unstructured clinical free-text notes (because MIMIC-IV Demo 2.2 contains no `note/` module), has **not** undergone independent security certification or penetration testing, and is **not** production-ready for live patient care.

---

## 1. Project Overview and Motivation

Hospital care is increasingly delivered across rotating shift teams, inpatient services, intensive care units (ICUs), and multi-admission longitudinal timelines. When responsibility transfers between physicians—during shift handoffs, ICU-to-ward transfers, or readmissions—incoming clinicians must reconstruct a patient's trajectory across hundreds or thousands of laboratory tests, medication orders, diagnoses, procedures, microbiology cultures, and care-unit transfers within minutes.

**CLARA (Clinical Longitudinal Analysis and Retrieval Assistant)** is a local-first clinical informatics prototype designed to assist physicians with longitudinal patient review and evidence-grounded clinical question answering. Rather than relying on cloud-hosted generative AI or unverified free-text synthesis, CLARA combines exact structured relational queries (PostgreSQL 16), local semantic vector search (`pgvector 0.8.7` + Ollama `nomic-embed-text:latest`), local LLM synthesis (Ollama `llama3.2:latest`), deterministic fallback guarantees, strict patient-level access controls, and tamper-evident security auditing.

---

## 2. Problem Statement

Clinicians reviewing longitudinal electronic health records (EHRs) face four compounding challenges:

1. **Fragmented Longitudinal Records:** Patient histories span multiple relational tables (demographics, admissions, diagnoses, laboratory measurements, prescriptions, procedures, ICU stays, transfers, services, and microbiology), making rapid cross-encounter synthesis time-consuming.
2. **Hallucination & Provenance Risk in Clinical LLMs:** Standard LLM chatbots can fabricate clinical values, conflate historical prescriptions with active medications, omit missing-data disclosures, or mix records across patients if retrieval is not strictly patient-scoped and citation-verified.
3. **Privacy & Data-Use Constraints:** Datasets such as MIMIC-IV prohibit unauthorized redistribution or transmission of clinical records to third-party cloud LLM APIs, requiring local-only inference and strict zero-leak logging.
4. **Access Governance & Accountability:** Even in prototype clinical decision-support interfaces, multi-clinician environments require authenticated clinician accounts, role separation (`doctor`, `admin`, `auditor`), doctor-to-patient assignment boundaries, private per-clinician chat sessions, and verifiable audit trails.

---

## 3. Research Objectives

CLARA was engineered across seven major development stages (Phases 0–6F) to achieve the following research objectives:

1. Build a reproducible, metadata-audited, schema-faithful ETL pipeline for MIMIC-IV Clinical Database Demo 2.2 that preserves relational integrity, string-formatted medical codes, nullable admission links, and clinically meaningful missingness.
2. Design a normalized PostgreSQL 16 + `pgvector` schema supporting both exact SQL retrieval and strictly patient-scoped semantic search.
3. Implement hybrid SQL + vector retrieval with deterministic query routing, canonical deduplication, and explicit abstention on unsupported clinical-note requests.
4. Deliver evidence-grounded handoff summaries, lab trend analysis, clinician Q&A, and a persistent patient-specific chatbot powered by local-only Ollama models with deterministic fallback and strict `[source_reference]` validation.
5. Quantitatively benchmark retrieval strategies (`sql_only`, `vector_only`, `hybrid`, `auto_routed`) and local LLM grounding performance using transparent, deterministic, dual-scored offline evaluation.
6. Implement defense-in-depth application security covering Argon2id + JWT authentication, `HttpOnly` refresh cookies + CSRF protection, RBAC, doctor-patient assignment enforcement, per-user chat ownership, tamper-evident SHA-256 audit logging, shared rate limiting, and defensive security headers.
7. Provide an intuitive Next.js 16 + React 19 clinician web application backed by comprehensive automated regression tests and honest documentation of capabilities and limitations.

---

## 4. MIMIC-IV Demo 2.2 Dataset Description

CLARA uses **MIMIC-IV Clinical Database Demo 2.2**, a publicly available de-identified demo cohort stored strictly outside the Git repository:

- **Cohort Size:** `100` de-identified patients (`275` hospital admissions, `140` ICU stays).
- **Raw Inventory (Audited in Phase 0):** `35` local files (`32` `.csv` tables, `3` metadata text files), `128.49 MB`, `1,398,600` total tabular rows, `0` exact duplicate rows.
- **Modules Present:** `hosp/` (`22` tables), `icu/` (`9` tables), and root `demo_subject_id.csv`.
- **Absence of Clinical Notes (`note/` Module):** MIMIC-IV Demo 2.2 **does not include the `note/` module**. There are no discharge summaries, progress notes, nursing notes, radiology narratives, allergy lists, or social-history tables. CLARA explicitly surfaces `notes_module_available: false` in API payloads, prompts, UI banners, and documentation, and deterministically abstains when clinicians ask for clinical-note content.

---

## 5. Data Cleaning and Preprocessing

Phase 1 implemented a modular, deterministic data-cleaning pipeline under `scripts/data_cleaning/` orchestrated by `scripts/clean_dataset.py`:

- **Table Selection:** Selected `22` high-value clinical and dictionary tables (`1,091,288` rows total) and excluded `10` redundant or non-clinical helper tables (`demo_subject_id`, `hcpcsevents`, `d_hcpcs`, `emar_detail`, `poe`, `poe_detail`, `provider`, `datetimeevents`, `ingredientevents`, `caregiver`).
- **Clinical Code Preservation:** `icd_code`, `drg_code`, `ndc`, `gsn`, `formulary_drug_cd`, `emar_id`, and `poe_id` are loaded and stored strictly as strings so leading zeros (e.g., `60` rows in `diagnoses_icd`, `1,067` in `d_icd_diagnoses`, `9,861` in `prescriptions.ndc`, `15,563` in `prescriptions.gsn`) and multi-code strings are never corrupted by floating-point casting.
- **Missingness & Nullable Linkages:** Numeric clinical measurements (`valuenum`, `ref_range_lower`, `ref_range_upper`) retain SQL `NULL` rather than zero-imputation. Outpatient and ED-adjacent records with `hadm_id IS NULL` are explicitly preserved (`labevents`: `28,420`, `emar`: `1,006`, `transfers`: `54`, `microbiologyevents`: `971`).
- **Soft Anomaly Flagging:** Chronological edge cases (e.g., `edouttime < edregtime` or `stoptime < starttime`) are flagged via explicit boolean columns (`is_edouttime_before_edregtime`, `is_stoptime_before_starttime`) rather than silently deleted.
- **Verification:** `43/43` referential integrity checks passed; `22/22` cleaned Parquet exports reside strictly in gitignored `data/processed/` and reconcile row-for-row (`1,091,288 / 1,091,288`) with PostgreSQL.

---

## 6. Technology Stack

| Layer | Technologies Used |
| :--- | :--- |
| **Frontend** | Next.js `16.4.6` (App Router, Turbopack), React `19`, TypeScript, Tailwind CSS v4, Recharts, Lucide React |
| **Backend API** | Python `3.13.2`, FastAPI `0.165.0`, Starlette, Uvicorn, Pydantic v2, Pydantic Settings |
| **Database & Migrations** | PostgreSQL `16.16` (Docker `pgvector/pgvector:pg16`), `pgvector 0.8.7`, SQLAlchemy `2.1.9`, `psycopg 3.3.9`, Alembic `1.20.1` |
| **Data Engineering** | Pandas `3.1.1`, NumPy `2.5.5`, PyArrow `26.0.1` |
| **Local AI & Embeddings** | Local Ollama (`http://127.0.0.1:11434`), `llama3.2:latest` (3B Q4_K_M, default LLM), `nomic-embed-text:latest` (768-dim embeddings) |
| **Security & Auth** | `pwdlib[argon2]` (`argon2-cffi`), `PyJWT`, `HttpOnly` cookies, double-submit CSRF, SHA-256 hash-chained audit logs, PostgreSQL rate limiting |
| **Testing & Quality** | Pytest `9.2.0` (`107` tests), Jest + React Testing Library (`33` tests), TypeScript `tsc`, ESLint |

---

## 7. System Architecture

CLARA follows a layered, local-first client-server architecture:

```text
Clinician Browser (Next.js 16 + React 19, in-memory JWT + HttpOnly refresh cookie + CSRF)
        │  HTTPS / Local HTTP (X-Request-ID, Authorization, X-CSRF-Token)
        ▼
FastAPI ASGI Stack (SecurityHeadersAndRequestIdMiddleware -> Credentialed CORS -> Exception Handlers)
        │
        ├─► Auth, RBAC & Assignment Guards (Argon2id/JWT + DB Role + doctor_patient_assignments + Rate Limiter)
        ├─► Tamper-Evident Audit Service (SHA-256 hash chain + pg_advisory_xact_lock + Sanitizer -> audit_logs)
        │
        ▼
Clinical Retrieval & Intelligence Layer
        ├─► Query Router (10 intents: sql / hybrid / none abstention guard)
        ├─► Parameterized SQL Repositories (22 MIMIC-IV tables, strict WHERE subject_id = :sid)
        ├─► Local pgvector HNSW Search (38,883 768-dim vectors, strict WHERE subject_id = :sid)
        ├─► Weighted Rank Fusion & Canonical Deduplication -> Bounded [E#] Evidence Context Builder
        └─► Local Ollama LLM (llama3.2:latest, JSON Schema) ─(on error/timeout)─► Deterministic SQL Fallback
```

All processing runs locally (`ALLOW_EXTERNAL_LLM=false`); `OllamaClient` and `OllamaEmbeddingProvider` block any non-local host URL.

---

## 8. Database Schema

Managed exclusively via six sequential Alembic migrations (`0001_initial_mimic_iv` through `0006_audit_and_rate_limits`), `clara_db` contains **`30` tables**:

- **22 MIMIC-IV Clinical & Dictionary Tables (`0001_initial_mimic_iv`, `1,091,288` rows):** `patients` (`100`), `admissions` (`275`), `d_icd_diagnoses` (`109,775`), `diagnoses_icd` (`4,506`), `drgcodes` (`454`), `d_labitems` (`1,622`), `labevents` (`107,727`), `pharmacy` (`15,306`), `prescriptions` (`18,087`), `emar` (`35,835`), `d_icd_procedures` (`85,257`), `procedures_icd` (`722`), `icustays` (`140`), `d_items` (`4,014`), `icu_chartevents` (`668,862`), `icu_inputevents` (`20,404`), `icu_outputevents` (`9,362`), `icu_procedureevents` (`1,468`), `transfers` (`1,190`), `services` (`319`), `omr` (`2,964`), `microbiologyevents` (`2,899`).
- **`clinical_embeddings` (`0001` -> `0003_enable_pgvector_768`, `38,883` rows):** Native `vector(768)` column with HNSW cosine index (`ix_clinical_embeddings_embedding_hnsw_cosine`), unique `(source_table, source_record_id, embedding_model)`, and foreign keys to `patients`, `admissions`, and `icustays`.
- **`patient_chat_sessions` & `patient_chat_messages` (`0002` -> `0005_patient_access_and_chat`):** Enforces per-clinician, per-patient ownership via `owner_user_id`, partial unique index `uq_patient_chat_sessions_owner_subject`, dual composite FKs `(session_id, subject_id)` and `(session_id, subject_id, owner_user_id)`, and explicit legacy preservation (`is_legacy=true`, `9` preserved pre-6C sessions).
- **`users` & `auth_sessions` (`0004_auth_users_and_sessions`):** Clinician accounts (`doctor`, `admin`, `auditor`), Argon2id hashes, lockout tracking, and SHA-256 hashed refresh-token families.
- **`doctor_patient_assignments` (`0005_patient_access_and_chat`):** Active assignment partial unique index (`WHERE is_active IS TRUE`) with soft-revocation history (`revoked_at`, `is_active=false`).
- **`audit_logs` & `rate_limit_buckets` (`0006_audit_and_rate_limits`):** SHA-256 hash-chained append-only audit log guarded by PostgreSQL trigger `trg_audit_logs_immutable` (blocking `UPDATE`/`DELETE`), plus shared multi-worker fixed-window rate-limit counters.

---

## 9. Authentication and Authorization

Implemented across Phases 6A, 6B, and 6D:

- **Password Security:** Minimum 12-character complexity policy hashed with Argon2id (`pwdlib[argon2]`), constant-cost dummy verification on unknown accounts, generic `401` login failure messages, and temporary lockout (`423 Locked`) after repeated failed attempts.
- **Session & Token Lifecycle:** Short-lived signed Bearer JWT access tokens (`15 min`, pinned HMAC algorithm, strict `iss`/`aud`/`exp`/`iat`/`nbf`/`sub`/`sid`/`role`/`jti`/`type` checks) validated on every request against live PostgreSQL `auth_sessions` and `users.is_active`. Opaque 384-bit refresh tokens are stored only as SHA-256 hashes, issued exclusively in `HttpOnly` `SameSite=Lax` cookies (`clara_refresh_token`, `Path=/api/v1/auth`, `Secure=true` in production), rotated on every refresh, and trigger immediate whole-family revocation on replay detection.
- **CSRF & Origin Defense:** Cookie-authenticated endpoints validate `Origin`/`Referer` against explicit `CORS_ORIGINS` (wildcards forbidden) and enforce constant-time double-submit matching between `clara_csrf_token` cookie and `X-CSRF-Token` header.
- **Authoritative Role-Based Access Control (`backend/core/rbac.py`):** Resolves `users.role` from PostgreSQL on every request so role changes take effect immediately:
  - `doctor`: Assigned clinical reads, handoff summaries, Q&A, and private patient chatbot.
  - `admin`: Full demo patient access, clinician account/assignment administration (with self-demotion/deactivation and last-active-admin safeguards), and read-only security/audit views (never inheriting other clinicians' private chat histories).
  - `auditor`: Read-only access to assigned patients and `/security/*` endpoints (`403` on AI generation, chatbot, and admin mutations).

---

## 10. Doctor-Patient Assignment Model

Implemented in Phase 6C (`doctor_patient_assignments`, `backend/core/rbac.py`, `backend/api/v1/admin.py`):

- Every patient-specific route (`22` endpoints across clinical domains, labs, retrieval, handoff, Q&A, and chat) invokes `require_patient_access`, `require_patient_generation_access`, or `require_patient_chat_access` **before** querying patient existence—returning uniform `403 Forbidden` for unassigned real and nonexistent `subject_id`s to prevent patient ID enumeration.
- `GET /api/v1/patients` joins `doctor_patient_assignments` in SQL prior to total counts, gender filters, and pagination so doctors and auditors only view assigned patients.
- Administrators manage assignments via `POST /api/v1/admin/assignments`, `DELETE /api/v1/admin/assignments/{assignment_id}` (soft-revoke preserving historical auditability), and `POST /api/v1/admin/assignments/{assignment_id}/restore`. Revocation takes effect immediately on the next request.

---

## 11. SQL Retrieval

Structured clinical retrieval (`backend/retrieval/clinical_repository.py`, `backend/retrieval/lab_repository.py`) uses parameterized SQLAlchemy 2.0 `select()` queries strictly predicated on `subject_id == :subject_id` (with optional `hadm_id` filtering):

- Covers demographics/record coverage, admissions, diagnoses (joined with `d_icd_diagnoses`), prescriptions, procedures (`procedures_icd` + `icu_procedureevents`), labs (history, recent per-test, chronological trends with unit-consistency checks), ICU stays, transfers, services, microbiology, and unified chronological timelines.
- Preserves exact numeric values, units, reference ranges, `NULL` missingness, and textual clinical codes.

---

## 12. Vector Retrieval

Implemented in Phases 4A and 4B (`backend/retrieval/clinical_text_builder.py`, `backend/retrieval/embedding_pipeline.py`, `backend/retrieval/embeddings.py`):

- Deterministic, null-preserving text builders convert structured clinical records across `10` clinical domains into concise textual representations without inventing missing fields.
- Local Ollama `nomic-embed-text:latest` generated `38,883 / 38,883` (`100.00%`) 768-dimensional embeddings across all `100` patients (`0` duplicates, `0` failures), stored in `clinical_embeddings.embedding` (`vector(768)`) with an HNSW cosine index (`vector_cosine_ops`).
- `search_patient_embeddings()` enforces `WHERE subject_id = :subject_id` in PostgreSQL before cosine similarity ranking, ensuring zero cross-patient vector leakage.

---

## 13. Hybrid Retrieval and Query Routing

Implemented in Phase 4C and refined in Phase 5B (`backend/retrieval/query_router.py`, `backend/retrieval/hybrid_retrieval.py`, `backend/retrieval/evidence_context.py`):

- **Deterministic 10-Intent Query Router:** Classifies questions into `exact_factual`, `historical_longitudinal`, `lab_trend`, `diagnosis_medication`, `timeline`, `broad_summary`, `semantic_clinical_context`, `missing_data`, `unsupported_clinical_notes`, or `out_of_scope`, selecting `sql`, `hybrid`, or `none` (abstention). Compound allergy and clinical-note queries (e.g., drug allergies, social history, discharge summaries, radiology reports) route deterministically to `unsupported_clinical_notes` without leaking into structured medication queries.
- **Weighted Rank Fusion & Deduplication:** Combines exact SQL results and `pgvector` cosine matches using canonical `(source_table, source_record_id)` deduplication (preserving exact SQL fields when both legs return the same record) and ranks via `fused_score = min(1.0, 0.65 * sql_score + 0.35 * vector_score + 0.10 * I[overlap])`.
- **Graceful Degradation:** If local embeddings or `pgvector` are unavailable, hybrid retrieval degrades cleanly to exact SQL retrieval with an explicit `vector_fallback_reason`.

---

## 14. Local LLM Integration

`backend/llm/ollama_client.py` communicates exclusively with local Ollama (`http://127.0.0.1:11434/api/chat` and `/api/embed`):

- **Default Model:** `llama3.2:latest` (`3B`, Q4_K_M, `2.0 GB` disk, fits `100%` in 6 GB GPU VRAM alongside `nomic-embed-text:latest` with `0.0%` 60-second timeouts). `llama3:latest` (8B) is supported optionally for operators with `>= 8 GB` VRAM.
- **Structured Outputs:** Requests native JSON Schema responses validated via Pydantic v2 (`StructuredClinicalSummary`, `StructuredHandoffSummary`, `StructuredClinicianAnswer`) with configurable `OLLAMA_NUM_CTX=6144` and `OLLAMA_NUM_PREDICT=1024`.
- **Deterministic Fallback:** Whenever Ollama is offline, times out, returns HTTP errors, or fails JSON/schema validation, CLARA returns a deterministic, template-structured clinical response directly from the verified PostgreSQL evidence (`generation_mode="deterministic_fallback"`).

---

## 15. Clinical Summary Generation

`ClinicalHandoffService` (`GET /api/v1/patients/{subject_id}/handoff-summary`) and `LongitudinalSummaryService` (`GET /api/v1/patients/{subject_id}/summary-preview`) synthesize structured longitudinal handoffs covering 9 clinical sections: patient overview, admission history, key diagnoses, active/historical medication disclaimer, significant lab trends (with unit-safe deltas and mixed-unit guards), procedures, ICU stays, care-unit/service transitions, and explicit missing-data / no-clinical-notes disclosures.

---

## 16. Patient-Specific Chatbot

Implemented in Phase 3D and upgraded for clinician ownership in Phase 6C (`backend/services/chat_service.py`, `backend/api/v1/chat.py`, `frontend/components/patient/PatientChatbot.tsx`):

- Embedded directly inside each patient's profile view (`/patients/[subject_id]`).
- Every clinician receives an independent persistent session per assigned patient (`(owner_user_id, subject_id)`), ensuring two doctors assigned to the same patient never see or overwrite each other's conversation history.
- Follow-up context is strictly scoped to the active patient's own session, and clearing chat history deletes only the caller's messages for that patient.

---

## 17. Evidence and Citation Mechanism

To prevent fabricated clinical claims:

1. `build_evidence_context()` verifies single-patient identity on every retrieved record, assigns deterministic short IDs (`E1..En`) mapped 1-to-1 to canonical PostgreSQL `source_reference` strings (e.g., `diagnoses_icd:<subject_id>:<hadm_id>:<seq_num>`), and renders compact evidence blocks labeling retrieval origin (`EXACT_SQL`, `HYBRID_SQL_AND_VECTOR`, `SEMANTIC_VECTOR`) plus explicit `NULL`/`MISSING` values and exact SQL domain counts.
2. Post-truncation filtering removes any facts whose references were evicted by context budgets.
3. `QA_SYSTEM_PROMPT` instructs the local LLM to cite `[E#]` inline on factual claims, distinguish historical prescriptions from verified active medications, and never invent IDs or clinical values.
4. `ClinicianQAService` expands valid `[E#]` tags to verified `source_reference` strings and strips unretrieved citations from `cited_references`, while exposing expandable database evidence cards in the frontend.

---

## 18. Audit Logging and Rate Limiting

Implemented in Phase 6E:

- **Tamper-Evident Audit Logging (`audit_logs`):** Records authentication, authorization denial, administrative, security-inspection, and metadata-only clinical access events chained via SHA-256 (`previous_hash` -> `event_hash`) from `GENESIS_HASH` (`64` zeros). Concurrency ordering uses PostgreSQL `pg_advisory_xact_lock(6142026)`; PostgreSQL trigger `trg_audit_logs_immutable` blocks `UPDATE` and `DELETE`; `sanitize_audit_details()` strips passwords, tokens, prompts, answers, and clinical text; critical security operations fail closed (`503 audit_unavailable`) on write failure.
- **Shared Multi-Worker Rate Limiting (`rate_limit_buckets`):** PostgreSQL atomic `INSERT ... ON CONFLICT DO UPDATE ... RETURNING` fixed-window counters shared across all API workers (no unconfigured external Redis daemon required). Applies identity-aware limits (login per hashed email + per-IP burst; authenticated refresh, password change, admin writes, clinical AI/chat, and retrieval per user), returning `HTTP 429` with `Retry-After`, `X-RateLimit-*`, and `request_id`, and failing closed (`503`) on store outage by default.
- **Defensive Headers & Correlation:** ASGI middleware attaches `X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, strict `Content-Security-Policy`, `Cache-Control: no-store` on sensitive endpoints, and production-only HTTPS `Strict-Transport-Security`.

---

## 19. Frontend Modules

The Next.js 16 + React 19 frontend (`frontend/`) provides `11` App Router routes with role-aware navigation (`AppShell`), `AuthProvider` (in-memory Bearer JWT + `HttpOnly` refresh cookie), and `ProtectedRoute`:

1. **Clinician Login (`/login`):** Generic error feedback, lockout messaging, safe post-login redirect (`sanitizeRedirectPath`).
2. **Dashboard (`/dashboard`):** System health cards (backend, PostgreSQL + `pgvector`, local Ollama, embedding coverage) and clinical governance notices.
3. **Patient Directory (`/patients`):** Assignment-scoped paginated patient search and gender filter.
4. **Patient Profile & Embedded Chatbot (`/patients/[subject_id]`):** Demographics, domain counts, missing-data disclosures, admissions/diagnoses/medications/procedures tabs, and the persistent patient-specific chatbot.
5. **Longitudinal Timeline (`/patients/[subject_id]/timeline`):** Chronological encounter and transfer view filterable by `hadm_id`.
6. **Laboratory History & Trends (`/patients/[subject_id]/labs`):** Recent labs, filterable history, and Recharts trend charts with explicit mixed-unit and missing-numeric safeguards.
7. **Clinical Handoff Summary (`/patients/[subject_id]/handoff`):** 9-section longitudinal handoff viewer with deterministic/local-LLM mode indicator and expandable evidence citations.
8. **Clinician Q&A Assistant (`/patients/[subject_id]/assistant`):** Patient-scoped grounded Q&A workspace displaying direct DB facts, derived observations, missing info, and evidence provenance.
9. **Admin Console (`/admin`):** Admin-only clinician account lifecycle management and patient assignment grant/revoke/restore console.
10. **Security Overview & Audit Log Viewer (`/security`):** Read-only aggregate account posture, filtered security audit trail table, and one-click **Verify Hash Chain** integrity checker (`admin` and `auditor`).

*(Note: Visual browser screenshots were not captured because headless browser screenshot automation is not configured in this repository; UI rendering and interactions are verified via 33 Jest/RTL tests and Next.js production builds.)*

---

## 20. API Documentation

CLARA exposes **`50` REST endpoints** documented in `docs/api-documentation.md` (and interactive OpenAPI at `/docs` in local development):
- **Health (`4`):** `GET /health`, `/api/v1/health/database`, `/api/v1/health/llm`, `/api/v1/health/embeddings`.
- **Authentication (`6`):** `POST /api/v1/auth/login`, `/refresh`, `/logout`, `/logout-all`, `/change-password`, `GET /api/v1/auth/me`.
- **Admin & Assignments (`13`):** `/api/v1/admin/users*` (create, list, get, patch, activate, deactivate, revoke-sessions, user assignments), `/api/v1/admin/overview`, `/api/v1/admin/assignments*` (create, list, delete/revoke, restore).
- **Security & Audit (`3`):** `GET /api/v1/security/overview`, `/api/v1/security/audit-logs`, `/api/v1/security/audit-logs/verify`.
- **Clinical Data, Intelligence, Retrieval & Chat (`24`):** `/api/v1/patients` directory, profile, admissions, diagnoses, labs (`labs`, `labs/history`, `labs/recent`, `labs/trends`, `labs/trends/{itemid}`), medications, procedures, ICU stays, transfers, services, microbiology, timeline, `summary-preview`, `handoff-summary`, `POST /ask`, `POST /retrieve`, and `chat/history`, `chat/sessions/{session_id}`, `POST /chat`, `DELETE /chat/history`.

---

## 21. Evaluation Methodology

Phases 5A and 5B implemented a reproducible, offline, **deterministic** engineering evaluation framework (`scripts/evaluation/`):

- **Ground Truth:** Derived directly from exact PostgreSQL SQL queries over MIMIC-IV Demo 2.2 (stored locally in gitignored `data/evaluation/`). Binary record-level relevance (`rel ∈ {0, 1}`) matches retrieved `(source_table, source_record_id)` tuples against SQL ground truth.
- **Answerable vs. Unanswerable Separation:** Ranking metrics (`Precision@5`, `Recall@5`, `MRR`, `nDCG@5`, `Evidence Coverage`) are computed strictly on answerable cases; unsupported clinical-note cases are scored separately via `Abstention Accuracy`.
- **Deterministic 6-Check Answer Evaluator:** Evaluates patient isolation, historical-vs-current medication distinction, missing-data handling, citation allowlist correctness, unsupported-claim absence, and factual token anchoring without relying on an LLM-as-sole-judge.
- **Dual Scoring (Phase 5B):** Separates **Pure LLM Performance** (counting every fallback/timeout/invalid JSON as a Pure LLM failure) from **Fallback-Assisted System Performance**, evaluated across both the original Phase 5A set, a 33-case development set, and a patient-disjoint 11-case unseen holdout (`5` unseen patients).

---

## 22. Phase 5A and 5B Evaluation Results

### Phase 5A Retrieval Benchmark (33 Cases × 4 Strategies, 11 Clinical Categories)

| Metric | `sql_only` | `vector_only` | `hybrid` | `auto_routed` (Default) |
| :--- | ---: | ---: | ---: | ---: |
| Precision@5 (30 answerable) | `0.7933` | `0.2867` | `0.7467` | **`0.8533`** |
| Recall@5 (30 answerable) | `0.4006` | `0.1732` | **`0.4325`** | **`0.4325`** |
| MRR (30 answerable) | `0.8315` | `0.3931` | **`0.9370`** | **`0.9370`** |
| nDCG@5 (30 answerable) | `0.7990` | `0.3185` | **`0.8878`** | **`0.8878`** |
| Evidence Coverage | `0.9167` | `0.6056` | **`0.9500`** | **`0.9500`** |
| Duplicate Rate / Patient Isolation Violations | `0.00 / 0` | `0.00 / 0` | `0.00 / 0` | **`0.00 / 0`** |
| Unanswerable Abstention (3 note cases) | `0/3`* | `0/3`* | `0/3`* | **`3/3 (100%)`** |

*\*Forced modes intentionally override the router's `none` guard.* On semantic organ-system queries without SQL table keywords, `vector_only` achieved `P@5 = 0.73` (`MRR = 0.78`) where `sql_only` scored `0.00`.

### Phase 5B Answer Quality (`llama3.2:latest`, `OLLAMA_NUM_CTX=6144`)

| Evaluation Split | Mode | Overall Pass | Factual Consistency | Citation Correctness | Unsupported Claims | False Abstention | Correct Abstention |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Phase 5A 11-Case Baseline (`42c11ce`) | Pure LLM | `54.5%` | `0.4773` | `90.9%` | `9.1%` | `30.0%` | `100.0%` |
| Phase 5A 11-Case Improved (V2) | **Pure LLM** | **`72.7%`** | **`0.6705`** | `90.9%` | **`0.0%`** | **`10.0%`** | **`100.0%`** |
| Phase 5A 11-Case Improved (V2) | Fallback-Assisted | **`81.8%`** | **`0.7614`** | **`100.0%`** | **`0.0%`** | `10.0%` | **`100.0%`** |
| Phase 5A 11-Case Improved (V2) | Deterministic Fallback | **`100.0%`** | **`1.0000`** | **`100.0%`** | **`0.0%`** | **`0.0%`** | **`100.0%`** |
| Fresh Unseen Holdout (`11` cases, `5` patients) | **Pure LLM** | `63.6%` (`7/11`) | `0.6364` | `81.8%` | **`0.0%`** | **`0.0%`** | **`100.0%`** |
| Fresh Unseen Holdout (`11` cases, `5` patients) | Fallback-Assisted | **`81.8%`** (`9/11`) | **`0.8182`** | **`100.0%`** | **`0.0%`** | **`0.0%`** | **`100.0%`** |
| Fresh Unseen Holdout (`11` cases, `5` patients) | Deterministic Fallback | **`100.0%`** (`11/11`) | **`1.0000`** | **`100.0%`** | **`0.0%`** | **`0.0%`** | **`100.0%`** |

---

## 23. Final System Test Results

Executed in Phase 6F against the finalized repository:

- **Backend Pytest (`.venv\Scripts\python.exe -m pytest tests/ -v`):** **`107 passed, 0 failed, 0 skipped`** (`34.45s`) across `15` test modules spanning data cleaning, PostgreSQL schema/constraints, API/LLM grounding, clinical intelligence, patient chatbot isolation, `pgvector`, clinical embeddings, hybrid retrieval, Phase 5A/5B evaluation & grounding, authentication, RBAC, patient assignment authorization, cookies/CSRF, tamper-evident audit logging, rate limiting, and security headers.
- **Frontend Jest (`npm --prefix frontend run test:ci`):** **`10 suites, 33 passed, 0 failed, 0 skipped`** (`25.74s`).
- **Static & Build Checks:** `tsc --noEmit` (exit `0`), `eslint .` (exit `0`), `next build` (exit `0`, `8/8` static pages + dynamic patient routes), `python -m compileall` (exit `0`), `pip check` (exit `0`), `npm audit` (`0` vulnerabilities across `781` packages), Alembic `current == heads == 0006_audit_and_rate_limits`, and Git secret/clinical-data scan (`203` tracked files, `0` violations).

---

## 24. Performance Results

Measured locally on Windows 11 (16 CPUs, NVIDIA RTX 3050 6 GB Laptop GPU, Docker PostgreSQL `16.16` + `pgvector 0.8.7`, local Ollama `llama3.2:latest` + `nomic-embed-text:latest`):

- **Patient Directory (`limit=20`):** median `27.61 ms` (`16.06–124.46 ms`).
- **Patient Profile:** median `70.50 ms` (`48.45–87.13 ms`).
- **SQL-Only Retrieval:** median `96.12 ms` (SQL stage `24.23 ms`).
- **Vector-Only Retrieval:** median `488.05 ms` (local Ollama embedding `392.54 ms`, `pgvector` HNSW search `8.20 ms` across `38,883` vectors).
- **Hybrid SQL + Vector Fusion:** median `576.41 ms` (SQL `68.93 ms`, embedding `350.75 ms`, HNSW `16.92 ms`, fusion `0.39 ms`).
- **Deterministic Handoff Summary:** median `240.93 ms`.
- **Live Local Ollama Q&A (`llama3.2:latest`):** median `11,587.30 ms` (`7.74–15.44 s`, `ollama_local`, `supported`, `4` verified citations).
- **Unsupported Note Abstention Guard:** `48.08 ms` (`insufficient_evidence_guard`).
- **Live Local Ollama Patient Chat (isolated synthetic DB):** median `2,458.51 ms`.
- **Reliability:** `8/8` concurrent profile reads succeeded in `207.94 ms` total wall time; offline Ollama degraded cleanly to `deterministic_fallback` (`HTTP 200`, `267.46 ms`); unreachable PostgreSQL returned safe `HTTP 503` with zero leaked credentials or stack traces.

---

## 25. Limitations

1. **No Clinical Validation or Medical Certification:** CLARA has not been evaluated by licensed clinicians in real clinical workflows and must not be used for diagnosis, triage, or treatment decisions.
2. **MIMIC-IV Demo 2.2 Scope:** Limited to `100` de-identified patients and structured tables only; **no `note/` module** (no discharge summaries, progress notes, radiology reports, allergy tables, or outpatient continuity notes).
3. **Small Local LLM Output Constraints:** On 6 GB laptop VRAM, `llama3.2:latest` (3B) exhibits `10%–30%` JSON length truncation on dense 20–24 item contexts at `num_predict=1024` (safely rescued by deterministic fallback) and occasionally omits granular IDs on complex multi-table records.
4. **Security Certification & Audit Threat Model:** No independent penetration test or HIPAA/SOC 2 audit has been performed; database-local SHA-256 hash chaining cannot prevent a privileged database superuser from rewriting the entire `audit_logs` table without external WORM log shipping or off-host hash anchoring.
5. **Automated Browser E2E & Python CVE Tooling:** Live Playwright/Cypress browser automation and `pip-audit` CVE scanning are not currently installed in this local environment.

---

## 26. Privacy and Ethical Considerations

- **MIMIC Data-Use Agreement Compliance:** Raw MIMIC-IV CSV files, cleaned Parquet outputs (`data/processed/`), local audit/evaluation datasets (`data/audit/`, `data/evaluation/`), database dumps, and `.env` secrets remain strictly local and Git-ignored (`0` clinical files or secrets tracked in Git).
- **Local-Only AI Guarantee:** `ALLOW_EXTERNAL_LLM=false` prevents clinical records from leaving the local workstation for external LLM or embedding APIs.
- **Zero Clinical Data in Logs & Audit Metadata:** Application logs (`SensitiveDataRedactingFilter`), exception handlers, and `audit_logs.details` (`sanitize_audit_details()`) prohibit logging patient clinical values, prompts, answers, passwords, JWTs, or refresh tokens.
- **Transparency & Clinical Humility:** Every UI view and API response explicitly discloses dataset limitations (absent `note/` module, historical prescription ambiguity, missing values) and preserves traceable database provenance so clinicians can verify every underlying record directly.

---

## 27. Future Scope

1. **Authorized Clinical-Note RAG:** Integrate PhysioNet-credentialed MIMIC-IV-Note (`discharge` and `radiology` tables) once formally authorized under the PhysioNet DUA, preserving the same patient-scoped hybrid citation architecture.
2. **Higher-Capacity Local Models & Output Budgeting:** Evaluate 7B–8B quantized medical/general models on `>= 8–16 GB` GPU servers with tighter per-section token budgets to eliminate `num_predict` JSON truncation.
3. **External WORM Audit Anchoring & Production Hardening:** Add off-host append-only audit shipping, TLS reverse-proxy deployment templates, Redis-backed rate limiting option for multi-node scale, automated `rate_limit_buckets` pruning, Playwright E2E browser CI, and `pip-audit` CI checks.
4. **Human-in-the-Loop Clinical Usability Study:** Conduct IRB-reviewed clinician usability and handoff-comprehension evaluations before considering any translational pilot.

---

## 28. Conclusion

CLARA demonstrates that a privacy-preserving, local-first clinical longitudinal analysis and retrieval assistant can be engineered end-to-end with strong data fidelity, patient-scoped hybrid SQL + `pgvector` retrieval, verifiable evidence citations, deterministic fallback reliability, and defense-in-depth application security. Across Phases 0 through 6F, all `30` database tables (`1,091,288` clinical rows, `38,883` embeddings), `50` backend API routes, `11` Next.js frontend pages, `107` backend Pytest tests, and `33` frontend Jest tests were verified cleanly with zero clinical data or secret exposure. While CLARA remains an academic research prototype requiring clinical validation, authorized free-text note integration, and independent security certification before any real-world deployment, it provides a solid, transparent, and reproducible foundation for trustworthy clinical informatics research.
