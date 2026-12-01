# CLARA — Phase 4B Clinical Embedding Generation & Storage Report

**Phase:** 4B — Local Clinical Embedding Generation & `pgvector` Storage  
**Dataset:** MIMIC-IV Clinical Database Demo 2.2 (100 patients, 22 structured SQL tables; **no `note/` module**)  
**Local Embedding Model:** Ollama `nomic-embed-text:latest` (`768` dimensions, local-only `127.0.0.1:11434`)  
**Vector Store:** Docker PostgreSQL `16.16` + `pgvector 0.8.7` (`clara_db`, `clinical_embeddings.embedding` as `vector(768)` + HNSW cosine index)  
**Privacy Notice:** Zero raw clinical records, patient clinical text, credentials, or embedding dumps appear in this report, logs, or Git history.

---

## 1. Implementation Architecture

- **Clinical Text Builders (`backend/retrieval/clinical_text_builder.py`):**
  - Deterministic, null-preserving text renderers across **10 structured clinical source tables** (`admissions`, `diagnoses_icd`, `drgcodes`, `prescriptions`, `procedures_icd`, `icustays`, `icu_procedureevents`, `microbiologyevents`, `services`, and per-`(subject_id, itemid)` longitudinal `labevents` summaries covering all `107,727` lab rows).
  - Every `ClinicalDocument` preserves `source_table`, `source_record_id`, `content_reference`, `subject_id`, `hadm_id` (explicitly preserving `NULL` unlinked rows), `stay_id` where applicable, event timestamps/dates, and original string clinical codes (`icd_code`, `drg_code`, `ndc`, `gsn`).
  - Never fabricates missing clinical values, never converts `NULL` into `0`, and frames prescriptions strictly as historical inpatient orders.
  - Explicitly discloses that MIMIC-IV Demo 2.2 has **no clinical `note/` module** (no discharge summaries, progress notes, or radiology reports are embedded).
- **Local Embedding Pipeline (`backend/retrieval/embedding_pipeline.py` & `backend/retrieval/embeddings.py`):**
  - Enforces local-only host guard in `OllamaEmbeddingProvider` (blocks non-local URLs when `ALLOW_EXTERNAL_LLM=false`).
  - Validates exact `768` dimensions and finite float values (`math.isfinite`) before every database write (`EmbeddingValidationError`).
  - Processes records in configurable batches (`batch_size=64`), retries transient local Ollama failures with exponential backoff (`max_retries=3`), commits per batch for resumability after interruption, and performs idempotent upserts on `uq_clinical_embeddings_source_model (source_table, source_record_id, embedding_model)`.
  - Emits privacy-safe structured logs containing ONLY table names, batch offsets, counts, elapsed durations, and exception classes (never clinical text).
  - Provides `get_embedding_coverage()` (exposed via CLI `--status-only` and `GET /api/v1/health/embeddings`) and strictly patient-scoped `search_patient_embeddings(subject_id=...)` (`WHERE subject_id == subject_id`).
- **CLI Runner (`scripts/embeddings/generate_embeddings.py`):** Supports `--sample-patients N`, `--subject-ids`, `--tables`, `--limit-per-table`, `--batch-size`, `--max-retries`, `--force`, and `--status-only`.

---

## 2. Sample Validation & Full Dataset Indexing Results

### Small-Sample Validation (`--sample-patients 2`)
- **Pass 1:** `513 / 513` embeddings generated and stored across all 10 clinical tables (`0` failures, `56.61s` including cold model load).
- **Pass 2 (Live Idempotency Check):** `513 / 513` existing records skipped (`0` duplicates, `0` newly embedded, `0` failures, `0.11s`).

### Complete Dataset Execution (`--batch-size 64 --max-retries 3`)
- **Resumed automatically past the `513` sample embeddings:**
  - `extracted = 38,883`, `skipped = 513`, `embedded = 38,370`, **`failed = 0`**, `elapsed = 1,345.86s` (~`22.4` min, average `~28.5 texts/s`).

### Final Coverage by Source Table (`GET /api/v1/health/embeddings`)

| Source Table | Embedded | Eligible | Coverage | Distinct Patients |
| :--- | ---: | ---: | ---: | ---: |
| `admissions` | `275` | `275` | `100.00%` | `100` |
| `diagnoses_icd` | `4,506` | `4,506` | `100.00%` | `100` |
| `drgcodes` | `454` | `454` | `100.00%` | `100` |
| `prescriptions` | `18,087` | `18,087` | `100.00%` | `100` |
| `procedures_icd` | `722` | `722` | `100.00%` | `92` |
| `icustays` | `140` | `140` | `100.00%` | `100` |
| `icu_procedureevents` | `1,468` | `1,468` | `100.00%` | `100` |
| `microbiologyevents` | `2,899` | `2,899` | `100.00%` | `97` |
| `services` | `319` | `319` | `100.00%` | `100` |
| `labevents` *(longitudinal item summaries covering all `107,727` lab rows)* | `10,013` | `10,013` | `100.00%` | `100` |
| **Total** | **`38,883`** | **`38,883`** | **`100.00%`** | **`100`** |

- **Excluded Tables (Intentional):** 4 dictionary tables (`200,668` rows, no `subject_id`, already joined), high-frequency ICU numeric streams (`icu_chartevents`, `icu_inputevents`, `icu_outputevents`), redundant medication admin logs (`emar`, `pharmacy`), and compact SQL lookup tables (`patients`, `transfers`, `omr`).
- **Measured PostgreSQL Storage Footprint (`clinical_embeddings`):** `24 MB` main relation + `160 MB` indexes (including HNSW cosine index) + `154 MB` TOAST vector storage = **`338 MB` total** (`38,883` non-NULL `vector(768)` rows).
- **Live Patient-Scoped Vector Search Check:** Top-5 cosine query via `search_patient_embeddings(subject_id=...)` returned `5` same-patient hits in **`25.7 ms`** (`all_same_subject=True`).

---

## 3. Verification & Regression Test Results

| Suite | Command | Observed Outcome |
| :--- | :--- | :--- |
| **Backend Pytest Suite** | `.venv\Scripts\python.exe -m pytest tests/ -v` | **52/52 passed** (`17.02s`) — includes 4 new suites in [`tests/test_phase4b_embeddings.py`](../tests/test_phase4b_embeddings.py) (10-table text/null/code tests, dimension & external-URL guards, retry/resumability/idempotency/privacy-logging tests, live pgvector patient-isolation search) + all Phase 1–4A tests |
| **Frontend TypeScript** | `npm --prefix frontend run typecheck` | **Passed** (`0` errors) |
| **Frontend ESLint** | `npm --prefix frontend run lint` | **Passed** (`0` errors, `0` warnings) |
| **Frontend Jest Suite** | `npm --prefix frontend run test:ci` | **8/8 suites, 23/23 tests passed** (`22.19s`) |
| **Live Coverage Endpoint** | `GET http://127.0.0.1:8000/api/v1/health/embeddings` | **HTTP `200`** (`38,883/38,883`, `100.0%`, `100` patients, `notes_module_available=False`) |
