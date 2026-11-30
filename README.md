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

#### 3. Phase 2 — Local PostgreSQL Setup, Migrations, Ingestion & Validation

**Option A — Native Windows PostgreSQL 16 (via `winget`):**
```powershell
winget install --id PostgreSQL.PostgreSQL.16 --exact --source winget
```
> *Note on `pgvector`:* Default native Windows PostgreSQL 16 installers do not bundle `pgvector`. CLARA's Alembic migration detects `pgvector` availability automatically: when absent, `clinical_embeddings` uses a compatible `DOUBLE PRECISION[]` placeholder column and remains ready for native `vector(384)` upgrade once `pgvector` is installed (via Windows `pgvector` binaries, WSL2 `postgresql-16-pgvector`, or Docker `pgvector/pgvector:pg16`).

**Option B — Reproducible Docker PostgreSQL 16 + `pgvector` (if Docker is installed):**
```powershell
docker compose up -d postgres
```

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
#   GET  http://127.0.0.1:8000/api/v1/health/database
#   GET  http://127.0.0.1:8000/api/v1/health/llm
#   GET  http://127.0.0.1:8000/api/v1/patients
#   GET  http://127.0.0.1:8000/api/v1/patients/{subject_id}/handoff-summary
#   GET  http://127.0.0.1:8000/api/v1/patients/{subject_id}/labs/trends
#   GET  http://127.0.0.1:8000/api/v1/patients/{subject_id}/labs/trends/{itemid}
#   GET  http://127.0.0.1:8000/api/v1/patients/{subject_id}/labs/recent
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

---

## Development Phases

- **Phase 0 — Repository & Dataset Audit (Completed):** Independent repository setup, permanent rules (`AGENTS.md`), `.gitignore` protections, architecture/dataset documentation, and metadata-only dataset audit (`scripts/inspect_dataset.py`).
- **Phase 1 — MIMIC-IV Demo 2.2 Data Cleaning & Validation (Completed):** Verified source-to-target schema mapping (22 selected tables, 10 excluded), modular cleaning pipeline (`scripts/data_cleaning/`), Parquet exports under local `data/processed/`, referential integrity verification (43/43 checks), clinical code string preservation, missingness preservation, automated Pytest suite, and [`docs/data-cleaning-report.md`](docs/data-cleaning-report.md).
- **Phase 2 — PostgreSQL Database Integration (Completed):** Normalized 22-table clinical/dictionary schema + future-ready `clinical_embeddings` table (`backend/db/`), Alembic migrations (`alembic/`), transactional idempotent Parquet ingestion (`scripts/database/`), composite indexes, honest `pgvector` status detection, 10-check Pytest suite (`tests/test_database.py`), and [`docs/database-validation-report.md`](docs/database-validation-report.md).
- **Phase 3A — Backend Foundation, API Development & Local LLM Integration (Completed):** Modular FastAPI backend (`backend/`), strictly patient-scoped SQL retrieval across all 10 clinical domains, paginated v1 endpoints + unified chronological timeline, local-only Ollama client (`llama3.2:latest`) with structured JSON validation and deterministic fallback, replaceable local embedding interface (`nomic-embed-text:latest`), and automated API/LLM Pytest suite (`tests/test_api_and_llm.py`).
- **Phase 3B — Clinical Intelligence Layer (Completed):** Complete 9-section longitudinal physician handoff summary (`/handoff-summary`), chronological lab trend analysis (`/labs/history`, `/labs/recent`, `/labs/trends`, `/labs/trends/{itemid}`), grounded clinician Q&A over structured evidence (`POST /ask`) with deterministic query routing and `insufficient_evidence` safeguards, traceable `EvidenceItem` provenance, synthetic & live test suite (`tests/test_phase3b_intelligence.py`), and [`docs/phase-3b-clinical-intelligence-report.md`](docs/phase-3b-clinical-intelligence-report.md).
- **Phase 3C — Doctor-Facing Frontend Development (Completed):** Responsive Next.js 16 + React 19 + TypeScript + Tailwind CSS v4 clinical web application under [`frontend/`](frontend/) featuring Dashboard, Patient Directory, Patient Profile, Clinical Timeline, Recharts Laboratory Trends (with mixed-unit and missing-numeric guards), Longitudinal Handoff Summary, Clinician Q&A Assistant with expandable DB evidence provenance, Jest test suite (`frontend/__tests__/`), and [`docs/phase-3c-frontend-report.md`](docs/phase-3c-frontend-report.md).
- **Phase 3D — Patient-Specific Persistent Chatbot (Completed):** Dedicated **"Ask CLARA about this Patient"** chatbot embedded inside every patient's summary/profile page (`/patients/[subject_id]`), backed by independent per-patient PostgreSQL sessions (`patient_chat_sessions` & `patient_chat_messages`, Alembic migration `0002_patient_chat_tables` with composite `(session_id, subject_id)` FK isolation), conversation-aware follow-up context scoped strictly to the active patient, `/api/v1/patients/{subject_id}/chat*` endpoints, automated isolation tests (`tests/test_phase3d_patient_chat.py`, `frontend/__tests__/patient-chatbot.test.tsx`), and [`docs/phase-3d-patient-chatbot-report.md`](docs/phase-3d-patient-chatbot-report.md).
- **Phase 4 — Future Hardening & Optional Extensions (Planned):** Production clinician authentication/RBAC, automated end-to-end browser verification, and optional authorized MIMIC-IV clinical-note/`pgvector` RAG integration when full dataset access is provisioned.

---

## Privacy Requirements

CLARA is designed around strict clinical data governance:

1. **Comply with the MIMIC Data-Use Agreement (DUA):** All contributors must read and follow the applicable MIMIC-IV licensing and data-use terms.
2. **Keep raw clinical data local and outside Git:** Raw MIMIC-IV files must never be committed to GitHub or stored in tracked directories.
3. **Never expose raw clinical records to coding agents or external AI APIs:** Do not transmit MIMIC records to third-party APIs unless explicitly verified as permitted by the applicable data-use agreement and verified data-handling requirements.
4. **Default to local inference:** Use local LLM inference (Ollama or equivalent local runtime) and local embeddings (Sentence Transformers).
5. **No patient-level output in logs or reports:** Audit scripts, logs, and debugging reports must never print actual patient records, clinical values, or free-text notes.
6. **Never commit secrets:** Keep credentials in a local `.env` file modeled after [`.env.example`](.env.example).
