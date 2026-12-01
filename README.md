# CLARA — Clinical Longitudinal Analysis and Retrieval Assistant

CLARA is a clinical decision-support and handoff assistant built from scratch to help doctors understand longitudinal patient histories and retrieve relevant, evidence-grounded clinical information when care transitions between clinicians.

**Repository:** https://github.com/vennela-velagapudi/CLARA

---

## Project Purpose

When a patient's care transfers between physicians, shifts, or departments, clinicians must rapidly synthesize fragmented longitudinal histories—admissions, diagnoses, medications, laboratory trends, procedures, and clinical notes—without missing critical context.

CLARA addresses this problem by providing:
- **Patient-scoped longitudinal timelines** preserving `subject_id` and `hadm_id` relationships.
- **Hybrid SQL + semantic retrieval** combining exact structured clinical queries with vector search over appropriate unstructured clinical text.
- **Evidence-grounded clinical answers** with explicit source references and explicit preservation of missing clinical data.
- **Deterministic fallback summaries** whenever local LLM inference is unavailable.

---

## Technology Architecture

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | Next.js 16, React 19, TypeScript, Tailwind CSS v4, Recharts, Lucide React |
| **Backend & API** | Python, FastAPI, SQLAlchemy, Pydantic |
| **Database & Search** | PostgreSQL, `pgvector` |
| **Data Engineering** | Pandas, NumPy, PyArrow, Python validation scripts |
| **AI & Retrieval** | Local LLM inference via Ollama (default), Sentence Transformers embeddings, hybrid SQL + vector retrieval, deterministic fallback |
| **Testing** | Pytest (Python backend & pipelines), Jest (Frontend) |

For full system design details, data flow, and architectural guardrails, see [`docs/architecture.md`](docs/architecture.md) and [`AGENTS.md`](AGENTS.md).

---

## Dataset Dependency

CLARA currently uses **MIMIC-IV Clinical Database Demo 2.2** (`mimic-iv-clinical-database-demo-2.2`), stored **outside this Git repository**.

- **Zero raw or processed clinical data in Git:** No raw or cleaned MIMIC-IV files are committed to this repository. [`.gitignore`](.gitignore) blocks `data/*` (allowing only [`data/README.md`](data/README.md)) along with `.csv`, `.csv.gz`, `.parquet`, database files, and `.env` secrets.
- **No `note/` module in Demo 2.2:** MIMIC-IV Demo 2.2 includes `hosp/` (22 CSV tables) and `icu/` (9 CSV tables), but **does not contain a `note/` module** (no discharge summaries or radiology reports). Note-based clinical RAG retrieval is **not currently available or implemented**; CLARA's architecture remains ready for future authorized clinical-note integration.
- **Schema-first verification & cleaning:** CLARA never assumes Kaggle table or column names.
  - Phase 0 metadata audit: [`scripts/inspect_dataset.py`](scripts/inspect_dataset.py)
  - Phase 1 reproducible cleaning pipeline: [`scripts/clean_dataset.py`](scripts/clean_dataset.py) and [`scripts/data_cleaning/`](scripts/data_cleaning/)
- **Documentation:** See [`docs/dataset-documentation.md`](docs/dataset-documentation.md), [`docs/data-cleaning-report.md`](docs/data-cleaning-report.md), and [`data/README.md`](data/README.md).

### Running Phase 0 Audit, Phase 1 Cleaning & Phase 2 PostgreSQL Integration Locally

#### 1. Python Virtual Environment
```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

#### 2. Phase 0 & Phase 1 (Audit + Cleaning)
```powershell
# Phase 0: Metadata-only dataset audit (outputs to gitignored data/audit/)
py scripts/inspect_dataset.py "<PATH_TO_MIMIC_IV_DEMO_2.2>" --output-dir data/audit

# Phase 1: Reproducible cleaning pipeline (outputs Parquet to gitignored data/processed/)
.venv\Scripts\python.exe scripts\clean_dataset.py "<PATH_TO_MIMIC_IV_DEMO_2.2>"
```

#### 3. Phase 2 & Phase 4A — Local PostgreSQL 16 + `pgvector` Setup, Migrations & Validation

**Recommended (Active in Phase 4A) — Docker PostgreSQL 16 + `pgvector` (`pgvector/pgvector:pg16`):**
```powershell
# Start dedicated CLARA PostgreSQL 16 + pgvector container on 127.0.0.1:5433 (reads local .env)
docker compose up -d postgres

# Check container status and readiness
docker ps --filter "name=clara-postgres"
```
> *Active Runtime:* CLARA uses `pgvector/pgvector:pg16` (`PostgreSQL 16.16`, `pgvector 0.8.7`) bound strictly to `127.0.0.1:5433` with persistent Docker volume `clara_clara_pgdata`, leaving any separate Windows PostgreSQL service on port `5432` untouched. Alembic migration `0003_enable_pgvector_768` enables `CREATE EXTENSION vector`, upgrades `clinical_embeddings.embedding` to native `vector(768)` (matching local Ollama `nomic-embed-text`), and creates the HNSW cosine index `ix_clinical_embeddings_embedding_hnsw_cosine`. See [`docs/phase-4a-pgvector-report.md`](docs/phase-4a-pgvector-report.md) for backup and rollback/recovery procedures.

**Configure Local Environment Variables (`.env` — never commit):**
Copy [`.env.example`](.env.example) to `.env` and fill in your local `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `DATABASE_URL`.

**Run Migrations, Parquet Ingestion, Validation & Safe Local Reset:**
```powershell
# Apply Alembic migrations and check PostgreSQL / pgvector status
.venv\Scripts\python.exe scripts/database/init_schema.py

# Load all 22 cleaned Parquet datasets in FK order (transactional & idempotent)
.venv\Scripts\python.exe scripts/database/ingest_parquet.py

# Run live database validation and generate docs/database-validation-report.md
.venv\Scripts\python.exe scripts/database/validate_db.py

# Run full Pytest suite (Phase 1 cleaning + Phase 2 database + Phase 3A backend/LLM)
.venv\Scripts\python.exe -m pytest tests/ -v

# Safely reset local development schema (localhost only; runs alembic downgrade base -> upgrade head)
.venv\Scripts\python.exe scripts/database/reset_db.py --yes
```

#### 4. Phase 3A & Phase 3B — Local FastAPI Backend, Clinical Intelligence & Local Ollama

```powershell
# Start the local FastAPI backend (reads PostgreSQL & Ollama config from .env)
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload

# Key verified Phase 3A & Phase 3B endpoints:
#   GET  http://127.0.0.1:8000/health
#   GET    http://127.0.0.1:8000/api/v1/health/database
#   GET    http://127.0.0.1:8000/api/v1/health/llm
#   GET    http://127.0.0.1:8000/api/v1/health/embeddings
#   GET  http://127.0.0.1:8000/api/v1/patients
#   GET  http://127.0.0.1:8000/api/v1/patients/{subject_id}/handoff-summary
#   GET  http://127.0.0.1:8000/api/v1/patients/{subject_id}/labs/trends
#   GET  http://127.0.0.1:8000/api/v1/patients/{subject_id}/labs/trends/{itemid}
#   GET  http://127.0.0.1:8000/api/v1/patients/{subject_id}/labs/recent
#   POST   http://127.0.0.1:8000/api/v1/patients/{subject_id}/retrieve
#   POST   http://127.0.0.1:8000/api/v1/patients/{subject_id}/ask
#   GET    http://127.0.0.1:8000/api/v1/patients/{subject_id}/chat/history
#   POST   http://127.0.0.1:8000/api/v1/patients/{subject_id}/chat
#   DELETE http://127.0.0.1:8000/api/v1/patients/{subject_id}/chat/history
#   GET    http://127.0.0.1:8000/docs
```

For full backend design, API endpoints, Phase 3B clinical intelligence report, Phase 3C frontend report, Phase 3D patient chatbot report, local Ollama model selection (`llama3.2:latest` + `nomic-embed-text:latest`), and privacy controls, see:
- [`docs/backend-architecture.md`](docs/backend-architecture.md)
- [`docs/api-documentation.md`](docs/api-documentation.md)
- [`docs/phase-3b-clinical-intelligence-report.md`](docs/phase-3b-clinical-intelligence-report.md)
- [`docs/phase-3c-frontend-report.md`](docs/phase-3c-frontend-report.md)
- [`docs/phase-3d-patient-chatbot-report.md`](docs/phase-3d-patient-chatbot-report.md)
- [`docs/phase-4a-pgvector-report.md`](docs/phase-4a-pgvector-report.md)
- [`docs/phase-4b-embedding-report.md`](docs/phase-4b-embedding-report.md)
- [`docs/phase-4c-hybrid-retrieval-report.md`](docs/phase-4c-hybrid-retrieval-report.md)
- [`docs/phase-5a-evaluation-report.md`](docs/phase-5a-evaluation-report.md)
- [`docs/phase-5b-answer-quality-report.md`](docs/phase-5b-answer-quality-report.md)
- [`docs/phase-6a-auth-report.md`](docs/phase-6a-auth-report.md)
- [`docs/phase-6b-rbac-report.md`](docs/phase-6b-rbac-report.md)
- [`docs/phase-6c-patient-access-report.md`](docs/phase-6c-patient-access-report.md)
- [`docs/phase-6d-frontend-auth-report.md`](docs/phase-6d-frontend-auth-report.md)
- [`docs/phase-6e-security-audit-report.md`](docs/phase-6e-security-audit-report.md)
- [`docs/phase-6f-final-verification-report.md`](docs/phase-6f-final-verification-report.md)
- [`docs/CLARA_FINAL_PROJECT_REPORT.md`](docs/CLARA_FINAL_PROJECT_REPORT.md)
- [`docs/local-llm-setup.md`](docs/local-llm-setup.md)
- [`docs/security-and-privacy.md`](docs/security-and-privacy.md)

#### 5. Phase 3C — Local Doctor-Facing Frontend (Next.js 16 + React 19)

Start the backend in Terminal 1 (`http://127.0.0.1:8000`) and the frontend in Terminal 2 (`http://127.0.0.1:3000`):

```powershell
# Install frontend dependencies (first time only)
npm --prefix frontend install

# Optional: configure custom backend URL (defaults to http://127.0.0.1:8000)
# Copy frontend/.env.example to frontend/.env.local (never commit .env.local)

# Start local Next.js development server
npm --prefix frontend run dev

# Frontend verification commands
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run test:ci
npm --prefix frontend run build
```

#### 6. Phase 4B — Local Clinical Embedding Generation (`nomic-embed-text:latest`, 768 dims)

```powershell
# Check current embedding coverage by source table (zero clinical content printed)
.venv\Scripts\python.exe scripts\embeddings\generate_embeddings.py --status-only

# Run sample validation on first 2 patients
.venv\Scripts\python.exe scripts\embeddings\generate_embeddings.py --sample-patients 2 --batch-size 64

# Generate / resume embeddings across all 100 patients (idempotent upserts)
.venv\Scripts\python.exe scripts\embeddings\generate_embeddings.py --batch-size 64 --max-retries 3
```

#### 7. Phase 5A & Phase 5B — Offline Evaluation & Grounded LLM Benchmarking

```powershell
# Phase 5A: Retrieval comparison (SQL vs Vector vs Hybrid vs Auto) & baseline answer evaluation
.venv\Scripts\python.exe scripts\evaluation\run_evaluation.py

# Phase 5B: Dual-score (Pure LLM vs Fallback-Assisted) answer benchmark across dev & fresh holdout
.venv\Scripts\python.exe scripts\evaluation\phase5b_benchmark.py --models llama3.2:latest
```

#### 8. Phase 6A — Clinician Authentication & Local Account Seeding

```powershell
# Generate a local JWT_SECRET_KEY (add to local gitignored .env; never commit)
.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"

# Create a local clinician account interactively (Argon2id hashed; never pass passwords via CLI args)
.venv\Scripts\python.exe scripts\auth\seed_local_users.py `
  --email dr.patel@clara-hospital.org `
  --full-name "Dr. Maya Patel" `
  --role doctor `
  --department "Internal Medicine"
```

> Auth endpoints: `POST /api/v1/auth/login`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `POST /api/v1/auth/logout-all`, `GET /api/v1/auth/me`, and `POST /api/v1/auth/change-password`. Set `API_AUTH_ENABLED=true` and `JWT_SECRET_KEY` in `.env` to require Bearer JWT authentication on clinical routes. Non-development environments fail closed at startup if authentication is disabled or `JWT_SECRET_KEY` is missing/weak.
>
> Phase 6B–6E RBAC, Admin, Patient Assignment, Frontend Session Security, Audit Logging & Rate Limiting: `/api/v1/admin/users*`, `/api/v1/admin/overview`, `/api/v1/admin/assignments*`, `GET /api/v1/security/overview`, `GET /api/v1/security/audit-logs`, and `GET /api/v1/security/audit-logs/verify`. Doctors and auditors can access only actively assigned patients, each clinician owns an independent private chat session per assigned patient, the Next.js frontend uses in-memory Bearer access tokens + `HttpOnly` `SameSite=Lax` refresh cookies + double-submit `X-CSRF-Token` validation, all security/clinical-access events are recorded in a SHA-256 hash-chained PostgreSQL `audit_logs` table protected against `UPDATE`/`DELETE`, and shared PostgreSQL-backed rate limiting + defensive security headers protect auth, admin, retrieval, and AI routes (open the frontend and backend on matching hostnames locally, e.g., `http://127.0.0.1:3000` with `http://127.0.0.1:8000`).

> **Note:** CLARA is a research prototype for clinical informatics evaluation—it is **not** clinically validated or production-ready for live patient care.

---

## Development Phases

- **Phase 0 — Repository & Dataset Audit (Completed):** Independent repository setup, permanent rules (`AGENTS.md`), `.gitignore` protections, architecture/dataset documentation, and metadata-only dataset audit (`scripts/inspect_dataset.py`).
- **Phase 1 — MIMIC-IV Demo 2.2 Data Cleaning & Validation (Completed):** Verified source-to-target schema mapping (22 selected tables, 10 excluded), modular cleaning pipeline (`scripts/data_cleaning/`), Parquet exports under local `data/processed/`, referential integrity verification (43/43 checks), clinical code string preservation, missingness preservation, automated Pytest suite, and [`docs/data-cleaning-report.md`](docs/data-cleaning-report.md).
- **Phase 2 — PostgreSQL Database Integration (Completed):** Normalized 22-table clinical/dictionary schema + future-ready `clinical_embeddings` table (`backend/db/`), Alembic migrations (`alembic/`), transactional idempotent Parquet ingestion (`scripts/database/`), composite indexes, honest `pgvector` status detection, 10-check Pytest suite (`tests/test_database.py`), and [`docs/database-validation-report.md`](docs/database-validation-report.md).
- **Phase 3A — Backend Foundation, API Development & Local LLM Integration (Completed):** Modular FastAPI backend (`backend/`), strictly patient-scoped SQL retrieval across all 10 clinical domains, paginated v1 endpoints + unified chronological timeline, local-only Ollama client (`llama3.2:latest`) with structured JSON validation and deterministic fallback, replaceable local embedding interface (`nomic-embed-text:latest`), and automated API/LLM Pytest suite (`tests/test_api_and_llm.py`).
- **Phase 3B — Clinical Intelligence Layer (Completed):** Complete 9-section longitudinal physician handoff summary (`/handoff-summary`), chronological lab trend analysis (`/labs/history`, `/labs/recent`, `/labs/trends`, `/labs/trends/{itemid}`), grounded clinician Q&A over structured evidence (`POST /ask`) with deterministic query routing and `insufficient_evidence` safeguards, traceable `EvidenceItem` provenance, synthetic & live test suite (`tests/test_phase3b_intelligence.py`), and [`docs/phase-3b-clinical-intelligence-report.md`](docs/phase-3b-clinical-intelligence-report.md).
- **Phase 3C — Doctor-Facing Frontend Development (Completed):** Responsive Next.js 16 + React 19 + TypeScript + Tailwind CSS v4 clinical web application under [`frontend/`](frontend/) featuring Dashboard, Patient Directory, Patient Profile, Clinical Timeline, Recharts Laboratory Trends (with mixed-unit and missing-numeric guards), Longitudinal Handoff Summary, Clinician Q&A Assistant with expandable DB evidence provenance, Jest test suite (`frontend/__tests__/`), and [`docs/phase-3c-frontend-report.md`](docs/phase-3c-frontend-report.md).
- **Phase 3D — Patient-Specific Persistent Chatbot (Completed):** Dedicated **"Ask CLARA about this Patient"** chatbot embedded inside every patient's summary/profile page (`/patients/[subject_id]`), backed by independent per-patient PostgreSQL sessions (`patient_chat_sessions` & `patient_chat_messages`, Alembic migration `0002_patient_chat_tables` with composite `(session_id, subject_id)` FK isolation), conversation-aware follow-up context scoped strictly to the active patient, `/api/v1/patients/{subject_id}/chat*` endpoints, automated isolation tests (`tests/test_phase3d_patient_chat.py`, `frontend/__tests__/patient-chatbot.test.tsx`), and [`docs/phase-3d-patient-chatbot-report.md`](docs/phase-3d-patient-chatbot-report.md).
- **Phase 4A — PostgreSQL `pgvector` Setup & Verification (Completed):** Lossless staged migration and cutover to Docker `pgvector/pgvector:pg16` (`PostgreSQL 16.16`, `pgvector 0.8.7`) on `127.0.0.1:5433` (preserving original Windows cluster and external backup untouched), Alembic migration `0003_enable_pgvector_768` upgrading `clinical_embeddings.embedding` to native `vector(768)` (matching local Ollama `nomic-embed-text`) with HNSW cosine index (`vector_cosine_ops`), automated 768-dim vector insertion/similarity/dimension/isolation tests (`tests/test_phase4a_pgvector.py`), and [`docs/phase-4a-pgvector-report.md`](docs/phase-4a-pgvector-report.md).
- **Phase 4B — Clinical Embedding Generation & Storage (Completed):** Deterministic, null-preserving clinical text builders across 10 structured MIMIC-IV Demo 2.2 clinical domains (`backend/retrieval/clinical_text_builder.py`), resumable batch local Ollama embedding pipeline with 768-dim validation, retries, idempotent upserts, privacy-safe logging, coverage API (`GET /api/v1/health/embeddings`), and patient-scoped vector search (`backend/retrieval/embedding_pipeline.py`), indexing `38,883 / 38,883` (`100.00%`) embeddings across all `100` patients (`0` failures), verified with [`tests/test_phase4b_embeddings.py`](tests/test_phase4b_embeddings.py) and [`docs/phase-4b-embedding-report.md`](docs/phase-4b-embedding-report.md).
- **Phase 4C — Hybrid SQL + Vector Retrieval Fusion (Completed):** Patient-isolated hybrid retrieval architecture combining exact parameterized PostgreSQL SQL queries, local `pgvector` HNSW cosine search (`nomic-embed-text:latest`, 768 dims), deterministic 10-intent query routing (`backend/retrieval/query_router.py`), weighted rank fusion with canonical `(source_table, source_record_id)` deduplication (`backend/retrieval/hybrid_retrieval.py`), bounded single-patient context construction (`backend/retrieval/evidence_context.py`), `POST /api/v1/patients/{subject_id}/retrieve` endpoint, seamless integration into `/ask` and `/chat` with graceful SQL fallback and local Ollama `llama3.2:latest` grounding, verified with [`tests/test_phase4c_hybrid_retrieval.py`](tests/test_phase4c_hybrid_retrieval.py) (`62/62` Pytest + `23/23` Jest) and [`docs/phase-4c-hybrid-retrieval-report.md`](docs/phase-4c-hybrid-retrieval-report.md).
- **Phase 5A — Retrieval Evaluation & Benchmarking (Completed):** Offline SQL-derived 33-case evaluation framework across 11 clinical categories (`scripts/evaluation/`), side-by-side IR & latency benchmarking (`sql_only`, `vector_only`, `hybrid`, `auto_routed` — `auto_routed` achieved `P@5=0.8533`, `MRR=0.9370`, `nDCG@5=0.8878`, `Coverage=0.9500`, `100%` unanswerable abstention, `0` isolation violations, `0` duplicates), deterministic 6-check answer-quality evaluation (`deterministic_fallback` vs local `llama3.2:latest`), 10-scenario security & robustness test suite (`tests/test_phase5a_evaluation.py`), privacy-safe CSV/JSON results (`docs/evaluation/`), and [`docs/phase-5a-evaluation-report.md`](docs/phase-5a-evaluation-report.md) (engineering evaluation only; not clinical validation).
- **Phase 5B — LLM Answer Quality Improvement & Grounding (Completed):** Compact `[E#]`-indexed evidence formatting with explicit `EXACT_SQL` / `HYBRID_SQL_AND_VECTOR` / `SEMANTIC_VECTOR` origins, `NULL`/`MISSING` preservation, exact SQL domain counts, post-truncation fact filtering (`backend/retrieval/evidence_context.py`), configurable `OLLAMA_NUM_CTX=6144`, few-shot inline `[E#]` grounding prompt (`backend/llm/intelligence_prompts.py`), strict `E#` citation expansion & allowlist filtering (`backend/services/qa_service.py`), drug/medication allergy query-router fix (`backend/retrieval/query_router.py`), dual **Pure LLM vs. Fallback-Assisted** benchmarking across `llama3.2:latest` (default, 100% GPU) and `llama3:latest` (optional, >=8 GB VRAM) plus a fresh unseen 11-case 5-patient holdout (`scripts/evaluation/phase5b_benchmark.py`, `tests/test_phase5b_grounding.py`, [`docs/phase-5b-answer-quality-report.md`](docs/phase-5b-answer-quality-report.md)). Research prototype; not clinically validated.
- **Phase 6A — Clinician Authentication, Accounts & Session Management (Completed):** Alembic migration `0004_auth_users_and_sessions` (`users` & `auth_sessions` tables), Argon2id password hashing and strength validation (`pwdlib[argon2]`), failed-login tracking & temporary account lockout (`423 Locked`), generic anti-enumeration login errors, short-lived signed JWT access tokens (`PyJWT` with pinned algorithm and strict claim/session verification), single-use SHA-256-hashed opaque refresh tokens with rotation and whole-token-family replay revocation, `/api/v1/auth/*` endpoints (`login`, `refresh`, `logout`, `logout-all`, `me`, `change-password`), upgraded `AuthContext` & `require_clinical_access`, production fail-closed startup guards, log redaction hardening, interactive local clinician seeding CLI (`scripts/auth/seed_local_users.py`), verified with `85/85` Pytest + `23/23` Jest + live PostgreSQL end-to-end smoke verification ([`docs/phase-6a-auth-report.md`](docs/phase-6a-auth-report.md)).
- **Phase 6B — Role-Based Access Control (RBAC) & Admin Account Management (Completed):** Centralized RBAC permission dependencies (`backend/core/rbac.py`) enforcing authoritative database roles (`doctor`, `admin`, `auditor`) immediately across all clinical, chatbot, summary/Q&A, security metadata, and admin routes without duplicating Phase 6A authentication or altering clinical tables; dedicated administrator account management router (`backend/api/v1/admin.py`, `backend/services/admin_service.py`, `backend/schemas/admin.py`) covering account creation, filtered paginated listing, detail view, profile/role updates, activate/deactivate with immediate session revocation, `/revoke-sessions`, `/admin/overview`, and read-only `/security/overview` with self-deactivation/self-demotion and last-active-admin safeguards; verified with `90/90` Pytest + `23/23` Jest + live PostgreSQL RBAC smoke verification ([`docs/phase-6b-rbac-report.md`](docs/phase-6b-rbac-report.md)).
- **Phase 6C — Patient Assignment Authorization & Per-User Chat Ownership (Completed):** Alembic migration `0005_patient_access_and_chat` adding `doctor_patient_assignments` (partial unique index on active rows, soft-revocation history) and clinician-owned `patient_chat_sessions`/`patient_chat_messages` (`owner_user_id`, `is_legacy`, composite `(session_id, subject_id, owner_user_id)` FK), preserving all 9 pre-Phase-6C legacy chat sessions unassigned and unreachable by normal clinicians; centralized `require_patient_access` / `require_patient_generation_access` / `require_patient_chat_access` across all 22 patient-specific routes; SQL-scoped `GET /api/v1/patients` directory filtering; admin assignment lifecycle APIs (`/api/v1/admin/assignments*`); strict `extra="forbid"` anti-smuggling request schemas; verified with `95/95` Pytest + `23/23` Jest + live PostgreSQL isolation smoke verification ([`docs/phase-6c-patient-access-report.md`](docs/phase-6c-patient-access-report.md)).
- **Phase 6D — Frontend Clinician Authentication & Secure Session Integration (Completed):** Upgraded `/api/v1/auth/*` to issue `HttpOnly` `SameSite=Lax` refresh cookies (`Path=/api/v1/auth`, `Secure` in production) with double-submit `clara_csrf_token` + `X-CSRF-Token` validation, `Origin`/`Referer` verification, and credentialed explicit-origin CORS (never exposing refresh tokens to JavaScript); built centralized Next.js authentication (`AuthProvider`, `ProtectedRoute` with open-redirect defense, `/login`, single-flight refresh & single-retry in `frontend/lib/api/client.ts` with zero `localStorage`/`sessionStorage` token persistence), role-aware `AppShell` navigation, `/admin` console, `/security` read-only overview, revoked-assignment handling, and user-switch state isolation; verified with `98/98` Pytest + `30/30` Jest + `tsc` + `eslint` + Next.js production build + live PostgreSQL cookie/CSRF smoke test ([`docs/phase-6d-frontend-auth-report.md`](docs/phase-6d-frontend-auth-report.md)).
- **Phase 6E — Tamper-Evident Audit Logging & Security Hardening (Completed):** Alembic migration `0006_audit_and_rate_limits` adding append-only SHA-256 hash-chained `audit_logs` (with PostgreSQL trigger `trg_audit_logs_immutable` blocking `UPDATE`/`DELETE`, `pg_advisory_xact_lock` concurrency ordering, strict secret/clinical sanitization, and fail-closed critical audit persistence) plus shared PostgreSQL-backed `rate_limit_buckets`; read-only `/api/v1/security/audit-logs` and `/api/v1/security/audit-logs/verify` APIs and read-only audit/verification UI in `/security`; identity-aware shared fixed-window rate limiting (`429` + `Retry-After` + `X-RateLimit-*`) across login, refresh, password change, admin writes, clinical AI/chat, and retrieval; defensive HTTP security headers + `X-Request-ID` correlation + conditional production-only HTTPS HSTS + `Cache-Control: no-store` (`backend/core/middleware.py` & `frontend/next.config.ts`); verified with `107/107` Pytest + `33/33` Jest + `tsc` + `eslint` + Next.js production build + live PostgreSQL trigger/chain/rate-limit smoke test ([`docs/phase-6e-security-audit-report.md`](docs/phase-6e-security-audit-report.md)). Research prototype; not independently security-certified or clinically validated.
- **Phase 6F — Final End-to-End Verification, Regression Testing & Project Finalization (Completed):** Read-only cross-phase project audit across all `50` backend routes, `39/39` matched frontend API calls, `30` live PostgreSQL 16 tables (`1,091,288` clinical rows across `22` tables matching `22/22` Parquet files, `100` patients, `38,883` embeddings with `0` duplicates, `9` preserved legacy chat sessions, intact SHA-256 audit chain), local Ollama + `pgvector` HNSW latency benchmarking, `0`-vulnerability `npm audit`, `pip check`, `compileall`, secret/clinical-data Git exclusion scan (`203` tracked files, `0` violations), full regression verification (`107/107` Pytest, `33/33` Jest, `tsc`, `eslint`, Next.js production build), database backup/restore documentation, [`docs/phase-6f-final-verification-report.md`](docs/phase-6f-final-verification-report.md), and [`docs/CLARA_FINAL_PROJECT_REPORT.md`](docs/CLARA_FINAL_PROJECT_REPORT.md). Final planned phase; research prototype only.

---

## Privacy Requirements

CLARA is designed around strict clinical data governance:

1. **Comply with the MIMIC Data-Use Agreement (DUA):** All contributors must read and follow the applicable MIMIC-IV licensing and data-use terms.
2. **Keep raw clinical data local and outside Git:** Raw MIMIC-IV files must never be committed to GitHub or stored in tracked directories.
3. **Never expose raw clinical records to coding agents or external AI APIs:** Do not transmit MIMIC records to third-party APIs unless explicitly verified as permitted by the applicable data-use agreement and verified data-handling requirements.
4. **Default to local inference:** Use local LLM inference (Ollama or equivalent local runtime) and local embeddings (Sentence Transformers).
5. **No patient-level output in logs or reports:** Audit scripts, logs, and debugging reports must never print actual patient records, clinical values, or free-text notes.
6. **Never commit secrets:** Keep credentials in a local `.env` file modeled after [`.env.example`](.env.example).
