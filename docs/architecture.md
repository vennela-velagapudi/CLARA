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

### 3.1 Frontend
- **Framework:** Next.js 16 with React 19 and TypeScript.
- **Styling & Icons:** Tailwind CSS v4 and Lucide React.
- **Visualization:** Recharts for longitudinal lab/vital trends and admission timelines.
- **Testing:** Jest.
- **Design Principle:** Display provenance/source citations alongside every AI-assisted summary and clearly indicate when clinical fields are missing or when the system is operating in deterministic fallback mode.

### 3.2 Backend & API
- **Framework:** FastAPI with Pydantic request/response schemas and SQLAlchemy ORM/Core.
- **Patient-Scoping Enforcement:** Every clinical endpoint and retrieval call requires an explicit `subject_id` (and optional `hadm_id`), enforced at the database query predicate level—never solely in application post-filtering.
- **Testing:** Pytest.

### 3.3 Data Storage (`PostgreSQL` + `pgvector`)
- **Relational Integrity:** Maintain foreign-key and logical linkages on `subject_id` and `hadm_id` based strictly on the audited schema of the downloaded MIMIC-IV version.
- **Preservation of Missingness:** Keep `NULL` values intact rather than imputing synthetic defaults; distinguish "not recorded / missing" from "negative / normal".
- **Vector Storage:** Use `pgvector` for embeddings of verified unstructured clinical text tables (if present in the downloaded dataset version), always storing `subject_id`, `hadm_id`, source table, and source record identifier as metadata columns for pre-filtered patient-scoped search.

### 3.4 Data Engineering Pipeline
- **Tools:** Pandas, NumPy, PyArrow, and standalone Python validation scripts.
- **Schema-First Rule:** Preprocessing scripts may only be written after reviewing the metadata-only audit generated by `scripts/inspect_dataset.py`. Table and column names must never be assumed from generic Kaggle examples.

### 3.5 AI, Hybrid Retrieval & Grounding
- **Hybrid Retrieval:**
  - **SQL path:** Exact retrieval for structured entities (admissions, demographics, ICD diagnoses, procedures, lab results, medications, ICU stays, transfers, vitals, timestamps).
  - **Vector path:** Sentence Transformers embeddings + `pgvector` similarity search for unstructured clinical narratives (when available in the audited dataset).
- **Evidence Grounding & Citations:**
  - The local LLM (via Ollama) receives only the retrieved, patient-scoped evidence bundle.
  - Every clinical claim in the output must reference specific retrieved source identifiers (e.g., table name, admission `hadm_id`, timestamp, or record reference).
  - Unsupported assertions or fabricated clinical facts are strictly disallowed.
- **Deterministic Fallback:**
  - When Ollama is unavailable, times out, or fails validation, CLARA returns a deterministic, template-structured clinical summary built directly from the verified SQL/vector evidence with full citations and an explicit notice that LLM synthesis was bypassed.

---

## 4. Security & Privacy Boundaries

| Boundary | Enforcement |
| :--- | :--- |
| **Git Repository** | Protected by `.gitignore` (`data/*`, `!data/README.md`, `*.csv`, `*.csv.gz`, `*.parquet`, `*.db`, `.env`). Raw MIMIC-IV data stays in an external local folder. |
| **External AI APIs** | Disabled by default (`ALLOW_EXTERNAL_LLM=false`). Permitted only after explicit verification against the applicable MIMIC data-use agreement. |
| **Logging & Telemetry** | `LOG_CLINICAL_CONTENT=false`. Never print patient records, clinical text, or row values in logs, exceptions, or audit reports. |
| **Coding Agents** | Raw clinical records must never be read into or shared with coding agents; agents work exclusively from schemas, code, and metadata-only inventories. |
