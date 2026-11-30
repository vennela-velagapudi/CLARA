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

CLARA uses an actual **MIMIC-IV** dataset downloaded separately from Kaggle/PhysioNet and stored **outside this Git repository**.

- **Zero raw data in Git:** No MIMIC-IV files are included in this repository, and `.gitignore` blocks `data/*` (except `data/README.md`) as well as tabular/compressed clinical file formats.
- **Schema-first verification:** CLARA never assumes Kaggle table names or column names. Before any preprocessing or database ingestion, the local dataset must be audited using [`scripts/inspect_dataset.py`](scripts/inspect_dataset.py).
- **Dataset documentation:** See [`docs/dataset-documentation.md`](docs/dataset-documentation.md) and [`data/README.md`](data/README.md).

### Running the Phase 0 Metadata-Only Dataset Audit

```powershell
python scripts/inspect_dataset.py "C:\path\to\mimic-iv-directory" --output-dir data/audit
```

This script generates local metadata-only inventory reports (`dataset_inventory.json` and `dataset_inventory.md`) containing file sizes, extensions, column headers, inferred types, row counts, missing-value counts, and duplicate counts—without printing or storing any patient records or clinical text.

---

## Development Phases

- **Phase 0 — Repository & Dataset Audit (Current):** Repository setup, permanent rules (`AGENTS.md`), `.gitignore` protections, architecture/dataset documentation, and metadata-only dataset inspection script (`scripts/inspect_dataset.py`). No cleaning, ingestion, or application code yet.
- **Phase 1 — Schema Validation & Data Engineering:** Verified schema mapping from the Phase 0 inventory, PostgreSQL + `pgvector` schema design preserving `subject_id`/`hadm_id` relationships and missingness, validation scripts, and reproducible ETL pipelines.
- **Phase 2 — Backend & Hybrid Retrieval Engine:** FastAPI services, SQLAlchemy models, patient-scoped SQL retrieval, Sentence Transformers indexing (where unstructured text exists), hybrid retrieval, Ollama integration with citations, and deterministic fallback.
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
