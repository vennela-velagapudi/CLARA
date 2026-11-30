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

### Running Phase 0 Audit & Phase 1 Cleaning Locally

```powershell
# 1. Create local virtual environment and install Phase 1 dependencies
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Phase 0: Metadata-only dataset audit (outputs to gitignored data/audit/)
py scripts/inspect_dataset.py "<PATH_TO_MIMIC_IV_DEMO_2.2>" --output-dir data/audit

# 3. Phase 1: Reproducible cleaning pipeline (outputs Parquet to gitignored data/processed/)
.venv\Scripts\python.exe scripts\clean_dataset.py "<PATH_TO_MIMIC_IV_DEMO_2.2>"

# 4. Run Phase 1 automated validation tests
.venv\Scripts\python.exe -m pytest tests/test_data_cleaning.py -v
```

---

## Development Phases

- **Phase 0 — Repository & Dataset Audit (Completed):** Independent repository setup, permanent rules (`AGENTS.md`), `.gitignore` protections, architecture/dataset documentation, and metadata-only dataset audit (`scripts/inspect_dataset.py`).
- **Phase 1 — MIMIC-IV Demo 2.2 Data Cleaning & Validation (Completed):** Verified source-to-target schema mapping (22 selected tables, 10 excluded), modular cleaning pipeline (`scripts/data_cleaning/`), Parquet exports under local `data/processed/`, referential integrity verification (43/43 checks), clinical code string preservation, missingness preservation, automated Pytest suite, and [`docs/data-cleaning-report.md`](docs/data-cleaning-report.md).
- **Phase 2 — Database Ingestion, Backend & Retrieval Engine (Next):** PostgreSQL + `pgvector` schema and ingestion, FastAPI services, patient-scoped SQL retrieval, local Ollama integration with citations, deterministic fallback, and extensibility for future authorized clinical-note embeddings.
- **Phase 3 — Clinical Frontend Interface:** Next.js 16 + React 19 clinician UI with longitudinal timelines, Recharts trend visualizations, patient-scoped Q&A with source citations, and handoff brief views.
- **Phase 4 — Verification, Testing & Hardening:** Comprehensive Pytest and Jest suites, grounding/citation audits, fallback reliability tests, and privacy compliance checks.

---

## Privacy Requirements

CLARA is designed around strict clinical data governance:

1. **Comply with the MIMIC Data-Use Agreement (DUA):** All contributors must read and follow the applicable MIMIC-IV licensing and data-use terms.
2. **Keep raw clinical data local and outside Git:** Raw MIMIC-IV files must never be committed to GitHub or stored in tracked directories.
3. **Never expose raw clinical records to coding agents or external AI APIs:** Do not transmit MIMIC records to third-party APIs unless explicitly verified as permitted by the applicable data-use agreement and verified data-handling requirements.
4. **Default to local inference:** Use local LLM inference (Ollama or equivalent local runtime) and local embeddings (Sentence Transformers).
5. **No patient-level output in logs or reports:** Audit scripts, logs, and debugging reports must never print actual patient records, clinical values, or free-text notes.
6. **Never commit secrets:** Keep credentials in a local `.env` file modeled after [`.env.example`](.env.example).
