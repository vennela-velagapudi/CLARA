# AGENTS.md — Permanent Project Rules for CLARA

## Project Identity

- **Name:** CLARA (Clinical Longitudinal Analysis and Retrieval Assistant)
- **Repository:** https://github.com/vennela-velagapudi/CLARA
- **Purpose:** Help doctors understand longitudinal patient histories and retrieve relevant clinical information when doctors change (handoffs, transitions of care, and longitudinal clinical review).

---

## Technology Architecture

### Frontend
- Next.js 16
- React 19
- TypeScript
- Tailwind CSS v4
- Recharts
- Lucide React

### Backend
- Python
- FastAPI for data and AI services
- PostgreSQL
- pgvector
- SQLAlchemy
- Pydantic

### Data Engineering
- Pandas
- NumPy
- PyArrow
- Python validation scripts

### AI and Retrieval
- Local LLM inference through Ollama or another suitable local runtime (default).
- Sentence Transformers for embeddings.
- Hybrid SQL and vector retrieval.
- External LLM APIs only when permitted by dataset agreements and verified data-handling requirements.

### Testing
- Pytest (backend and data engineering)
- Jest (frontend)

---

## Architecture Rules

All contributors and coding agents MUST permanently follow these rules:

1. **MIMIC-IV is the primary clinical dataset.**
2. **Inspect the actual downloaded version and schema before preprocessing.**
3. **Never assume Kaggle table names or column names.** Verify everything against the actual local dataset metadata inventory first.
4. **Keep raw data outside the Git repository.** Never copy raw MIMIC-IV files into the repository or commit them.
5. **Never expose raw clinical records to coding agents or external LLMs.**
6. **Preserve `subject_id` and `hadm_id` relationships** across all ingestion, normalization, retrieval, and analytics layers.
7. **Preserve missing clinical information.** Do not silently impute or drop clinically meaningful missingness; represent absence explicitly.
8. **Do not fabricate medical records** or synthetic clinical facts presented as patient data.
9. **Use SQL for structured clinical retrieval** (demographics, admissions, labs, vitals, diagnoses, prescriptions, timelines, aggregations).
10. **Use embeddings for appropriate unstructured clinical text** (e.g., clinical notes when present in the verified dataset).
11. **Use patient-scoped retrieval.** Every clinical query must be strictly scoped to the target patient (`subject_id`, and `hadm_id` when applicable) to prevent cross-patient leakage.
12. **Every LLM-generated clinical answer must be grounded in retrieved evidence.**
13. **Include source references in answers** (table/document identifiers, admission/event references, timestamps where available).
14. **Use a deterministic fallback when the LLM is unavailable** so clinicians still receive structured, verifiable, evidence-backed summaries.
15. **Never commit API keys, passwords, or raw data.**
16. **Never claim tests passed without executing them.** Report actual commands run and observed outcomes accurately.
17. **Do not overwrite existing working implementations unnecessarily.**

---

## Privacy and Compliance Requirements

- **MIMIC Data-Use Agreement (DUA):** Read and comply with the applicable MIMIC-IV / PhysioNet data-use agreement and dataset licensing terms at all times.
- **No unauthorized third-party transmission:** Do not send actual MIMIC records to third-party APIs or external AI services unless their use has been explicitly verified as permitted under the applicable agreement and data-handling controls.
- **Default to local inference:** Use local LLM inference (Ollama or an equivalent local runtime) and local embedding models (Sentence Transformers) by default.
- **Zero raw clinical data in logs or reports:** Do not print actual patient-level records, clinical values, free-text notes, or row samples in terminal logs, audit reports, error traces, or debugging output.
- **Metadata-only dataset audits:** Dataset inspection scripts must output structural metadata only (file names, extensions, sizes, column headers, inferred data types, row counts, missing-value counts, and aggregate duplicate counts).
