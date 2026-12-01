# CLARA — Clinical Longitudinal Analysis and Retrieval Assistant

**CLARA** (Clinical Longitudinal Analysis and Retrieval Assistant) is a local-first clinical review and physician handoff web application designed to help doctors understand longitudinal patient histories and retrieve verifiable, evidence-grounded clinical information during transitions of care.

**Repository:** [https://github.com/vennela-velagapudi/CLARA](https://github.com/vennela-velagapudi/CLARA)

> **Important Notice:** CLARA is an academic and research prototype built for local longitudinal clinical review and retrieval evaluation. It is **not** clinically validated, certified, or approved for real patient care or medical decision-making.

---

## Table of Contents

1. [Project Overview](#1-project-overview)
2. [What CLARA Does](#2-what-clara-does)
3. [Problem Statement](#3-problem-statement)
4. [Project Objectives](#4-project-objectives)
5. [Key Features](#5-key-features)
6. [User Roles and Access Permissions](#6-user-roles-and-access-permissions)
7. [Complete Application Workflow](#7-complete-application-workflow)
8. [System Architecture](#8-system-architecture)
9. [Technical Architecture and Components](#9-technical-architecture-and-components)
10. [Technology Stack](#10-technology-stack)
11. [Frontend Structure](#11-frontend-structure)
12. [Backend Structure](#12-backend-structure)
13. [Database Design and Major Entities](#13-database-design-and-major-entities)
14. [Authentication and Security](#14-authentication-and-security)
15. [Hybrid Retrieval Mechanism](#15-hybrid-retrieval-mechanism)
16. [SQL-Based Clinical Data Retrieval](#16-sql-based-clinical-data-retrieval)
17. [Vector Search and Semantic Retrieval](#17-vector-search-and-semantic-retrieval)
18. [Evidence Fusion and Context Building](#18-evidence-fusion-and-context-building)
19. [Local LLM Integration and Fallback Mechanism](#19-local-llm-integration-and-fallback-mechanism)
20. [Patient Profile and Longitudinal Timeline](#20-patient-profile-and-longitudinal-timeline)
21. [Lab Trends and Visualization](#21-lab-trends-and-visualization)
22. [Clinical Handoff Summaries](#22-clinical-handoff-summaries)
23. [Clinical Assistant](#23-clinical-assistant)
24. [Persistent Patient Chatbot](#24-persistent-patient-chatbot)
25. [Dashboard and Patient Management](#25-dashboard-and-patient-management)
26. [API Overview](#26-api-overview)
27. [Project Folder Structure](#27-project-folder-structure)
28. [Installation Prerequisites](#28-installation-prerequisites)
29. [Environment Configuration](#29-environment-configuration)
30. [Step-by-Step Local Setup](#30-step-by-step-local-setup)
31. [Database Startup Instructions](#31-database-startup-instructions)
32. [Backend Startup Instructions](#32-backend-startup-instructions)
33. [Frontend Startup Instructions](#33-frontend-startup-instructions)
34. [Testing and Verification](#34-testing-and-verification)
35. [Security and Privacy Considerations](#35-security-and-privacy-considerations)
36. [Current Limitations and Future Improvements](#36-current-limitations-and-future-improvements)
37. [Academic and Research Disclaimer](#37-academic-and-research-disclaimer)
38. [Contributors and Acknowledgements](#38-contributors-and-acknowledgements)

---

## 1. Project Overview

CLARA is a full-stack, privacy-first clinical informatics platform built with **Next.js 16**, **FastAPI**, **PostgreSQL 16 + `pgvector`**, and **local Ollama inference**. Rather than sending sensitive clinical information to third-party cloud APIs or letting a language model query a database directly, CLARA enforces strict single-patient retrieval boundaries, combines exact SQL queries with `pgvector` semantic similarity search, synthesizes plain-English summaries locally, verifies every citation against retrieved records, and automatically falls back to deterministic evidence-backed summaries whenever the local model is unavailable.

---

## 2. What CLARA Does

When a physician assumes responsibility for a patient—across shift handoffs, ward transfers, or follow-up visits—CLARA enables the clinician to:

- Open an assigned patient from a unified **Doctor Dashboard** with search, filters, pagination, quick ID lookup, and personalized **Recently Opened Patients**.
- Inspect a clean **Patient Profile** summarizing demographics, recorded clinical categories, recent hospital stays, and a dedicated **Patient Chatbot**.
- Review a unified chronological **Clinical Timeline** spanning hospital admissions, ICU stays, care-unit transfers, care team handoffs, procedures, and microbiology results.
- Analyze **Laboratory Trends** using interactive time-series charts, source abnormal flags, reference-range comparisons, recent results, and full lab history.
- Generate an evidence-grounded **Clinical Handoff Summary** written in simple, clinician-readable English with collapsible **Supporting Evidence & Source Records**.
- Ask targeted questions through the **Clinical Assistant** or multi-turn **Patient Chatbot** with strict single-patient isolation and explicit refusal when requested information is not in the patient's chart.
- Manage clinician accounts, patient assignments, system health, embedding coverage, and tamper-evident audit logs through a dedicated **Admin Console**.

---

## 3. Problem Statement

Transitions of care are among the highest-risk moments in clinical workflows. Patient histories are often fragmented across multiple admissions, laboratory panels, medication orders, ICU stays, procedures, and service transfers. Reviewing raw records manually under time pressure increases cognitive load and the risk of overlooking abnormal trends or prior diagnoses.

At the same time, naive AI tools introduce serious clinical and privacy hazards:
- Sending clinical records to external third-party AI APIs creates unacceptable privacy exposure.
- Allowing LLMs to write arbitrary SQL or answer without grounding causes hallucinated values, cross-patient leakage, or silent conversion of missing values to normal/zero.
- Failing completely when a local LLM is slow or unreachable interrupts clinician review.

---

## 4. Project Objectives

1. **Strict Patient Isolation:** Scope every clinical query, vector search, summary, and chat conversation to a single authorized `subject_id` (and optional `hadm_id`).
2. **Evidence-Grounded Synthesis:** Ground every generated clinical claim in retrieved PostgreSQL records and validate all returned citations against the retrieved evidence set.
3. **Local-First Privacy:** Execute all LLM synthesis (`llama3.2:latest`) and vector embeddings (`nomic-embed-text:latest`) locally via Ollama with external AI APIs disabled by default.
4. **Honest Missingness & Clinical Safety:** Preserve missing values without zero-imputation, distinguish past hospital medication orders from active home medications, preserve timestamp anomalies, and avoid speculating when information is absent.
5. **High-Reliability Deterministic Fallback:** Guarantee that clinicians still receive structured, plain-English, evidence-backed summaries and answers if local Ollama is offline, times out, or returns malformed JSON.
6. **Role-Based Security & Accountability:** Protect all clinical and administrative APIs with Argon2id password hashing, JWT + `HttpOnly` refresh cookies, CSRF enforcement, RBAC, patient assignment ownership, shared rate limiting, and SHA-256 hash-chained audit logs.

---

## 5. Key Features

- **Unified Doctor Dashboard:** Welcome banner, assigned patient total, Quick Patient Lookup, PostgreSQL-backed Recently Opened Patients, and searchable/filterable paginated Patient Directory on one continuous page.
- **Role-Separated Workspaces:** Dedicated clinical workspace for Doctors, read-only compliance & patient review access for Auditors, and an 8-section System Administration Console for Admins.
- **Public Doctor Self-Registration:** Allows doctors to create active accounts with strong-password validation and automatic demo-cohort assignment while strictly forbidding public admin or auditor creation.
- **Patient Profile & Chronological Timeline:** Plain-English clinical overview, populated record counts, recent stays, and filterable multi-domain longitudinal timeline.
- **Interactive Laboratory Trend Analysis:** Recharts time-series visualization with consistent reference-range bands, mixed-unit plot suppression, missing-value preservation, abnormal-only filtering, and duplicate-timestamp indicators.
- **Evidence-Grounded Handoff Summaries:** Plain-English transition-of-care briefings with past-medication disclaimers, calculated lab trends, omitted empty sections, session memory caching, and expandable source evidence.
- **Hybrid SQL + `pgvector` Clinical Assistant:** Deterministic intent routing, exact SQL retrieval fused with 768-dimension HNSW cosine vector search, structured response cards, and concise natural responses when chart records do not contain requested details.
- **Persistent Multi-Turn Patient Chatbot:** Clinician-owned, patient-scoped chat threads persisted in PostgreSQL (`patient_chat_sessions` and `patient_chat_messages`) with follow-up context, reload persistence, and one-click history clearing.
- **Enterprise-Grade Local Security:** Argon2id hashing, short-lived JWT access tokens, rotating `HttpOnly` refresh cookies with reuse detection, double-submit CSRF tokens, PostgreSQL-backed sliding rate limits, and tamper-evident SHA-256 audit log verification.

---

## 6. User Roles and Access Permissions

CLARA enforces Role-Based Access Control (RBAC) across both backend dependencies (`backend/core/rbac.py`) and frontend route guards (`ProtectedRoute`, `AppShell`):

| Capability | Doctor | Auditor | Admin |
| :--- | :---: | :---: | :---: |
| Unified Clinical Dashboard & Patient Directory | Assigned patients | Assigned patients | All patients |
| Patient Profile, Timeline & Lab Trends | Assigned patients | Assigned patients (read-only) | All patients |
| Handoff Summary, Clinical Assistant & Patient Chatbot | Assigned patients | Blocked | All patients |
| Own Chat History & Recently Opened Patients | Full access (owner-isolated) | Blocked | Full access |
| Security Overview & Audit Log Inspection | Blocked (`403`) | Read-only access | Full access |
| User Provisioning, Activation & Session Revocation | Blocked (`403`) | Blocked (`403`) | Full access |
| Doctor-to-Patient Assignment Management | Blocked (`403`) | Blocked (`403`) | Full access |
| System Health, Database & Embedding Coverage Panels | Blocked (`403`) | Blocked (`403`) | Full access |
| Public Self-Registration (`/signup`) | Supported (`doctor` role only) | Admin-provisioned only | Admin-provisioned only |

---

## 7. Complete Application Workflow

```mermaid
flowchart LR
    U["Clinician Browser"] --> AUTH["Login or Doctor Signup"]
    AUTH --> DASH["Unified Doctor Dashboard"]
    DASH --> LOOKUP["Search / Filter / Quick Lookup / Recent Patients"]
    LOOKUP --> PROF["Patient Profile & Persistent Chatbot"]
    PROF --> TL["Clinical Timeline"]
    PROF --> LABS["Lab Trends & Charts"]
    PROF --> HANDOFF["Handoff Summary"]
    PROF --> QA["Clinical Assistant"]
    HANDOFF --> EV["Expandable Supporting Evidence"]
    QA --> EV
    PROF --> EV
```

1. **Authenticate:** Users sign in at `/login` or register a Doctor account at `/signup`. Unauthenticated access to protected routes redirects to `/login?next=<target>`.
2. **Select a Patient:** Doctors land on `/dashboard`, where they can resume from **Recently Opened Patients**, search or filter the **Patient Directory**, or jump directly via **Quick Patient Lookup**.
3. **Review Longitudinal History:** Opening a patient records recent activity in PostgreSQL (`POST /api/v1/patients/{subject_id}/open`) and unlocks sidebar links for **Patient Profile**, **Clinical Timeline**, **Lab Trends**, **Handoff Summary**, and **Clinical Assistant**.
4. **Synthesize & Ask Questions:** Handoff summaries, Q&A queries, and chatbot turns retrieve verified patient-scoped records from PostgreSQL + `pgvector`, synthesize concise plain-English answers via local Ollama (or deterministic fallback), and present expandable **Supporting Evidence & Source Records**.
5. **Sign Out Safely:** Clinicians can end the current browser session (**Sign Out**) or revoke every active session across devices (**Sign out all devices**).

---

## 8. System Architecture

```mermaid
flowchart TB
    subgraph Client["Frontend — Next.js 16 + React 19 (Port 3000)"]
        UI["Clinical Workspace & Admin Console"]
        AuthCtx["AuthProvider (In-Memory JWT + CSRF)"]
        ApiClient["Typed API Client (credentials: include)"]
        UI --> AuthCtx --> ApiClient
    end

    subgraph API["Backend — FastAPI + SQLAlchemy (Port 8000)"]
        MW["Security Headers, Request ID & Rate Limiter"]
        RBAC["JWT Auth, RBAC & Patient Assignment Guard"]
        Services["Clinical, Lab, Handoff, Q&A, Chat & Admin Services"]
        Router["Deterministic Query Router"]
        Hybrid["Hybrid Retrieval + Rank Fusion + Context Builder"]
        Fallback["Plain-English Deterministic Fallback Engine"]
        MW --> RBAC --> Services
        Services --> Router --> Hybrid
        Services --> Fallback
    end

    subgraph Data["Local Data & AI Runtime"]
        PG[("PostgreSQL 16 + pgvector 0.8.7\n(Port 5433)")]
        Ollama["Local Ollama Runtime (Port 11434)\nllama3.2:latest & nomic-embed-text:latest"]
    end

    ApiClient -- "HTTPS/HTTP + HttpOnly Cookie + Bearer JWT + X-CSRF-Token" --> MW
    Hybrid -- "Parameterized SQLAlchemy Queries" --> PG
    Hybrid -- "768-dim HNSW Cosine Vector Search" --> PG
    Hybrid -- "Local Query Embeddings" --> Ollama
    Services -- "Bounded Evidence Prompt (JSON Schema)" --> Ollama
    Services -- "Hash-Chained Audit & Sessions" --> PG
```

---

## 9. Technical Architecture and Components

- **Presentation Layer (`frontend/`):** Next.js App Router with React 19, Tailwind CSS v4, Recharts for clinical trend visualization, and Lucide icons. Access tokens stay in memory (never `localStorage`), paired with `HttpOnly` refresh cookies and automatic silent refresh.
- **API & Security Middleware Layer (`backend/main.py`, `backend/core/`):** Attaches security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `CSP`, `HSTS`), correlation `X-Request-ID`, PostgreSQL-backed sliding rate limiting, RBAC dependencies, and patient-assignment ownership enforcement.
- **Retrieval & Formatting Layer (`backend/retrieval/`):** Parameterized SQLAlchemy repositories (`ClinicalRepository`, `LabTrendRepository`, `ChatRepository`, `AuditRepository`), deterministic query routing (`query_router.py`), hybrid SQL + `pgvector` rank fusion (`hybrid_retrieval.py`), bounded context assembly (`evidence_context.py`), and shared plain-English clinical formatters (`clinical_formatters.py`).
- **Local AI & Fallback Layer (`backend/llm/`, `backend/services/`):** Token-efficient structured JSON prompting via `OllamaClient` (`keep_alive`, per-operation concurrency lock, configurable connect/read timeouts, task-specific `num_predict`), strict Pydantic response validation, citation verification against retrieved DB records, and automatic deterministic fallback.
- **Persistence Layer (`backend/db/`, `alembic/`):** PostgreSQL 16 with `pgvector` HNSW cosine index managed through 7 Alembic migrations.

---

## 10. Technology Stack

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | Next.js 16, React 19, TypeScript 5.8, Tailwind CSS v4, Recharts, Lucide React |
| **Backend & API** | Python 3.13+, FastAPI, Uvicorn, SQLAlchemy 2.0, Pydantic v2, Pydantic Settings, HTTPX |
| **Database & Vector Search** | PostgreSQL 16 (Docker `pgvector/pgvector:pg16`), `pgvector` (`vector(768)` + HNSW cosine index), Alembic, `psycopg` v3 |
| **Local AI & Embeddings** | Ollama (`llama3.2:latest` for clinical synthesis, `nomic-embed-text:latest` for 768-dim embeddings) |
| **Authentication & Security** | `pwdlib[argon2]` (Argon2id), `PyJWT` (HS256), `email-validator`, `HttpOnly` refresh cookies, double-submit CSRF, SHA-256 hash-chained audit logs |
| **Data Processing** | Pandas, NumPy, PyArrow |
| **Testing & Quality** | Pytest (121 backend tests), Jest + React Testing Library (41 frontend tests), TypeScript (`tsc --noEmit`), ESLint 9 |

---

## 11. Frontend Structure

- **App Router Pages (`frontend/app/`):**
  - `/login` — Clinician sign-in with remembered-email convenience, password visibility toggle, validation, and account help panels.
  - `/signup` — Public Doctor registration (strictly `doctor` role, password-strength & match checks).
  - `/dashboard` — Unified 6-section Doctor Dashboard (Welcome, Patient Overview, Quick Patient Lookup, Recently Opened Patients, Patient Directory, Footer).
  - `/patients` — Standalone Patient Directory view.
  - `/patients/[subject_id]` — Patient Profile + embedded Persistent Patient Chatbot.
  - `/patients/[subject_id]/timeline` — Filterable chronological Clinical Timeline.
  - `/patients/[subject_id]/labs` — Laboratory Trends (Trend Analysis chart, Recent Results, Full Lab History).
  - `/patients/[subject_id]/handoff` — Evidence-grounded Clinical Handoff Summary with memory cache.
  - `/patients/[subject_id]/assistant` — Single-patient Clinical Assistant (Q&A).
  - `/admin` — Role-gated 8-section Admin Console (`overview`, `users`, `patients`, `assignments`, `health`, `ai-retrieval`, `security`, `research`).
  - `/security` — Read-only Security & Audit Overview for Auditors and Admins.
- **Core Component Modules (`frontend/components/`):**
  - `layout/AppShell.tsx` — Role-aware sidebar, breadcrumbs, mobile drawer, user identity card, and separated `Sign Out` / `Sign out all devices` controls.
  - `auth/ProtectedRoute.tsx` — Role and session route guard.
  - `clinical/` — `HandoffSummaryView`, `LabTrendsView`, `TimelineView`, `PatientChatbotSection`, `EvidenceList`, and `assistant-format.ts`.
  - `charts/LabTrendChart.tsx` — Recharts trend chart with reference bounds and unit-safety checks.
  - `admin/` — `AdminConsoleView`, `AdminOperationsPanels`, `SecurityOverviewView`.
- **Client State & API (`frontend/lib/`):** `api/client.ts` (centralized fetch client with Bearer JWT, CSRF header injection, and single-flight refresh), `auth/AuthProvider.tsx`, `types/api.ts`, `utils/format.ts`.

---

## 12. Backend Structure

- **`backend/main.py`:** Application factory (`create_app`), lifespan DB engine management, CORS, security middleware, exception handlers, and root `/health`.
- **`backend/api/v1/`:** Modular versioned routers for `auth`, `patients`, `intelligence`, `retrieval`, `chat`, `admin`, `security_audit`, and `health`.
- **`backend/core/`:** `config.py` (Pydantic Settings + production fail-closed posture check), `auth_crypto.py` (Argon2id + JWT + token hashing), `rbac.py` (role & patient assignment guards), `rate_limit.py` (PostgreSQL-backed rate limiting), `middleware.py` (security headers + request IDs), `exceptions.py`, and `logging.py`.
- **`backend/services/`:**
  - `auth_service.py` — Login, signup, refresh rotation with reuse detection, logout, logout-all, password change.
  - `handoff_service.py` — Multi-domain clinical handoff summary synthesis + deterministic fallback.
  - `qa_service.py` — Hybrid retrieval Q&A, citation expansion/verification, insufficient-evidence guards, and deterministic fallback.
  - `chat_service.py` — Persistent clinician-owned, patient-scoped multi-turn chat.
  - `lab_trends_service.py` — Lab catalog, chronological trend deltas, and range classification.
  - `recent_patient_service.py` — Per-doctor recently opened patient tracking.
  - `admin_service.py` & `assignment_provisioning.py` — User management, session revocation, and doctor-patient assignment provisioning.
  - `audit_service.py` — Tamper-evident SHA-256 hash-chained security audit logging and chain verification.
- **`backend/retrieval/`:** Repositories, deterministic query router, embedding generator, hybrid retrieval & fusion, evidence context builder, and plain-English clinical formatters.
- **`backend/llm/`:** Local `OllamaClient` and grounded prompt templates (`intelligence_prompts.py`, `summary_prompt.py`).

---

## 13. Database Design and Major Entities

PostgreSQL 16 (`clara_db`) stores **31 tables** managed by SQLAlchemy 2.0 (`backend/db/models.py`) and 7 Alembic migrations (`alembic/versions/`):

| Domain | Major Tables | Purpose |
| :--- | :--- | :--- |
| **Core Patient & Encounter Records** | `patients`, `admissions`, `icustays`, `transfers`, `services` | Longitudinal patient identity (`subject_id`), hospital stays (`hadm_id`), ICU stays (`stay_id`), care-unit movements, and care team handoffs. |
| **Diagnoses, Procedures & Microbiology** | `diagnoses_icd`, `d_icd_diagnoses`, `drgcodes`, `procedures_icd`, `d_icd_procedures`, `icu_procedureevents`, `microbiologyevents` | Coded diagnoses, DRG classifications, hospital/ICU procedures, and culture/susceptibility records. |
| **Medications** | `prescriptions`, `emar`, `pharmacy` | Historical inpatient medication orders, administrations, and pharmacy records (preserving stop-before-start timing flags). |
| **Laboratory & Measurements** | `labevents`, `d_labitems`, `omr`, `icu_chartevents`, `icu_inputevents`, `icu_outputevents`, `d_items` | Numeric/qualitative labs, reference ranges, abnormal flags, outpatient measurements, and ICU charted observations. |
| **Semantic Vector Search** | `clinical_embeddings` | Patient-scoped `vector(768)` embeddings with HNSW cosine index (`ix_clinical_embeddings_embedding_hnsw_cosine`) and canonical `content_reference` links. |
| **Persistent Patient Chat** | `patient_chat_sessions`, `patient_chat_messages` | Clinician-owned (`owner_user_id`), patient-scoped (`subject_id`) conversation threads with stored evidence, citations, and generation metadata. |
| **Doctor Workspace State** | `doctor_recent_patients` | Server-side per-doctor recently opened patient history (`user_id`, `subject_id`, `last_opened_at`). |
| **Auth, RBAC & Security** | `users`, `auth_sessions`, `doctor_patient_assignments`, `audit_logs`, `rate_limit_buckets` | Argon2id credentials, rotating refresh sessions, active/revoked patient assignments, SHA-256 hash-chained audit trail, and shared rate-limit counters. |

---

## 14. Authentication and Security

- **Password Storage:** Passwords are hashed with **Argon2id** (`pwdlib[argon2]`) and never stored or logged in plaintext. Minimum strength rules require 12+ characters with mixed character classes.
- **Session Architecture:**
  - Short-lived **JWT access tokens** (`HS256`, 15-minute expiry, kept in React memory only).
  - Long-lived **rotating refresh tokens** stored as SHA-256 hashes in `auth_sessions` and delivered via `HttpOnly`, `SameSite=Lax` cookies scoped to `/api/v1/auth`.
  - **Refresh-token reuse detection** automatically revokes an entire session family if a rotated token is replayed.
  - Supports single-session **Sign Out** (`POST /api/v1/auth/logout`) and global **Sign out all devices** (`POST /api/v1/auth/logout-all`).
- **CSRF Protection:** Cookie-authenticated mutating requests verify double-submit `X-CSRF-Token` headers against the `clara_csrf_token` cookie.
- **Brute-Force & Abuse Controls:** Account lockout after repeated failed logins (`AUTH_MAX_FAILED_LOGINS`, `AUTH_LOCKOUT_MINUTES`) plus PostgreSQL-backed shared sliding rate limits (`rate_limit_buckets`) across login, registration, refresh, admin writes, retrieval, and AI endpoints.
- **Tamper-Evident Audit Logging:** Security-relevant events (logins, lockouts, role changes, assignment grants/revocations, RBAC denials, patient access) are written to `audit_logs` with sequential SHA-256 `prev_hash` -> `event_hash` chaining verifiable via `GET /api/v1/security/audit-logs/verify`.

---

## 15. Hybrid Retrieval Mechanism

```mermaid
flowchart LR
    Q["Doctor Question + Patient ID"] --> R["Deterministic Query Router"]
    R -- "Unsupported / Off-Topic" --> GUARD["Insufficient-Evidence Guard\n(Brief Natural Reply)"]
    R -- "Exact Factual Query" --> SQL["Parameterized SQL Retrieval\n(WHERE subject_id = :id)"]
    R -- "Clinical / Longitudinal Query" --> SQL
    R -- "Clinical / Longitudinal Query" --> VEC["pgvector Cosine Search\n(WHERE subject_id = :id)"]
    SQL --> FUSE["Weighted Rank Fusion & Dedup"]
    VEC --> FUSE
    FUSE --> CTX["Bounded Context Builder\n(Stable E1..En Provenance)"]
    CTX --> LLM["Local Ollama (llama3.2:latest)\nStrict JSON Schema"]
    LLM -- "Valid JSON + Verified Citations" --> OUT["Plain-English Clinical Answer\n+ Expandable Evidence"]
    LLM -- "Timeout / Offline / Invalid JSON" --> FB["Deterministic Plain-English Fallback"]
    FB --> OUT
```

The deterministic query router (`backend/retrieval/query_router.py`) inspects each question (and recent same-patient chat history for follow-ups) to classify intent and select `sql`, `hybrid`, or `none`:
- Exact count, demographic, or date questions execute in authoritative `sql` mode.
- Broad clinical, diagnosis/medication, lab trend, and semantic context questions execute in `hybrid` mode.
- Requests for clinical records not on file (e.g., discharge summaries, radiology reports, allergy notes) or non-clinical queries short-circuit cleanly to `none` without invoking the LLM.

---

## 16. SQL-Based Clinical Data Retrieval

All structured retrieval executes through strictly parameterized SQLAlchemy 2.0 queries (`ClinicalRepository` and `LabTrendRepository`)—the LLM **never** writes or executes SQL.

- Every query binds `subject_id == target_subject_id` (and optional `hadm_id`) at the SQL `WHERE` clause level.
- Supports demographics, hospital admissions, coded diagnoses, past medication orders, abnormal-prioritized recent labs, chronological lab trends with numeric deltas, procedures, ICU stays, care-unit transfers, care team handoffs, microbiology cultures, and unified timelines.
- Missing numeric values (`valuenum IS NULL`) are explicitly preserved and never converted to zero or normal.

---

## 17. Vector Search and Semantic Retrieval

- Local embeddings are generated using Ollama's `nomic-embed-text:latest` model (768 dimensions) via `OllamaEmbeddingProvider` (`backend/retrieval/embeddings.py`).
- Embeddings are stored in `clinical_embeddings` with an HNSW cosine-distance index (`ix_clinical_embeddings_embedding_hnsw_cosine`).
- Every vector search enforces `WHERE subject_id = :subject_id` in PostgreSQL before ranking by cosine similarity (`1.0 - cosine_distance`), ensuring zero cross-patient retrieval leakage.
- If the embedding model or vector operator is temporarily unavailable, hybrid retrieval degrades cleanly to exact SQL retrieval without failing the request.

---

## 18. Evidence Fusion and Context Building

- **Weighted Rank Fusion (`fuse_sql_and_vector_results`):**
  - SQL rank score: $\text{sql\_score} = \frac{1}{1 + 0.15 \times \text{rank}}$
  - Vector similarity score: $\text{vector\_score} = \text{clamp}(1.0 - \text{cosine\_distance}, 0, 1)$
  - Fused score: $\text{fused\_score} = \min(1.0,\; w_{\text{sql}} \cdot \text{sql\_score} + w_{\text{vec}} \cdot \text{vector\_score} + b_{\text{overlap}} \cdot \mathbb{I}[\text{both}])$
  - Default weights ($w_{\text{sql}} = 0.65$, $w_{\text{vec}} = 0.35$, $b_{\text{overlap}} = 0.10$) keep verified SQL records authoritative while boosting dual-corroborated items and surfacing semantically relevant matches.
- **Canonical Deduplication & Bounded Context (`backend/retrieval/evidence_context.py`):**
  - Deduplicates items by `(source_table, source_record_id)`, verifies every item belongs to the target `subject_id`, assigns stable short provenance IDs (`E1`, `E2`, …), enforces item and character budgets, and drops any facts whose source references were truncated so dangling citations cannot occur.

---

## 19. Local LLM Integration and Fallback Mechanism

- **Local Runtime (`backend/llm/ollama_client.py`):** Connects exclusively to local Ollama (`OLLAMA_BASE_URL`, default `http://127.0.0.1:11434`, `ALLOW_EXTERNAL_LLM=false`) with `format: "json"`, `temperature: 0`, `num_ctx: 4096`, `keep_alive: "15m"`, task-specific `num_predict` caps (`700` for Q&A, `768` for Handoff), configurable connect (`10s`) and read (`90s`) timeouts, and an in-process concurrency lock to prevent duplicate overlapping CPU inference requests.
- **Strict Grounding & Citation Validation:** Responses must validate against Pydantic schemas (`HandoffSummaryContent`, `LLMQuestionAnswerPayload`). Inline `[E#]` tags are resolved to verified `source_reference` strings, and any unretrieved or hallucinated citations are stripped.
- **Automatic Deterministic Fallback:** Whenever Ollama is unreachable, times out, returns malformed JSON, or fails schema validation (or when a clinician unchecks **Use AI summary**), CLARA automatically returns a clean, plain-English **Structured Summary** built directly from the verified SQL/hybrid evidence set—never crashing and never fabricating claims.

---

## 20. Patient Profile and Longitudinal Timeline

- **Patient Profile (`/patients/{subject_id}`):** Presents plain-English demographics (`Female · Age 52`), recorded date of death only when present (omitted cleanly when absent), 4 primary clinical stat cards, populated categories under **Clinical Records on File**, a **Recent Hospital Stays** table with readable admission types and discharge destinations, quick navigation cards, and the embedded **Patient Chatbot**.
- **Clinical Timeline (`/patients/{subject_id}/timeline`):** Aggregates admissions, ICU stays, unit transfers, care team changes, procedures, and microbiology results into reverse-chronological date groups with interactive category filter pills and pagination.

---

## 21. Lab Trends and Visualization

The **Laboratory Trends** workspace (`/patients/{subject_id}/labs`) offers three coordinated tabs with visit and date-range filters:
1. **Trend Analysis:** Searchable test catalog, interactive Recharts line chart (`LabTrendChart.tsx`) with dashed reference-range lines (drawn only when bounds are consistent across measurements), automatic plot suppression when mixed units are detected, summary cards (`Measurements`, `Flagged Abnormal`, `Overall Change`, `Units`), and chronological measurement table distinguishing lab report flags from reference-range status.
2. **Recent Results:** Latest result per lab test with one-click jump to its longitudinal trend chart.
3. **Full Lab History:** Paginated chronological lab log with an **Abnormal results only** toggle and explicit missing-value preservation.

---

## 22. Clinical Handoff Summaries

The **Handoff Summary** page (`/patients/{subject_id}/handoff`) synthesizes a concise, plain-English transition-of-care briefing covering:
- **Patient Overview**, **Hospital Admissions**, **Diagnoses**, **Past Medication Orders** (with an explicit historical-order disclaimer banner and verbatim stop-before-start timing notices when present), **Laboratory Findings & Trends** (separating recorded lab results from calculated **Observed Trends**), **ICU Stays**, **Procedures**, and **Transfers & Care Teams**.
- Empty clinical categories are omitted cleanly rather than displaying placeholder cards.
- **Supporting Evidence & Source Records** remains collapsed by default and expands on click to reveal every retrieved and cited record.
- An in-memory cache keyed by `(userId, subjectId, mode)` makes revisiting the tab instant while **Regenerate** forces a fresh run.

---

## 23. Clinical Assistant

The **Clinical Assistant** (`/patients/{subject_id}/assistant`) supports focused single-patient Q&A with optional hospital-visit (`hadm_id`) scoping, suggested clinical prompts, duplicate-submission prevention, and structured response cards:
- **Summary** (plain-English direct answer with inline raw IDs stripped for readability)
- **Key Findings** and **Observed Trends** (shown only when populated)
- **Notable Abnormal Results & Alerts** (automatically highlighted when abnormal labs, timing anomalies, or in-hospital mortality events appear)
- **Supporting Evidence & Source Records** (expandable drawer with cited badges)
- When asked about information not present in the patient's chart, CLARA responds briefly and naturally with a `Not in chart` badge without inventing facts.

---

## 24. Persistent Patient Chatbot

Embedded directly inside every Patient Profile (`PatientChatbotSection.tsx`), the **Patient Chatbot** provides an independent, persistent multi-turn conversation for each `(doctor, patient)` pair:
- Backed by PostgreSQL (`patient_chat_sessions` and `patient_chat_messages`) so conversation history persists across navigation and browser reloads.
- Passes recent turns from the **same** `(doctor, patient)` thread as follow-up context while grounding every new reply strictly in retrieved patient records.
- Strictly isolated across both patients and doctors—one patient's or doctor's chat history never leaks into another workspace.
- Includes starter prompts, Enter-to-send / Shift+Enter newline support, input length validation (3–500 characters), retry on transient errors, expandable Supporting Evidence per message, and confirmed **Clear Chat**.

---

## 25. Dashboard and Patient Management

- **Doctor Dashboard (`/dashboard`):** Six continuous sections in order: (1) Welcome banner with clinician name and department, (2) Assigned Patients overview card, (3) Quick Patient Lookup by ID, (4) Recently Opened Patients persisted in PostgreSQL, (5) Integrated Patient Directory with search, gender filter, care-period filter, and pagination, and (6) Footer.
- **Admin Console (`/admin`):** Role-gated administration portal organized into 8 sections: **Overview**, **User Management**, **Patient Management**, **Doctor Assignments**, **System Health**, **AI & Retrieval**, **Security & Audit** (including one-click SHA-256 hash-chain verification), and **System & Compliance**.

---

## 26. API Overview

Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs` when the backend is running. Below are all implemented endpoints:

### Health & Runtime Status
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Application liveness and local-first privacy posture |
| `GET` | `/api/v1/health/database` | PostgreSQL connectivity and clinical table accessibility (Admin) |
| `GET` | `/api/v1/health/llm` | Local Ollama connectivity and configured model availability |
| `GET` | `/api/v1/health/embeddings` | Aggregate `pgvector` embedding coverage metadata (Admin) |

### Authentication & Session Lifecycle
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/v1/auth/register` | Public Doctor self-registration (`doctor` role enforced) |
| `POST` | `/api/v1/auth/login` | Authenticate clinician, issue JWT + `HttpOnly` refresh cookie + CSRF cookie |
| `POST` | `/api/v1/auth/refresh` | Rotate refresh cookie and issue a fresh access token |
| `POST` | `/api/v1/auth/logout` | Revoke current session and clear cookies |
| `POST` | `/api/v1/auth/logout-all` | Revoke all active sessions for the current user across devices |
| `GET` | `/api/v1/auth/me` | Return current authenticated user profile |
| `POST` | `/api/v1/auth/change-password` | Update password with current-password verification |

### Patient Directory, Clinical Records & Timeline
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/patients` | Paginated, gender-filterable directory of authorized patients |
| `GET` | `/api/v1/patients/recent` | Authenticated clinician's recently opened patients |
| `POST` | `/api/v1/patients/{subject_id}/open` | Record a patient-open activity event for the current clinician |
| `GET` | `/api/v1/patients/{subject_id}` | Patient demographics and clinical record counts |
| `GET` | `/api/v1/patients/{subject_id}/admissions` | Hospital stays for the patient |
| `GET` | `/api/v1/patients/{subject_id}/diagnoses` | Coded diagnoses for the patient |
| `GET` | `/api/v1/patients/{subject_id}/medications` | Past hospital medication orders (with timing-anomaly flags) |
| `GET` | `/api/v1/patients/{subject_id}/labs` | Laboratory events (optional abnormal-only filter) |
| `GET` | `/api/v1/patients/{subject_id}/labs/trends` | Catalog of recorded lab tests for the patient |
| `GET` | `/api/v1/patients/{subject_id}/labs/trends/{itemid}` | Chronological time series, reference ranges, and numeric delta for a lab test |
| `GET` | `/api/v1/patients/{subject_id}/labs/recent` | Most recent measurement per lab test |
| `GET` | `/api/v1/patients/{subject_id}/labs/history` | Paginated full laboratory history with date/visit/abnormal filters |
| `GET` | `/api/v1/patients/{subject_id}/procedures` | Hospital and ICU procedures |
| `GET` | `/api/v1/patients/{subject_id}/icu-stays` | ICU stay records |
| `GET` | `/api/v1/patients/{subject_id}/transfers` | Care-unit transfers |
| `GET` | `/api/v1/patients/{subject_id}/services` | Care team / service handoffs |
| `GET` | `/api/v1/patients/{subject_id}/microbiology` | Microbiology culture and susceptibility records |
| `GET` | `/api/v1/patients/{subject_id}/timeline` | Unified chronological timeline across clinical domains |

### Clinical Intelligence, Hybrid Retrieval & Persistent Chat
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/patients/{subject_id}/handoff-summary` | Generate plain-English handoff summary (local Ollama or deterministic fallback) |
| `GET` | `/api/v1/patients/{subject_id}/summary-preview` | Generate longitudinal structured summary preview |
| `POST` | `/api/v1/patients/{subject_id}/retrieve` | Execute patient-scoped SQL, vector, or hybrid retrieval with rank fusion |
| `POST` | `/api/v1/patients/{subject_id}/ask` | Patient-scoped Clinical Assistant Q&A with citation verification |
| `GET` | `/api/v1/patients/{subject_id}/chat/history` | Retrieve clinician-owned chat history for the patient |
| `POST` | `/api/v1/patients/{subject_id}/chat` | Send a persistent patient-scoped chat message |
| `DELETE` | `/api/v1/patients/{subject_id}/chat/history` | Clear the clinician's chat history for the patient |
| `GET` | `/api/v1/patients/{subject_id}/chat/sessions/{session_id}` | Inspect a specific clinician-owned chat session |

### Administration, Assignments & Security Audit
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/v1/admin/overview` | Aggregate user, session, patient, and assignment totals |
| `GET` / `POST` | `/api/v1/admin/users` | List users or provision a new clinician/auditor/admin account |
| `GET` / `PATCH` | `/api/v1/admin/users/{user_id}` | Inspect or update user metadata/role |
| `POST` | `/api/v1/admin/users/{user_id}/activate` | Activate a user account |
| `POST` | `/api/v1/admin/users/{user_id}/deactivate` | Deactivate a user account and revoke active sessions |
| `POST` | `/api/v1/admin/users/{user_id}/revoke-sessions` | Force-revoke all active sessions for a user |
| `GET` | `/api/v1/admin/users/{user_id}/assignments` | List patient assignments for a specific doctor |
| `GET` / `POST` | `/api/v1/admin/assignments` | List all assignments or grant a doctor-patient assignment |
| `DELETE` | `/api/v1/admin/assignments/{assignment_id}` | Revoke a doctor-patient assignment |
| `POST` | `/api/v1/admin/assignments/{assignment_id}/restore` | Restore a revoked assignment |
| `GET` | `/api/v1/security/overview` | Security posture summary (Admin & Auditor) |
| `GET` | `/api/v1/security/audit-logs` | Paginated, filterable security audit log entries (Admin & Auditor) |
| `GET` | `/api/v1/security/audit-logs/verify` | Verify SHA-256 hash-chain integrity across `audit_logs` (Admin & Auditor) |

---

## 27. Project Folder Structure

```text
CLARA/
├── alembic/                    # Alembic migration environment and 7 schema migrations
├── backend/
│   ├── api/
│   │   ├── deps.py             # Request DB session, auth, and service dependencies
│   │   └── v1/                 # FastAPI routers (auth, patients, intelligence, retrieval, chat, admin, security_audit, health)
│   ├── core/                   # Settings, Argon2id/JWT crypto, RBAC, rate limiting, middleware, logging, exceptions
│   ├── db/                     # SQLAlchemy 2.0 ORM models, engine config, session factory
│   ├── llm/                    # Local Ollama HTTP client and grounded clinical prompts
│   ├── retrieval/              # Clinical/lab/chat/audit repos, query router, embeddings, hybrid fusion, formatters
│   ├── schemas/                # Pydantic v2 request/response schemas
│   ├── services/               # Auth, handoff, Q&A, chat, lab trends, recent patients, admin, audit services
│   └── main.py                 # FastAPI entrypoint
├── frontend/
│   ├── app/                    # Next.js 16 App Router pages (login, signup, dashboard, patients, admin, security)
│   ├── components/             # Modular UI, layout, auth, charts, clinical views, assistant, admin panels
│   ├── lib/                    # Typed API client, AuthProvider context, types, plain-English formatters
│   ├── __tests__/              # Jest + React Testing Library test suites (11 suites)
│   └── package.json            # Frontend dependencies and npm scripts
├── scripts/
│   ├── auth/                   # Local user seeding and doctor assignment backfill utilities
│   ├── data_cleaning/          # Reproducible schema validation and Parquet cleaning pipeline
│   ├── database/               # Schema init, Parquet ingestion, validation, and safe local reset scripts
│   ├── embeddings/             # Local pgvector clinical embedding generator
│   └── evaluation/             # Grounding and retrieval evaluation harness
├── tests/                      # Pytest backend, DB, retrieval, grounding, auth, RBAC & plain-English suites (18 files)
├── docker-compose.yml          # Local PostgreSQL 16 + pgvector container definition
├── requirements.txt            # Python backend and data-engineering dependencies
├── alembic.ini                 # Alembic configuration
├── .env.example                # Non-secret environment configuration template
└── .gitignore                  # Blocks secrets, .env, raw data, databases, venvs, and build artifacts
```

---

## 28. Installation Prerequisites

- **Python:** 3.12 or 3.13+
- **Node.js:** 20+ (with `npm`)
- **Docker Desktop:** Running locally (for the `pgvector/pgvector:pg16` PostgreSQL container)
- **Ollama:** Installed locally ([https://ollama.com](https://ollama.com)) with these models pulled:
  ```powershell
  ollama pull llama3.2:latest
  ollama pull nomic-embed-text:latest
  ```

---

## 29. Environment Configuration

Copy [`.env.example`](.env.example) to `.env` in the repository root and set your local values. **Never commit `.env` or real secrets.**

| Variable Group | Key Variables | Default / Example | Notes |
| :--- | :--- | :--- | :--- |
| **Application** | `APP_ENV`, `LOG_LEVEL` | `development`, `INFO` | Controls runtime posture and structured log verbosity. |
| **PostgreSQL** | `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `DATABASE_URL` | `localhost`, `5433` (or `5432`), `clara_db`, `clara_user` | Set a strong local password in `.env`. |
| **API & Frontend** | `BACKEND_HOST`, `BACKEND_PORT`, `CORS_ORIGINS`, `NEXT_PUBLIC_API_BASE_URL` | `127.0.0.1`, `8000`, `http://127.0.0.1:3000` | Aligns frontend requests and CORS allowed origins. |
| **Local Ollama** | `LLM_PROVIDER`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, `OLLAMA_EMBEDDING_MODEL`, `OLLAMA_NUM_CTX`, `OLLAMA_KEEP_ALIVE`, `LLM_CONNECT_TIMEOUT_SECONDS`, `LLM_TIMEOUT_SECONDS`, `ENABLE_DETERMINISTIC_FALLBACK` | `ollama`, `http://127.0.0.1:11434`, `llama3.2:latest`, `nomic-embed-text:latest`, `4096`, `15m`, `10`, `90`, `true` | `LLM_TIMEOUT_SECONDS=90` is recommended on CPU-only machines; fallback stays enabled by default. |
| **Embeddings** | `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL`, `EMBEDDING_DEVICE`, `EMBEDDING_DIMENSION` | `ollama`, `nomic-embed-text:latest`, `cpu`, `768` | Matches `clinical_embeddings.embedding` `vector(768)` schema. |
| **Auth & Cookies** | `API_AUTH_ENABLED`, `JWT_SECRET_KEY`, `JWT_ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_DAYS`, `AUTH_MAX_FAILED_LOGINS`, `AUTH_LOCKOUT_MINUTES`, `AUTH_REFRESH_COOKIE_NAME`, `AUTH_CSRF_COOKIE_NAME` | `true`, 32+ char random secret, `HS256`, `15`, `7`, `5`, `15` | Generate `JWT_SECRET_KEY` with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. |
| **Rate Limiting & Audit** | `AUDIT_FAIL_CLOSED_CRITICAL`, `RATE_LIMIT_ENABLED`, `RATE_LIMIT_FAIL_CLOSED`, `AUTO_ASSIGN_DEMO_PATIENTS_ON_SIGNUP` | `true`, `true`, `true`, `true` | Set `AUTO_ASSIGN_DEMO_PATIENTS_ON_SIGNUP=false` for restricted assignment workflows. |
| **Privacy Safeguards** | `ALLOW_EXTERNAL_LLM`, `LOG_CLINICAL_CONTENT` | `false`, `false` | Keeps all inference strictly local and suppresses raw clinical text from logs. |

---

## 30. Step-by-Step Local Setup

```powershell
# 1. Clone the repository
git clone https://github.com/vennela-velagapudi/CLARA.git
cd CLARA

# 2. Create and populate the Python virtual environment
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. Install frontend dependencies
npm --prefix frontend install

# 4. Create your local .env from .env.example and fill in local credentials + JWT_SECRET_KEY
Copy-Item .env.example .env

# 5. Pull required local Ollama models
ollama pull llama3.2:latest
ollama pull nomic-embed-text:latest
```

---

## 31. Database Startup Instructions

```powershell
# Start the local PostgreSQL 16 + pgvector Docker container (reads local .env)
docker compose up -d postgres

# Verify container health
docker ps --filter "name=clara-postgres"

# Apply Alembic migrations (enables pgvector 768-dim HNSW, auth, RBAC, audit, recent patients)
.venv\Scripts\python.exe scripts/database/init_schema.py

# (Optional) Seed local admin/doctor accounts if setting up a fresh local database
.venv\Scripts\python.exe scripts/auth/seed_local_users.py

# (Optional) Generate local pgvector clinical embeddings after loading clinical tables
.venv\Scripts\python.exe scripts/embeddings/generate_embeddings.py
```

---

## 32. Backend Startup Instructions

```powershell
# Development mode (auto-reload)
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload

# Or standard local server mode
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Verify the backend is live:
- Health endpoint: `http://127.0.0.1:8000/health`
- Local LLM status: `http://127.0.0.1:8000/api/v1/health/llm`
- OpenAPI docs: `http://127.0.0.1:8000/docs`

---

## 33. Frontend Startup Instructions

```powershell
# Development server
npm --prefix frontend run dev

# Or optimized production build & server
npm --prefix frontend run build
npm --prefix frontend run start
```

Open the application in your browser at `http://127.0.0.1:3000`.

---

## 34. Testing and Verification

Run the complete automated verification suite from the repository root:

```powershell
# Backend & retrieval test suite (Pytest — 121 tests)
.venv\Scripts\python.exe -m pytest tests/ -q

# Frontend unit & component tests (Jest + React Testing Library — 11 suites / 41 tests)
npm --prefix frontend run test:ci

# TypeScript strict type checking
npm --prefix frontend run typecheck

# ESLint code quality check
npm --prefix frontend run lint

# Next.js production build verification
npm --prefix frontend run build
```

---

## 35. Security and Privacy Considerations

- **Zero Clinical Data or Secrets in Git:** `.gitignore` blocks `.env`, `.env.*`, raw/processed data files (`data/*`, `.csv`, `.parquet`, `.sql`, `.db`, `.dump`), certificates/keys, virtual environments, `node_modules`, `.next`, and log files.
- **Local-Only AI Execution:** `ALLOW_EXTERNAL_LLM=false` by default prevents clinical content from being transmitted to third-party LLM services.
- **Zero Clinical Content in Logs:** `LOG_CLINICAL_CONTENT=false` keeps patient-level clinical values, questions, and generated answers out of server logs and error traces.
- **Patient-Scoped Boundaries:** Every SQL query, `pgvector` similarity search, handoff generation, Q&A turn, and chat thread is bound to a single authorized patient (`subject_id`) and verified against doctor-patient assignments.
- **Defense in Depth:** Combines Argon2id password hashing, rotating `HttpOnly` refresh cookies with replay detection, double-submit CSRF tokens, PostgreSQL-backed rate limiting, strict security headers, and hash-chained audit logs.

---

## 36. Current Limitations and Future Improvements

### Current Limitations
- **CPU-Bound Local LLM Latency:** Running `llama3.2:latest` on CPU-only hardware takes roughly 10–75 seconds depending on prompt complexity; hardware GPU acceleration significantly reduces latency.
- **Occasional Non-JSON LLM Completions:** Smaller local quantized models can occasionally emit malformed JSON; CLARA handles this gracefully via automatic deterministic fallback.
- **Client-Side Care-Period Filtering:** On the Patient Directory, the Care Period filter narrows the currently loaded page slice rather than re-querying across all pages on the server.
- **Structured Records Scope:** Current workflows operate over structured clinical tables (demographics, stays, diagnoses, medications, labs, procedures, transfers, services, microbiology) without an unstructured clinical-note ingestion module.

### Future Improvements
- GPU-accelerated local inference or streaming token delivery for lower perceived latency.
- Server-side multi-criteria patient directory filtering and sorting.
- Authorized integration of unstructured clinical notes into the existing `pgvector` pipeline.
- Expanded longitudinal alerting (e.g., automated multi-lab trend panels and cross-admission medication reconciliation comparisons).
- Exportable printable/PDF physician handoff briefs with full citation appendices.

---

## 37. Academic and Research Disclaimer

CLARA is developed strictly for **academic evaluation, software engineering demonstration, and clinical informatics research**. It has **not** undergone clinical validation, regulatory clearance (such as FDA or CE marking), or hospital security certification, and must **not** be used to diagnose, treat, or make clinical decisions for real patients. Always verify clinical information against official electronic health records and qualified medical judgment.

---

## 38. Contributors and Acknowledgements

- **Author & Lead Developer:** Vennela Velagapudi ([@vennela-velagapudi](https://github.com/vennela-velagapudi))
- **Open-Source Ecosystem:** Built with FastAPI, SQLAlchemy, PostgreSQL, `pgvector`, Next.js, React, Tailwind CSS, Recharts, Lucide React, Ollama, Pytest, and Jest.
