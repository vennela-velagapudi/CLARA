# CLARA — Phase 3B Clinical Intelligence Layer Report

> **Privacy & Honesty Notice:** This report contains architectural documentation, aggregate validation counts, and live smoke-test metadata only. Zero patient-level clinical records, patient values, raw clinician questions, or credentials appear in this document.

---

## 1. Scope & Implemented vs. Planned Capabilities

| Capability | Status | Implementation Module(s) |
| :--- | :--- | :--- |
| **Complete Longitudinal Clinical Handoff Summary** | **Implemented & Verified** | `backend/services/handoff_service.py`, `GET /api/v1/patients/{subject_id}/handoff-summary` |
| **Laboratory Trend Analysis (History, Recent, Catalog, Per-Item Trend)** | **Implemented & Verified** | `backend/retrieval/lab_repository.py`, `backend/services/lab_trends_service.py`, `/labs/history`, `/labs/recent`, `/labs/trends`, `/labs/trends/{itemid}` |
| **Grounded Clinician Q&A over Structured Evidence** | **Implemented & Verified** | `backend/services/qa_service.py`, `POST /api/v1/patients/{subject_id}/ask` |
| **Record-Level Traceable Provenance (`EvidenceItem`)** | **Implemented & Verified** | `backend/schemas/intelligence.py` (distinguishes DB facts, LLM summaries, derived observations, missing info) |
| **Insufficient-Evidence Guard & Deterministic Fallback** | **Implemented & Verified** | `backend/services/qa_service.py`, `backend/services/handoff_service.py` |
| **Clinical-Note RAG & `pgvector` Semantic Search** | **Planned (Not Implemented)** | Deferred — MIMIC-IV Demo 2.2 has no `note/` module and local Windows PG 16 lacks `pgvector` |
| **Next.js / React Doctor Frontend** | **Planned (Not Started)** | Deferred to Phase 4 |
| **Production OIDC / JWT Doctor RBAC** | **Planned (Foundation Only)** | Optional Bearer / `X-API-Key` foundation exists in `backend/core/security.py` |

---

## 2. New Phase 3B API Endpoints

All Phase 3A endpoints (`/health`, `/api/v1/health/database`, `/api/v1/health/llm`, `/api/v1/patients`, `/{subject_id}`, `/admissions`, `/diagnoses`, `/labs`, `/medications`, `/procedures`, `/timeline`, `/icu-stays`, `/transfers`, `/services`, `/microbiology`, `/summary-preview`) remain preserved without breaking changes.

| Method & Endpoint | Key Parameters | Purpose |
| :--- | :--- | :--- |
| `GET /api/v1/patients/{subject_id}/handoff-summary` | `use_llm` (`true`/`false`) | 9-section longitudinal physician handoff summary with historical-medication disclaimer, derived lab trends, missing-domain reporting, and `EvidenceItem` provenance |
| `GET /api/v1/patients/{subject_id}/labs/history` | `start_time`, `end_time`, `itemid`, `hadm_id`, `abnormal_only`, `ascending`, `limit`, `offset` | Date-range filtered, paginated patient-scoped lab history |
| `GET /api/v1/patients/{subject_id}/labs/recent` | `hadm_id`, `limit`, `offset` | Most recent measurement per distinct `itemid` |
| `GET /api/v1/patients/{subject_id}/labs/trends` | `start_time`, `end_time`, `hadm_id`, `limit`, `offset` | Patient-specific catalog of available lab tests with counts & latest values |
| `GET /api/v1/patients/{subject_id}/labs/trends/{itemid}` | `start_time`, `end_time`, `hadm_id`, `limit`, `offset` | Chronological trend series preserving missing numeric values, duplicate timestamps, source flags, source reference ranges, and unit-safe delta computation |
| `POST /api/v1/patients/{subject_id}/ask` | JSON body: `question` (`3..500` chars), optional `hadm_id`, `use_llm` | Grounded clinician Q&A with deterministic domain routing, bounded parameterized SQL retrieval, local Ollama synthesis, reference verification, and deterministic fallback |

---

## 3. Retrieval, Grounding & Local LLM Workflow

### Clinical Handoff Workflow
1. Validate `subject_id` exists in `patients` (`404` if missing; `422` if `<= 0`).
2. Retrieve strictly patient-scoped records across demographics, admissions, ICD diagnoses, historical prescriptions, recent labs + derived unit-safe lab deltas, ICD + ICU procedures, ICU stays, transfers, and service handoffs.
3. Build `list[EvidenceItem]` with `source_table`, `source_record_id`, `source_reference`, `subject_id`, `hadm_id`, `stay_id`, `event_time`, `description`, `value`, `unit`, and `evidence_kind="database_fact"`.
4. Attach `HISTORICAL_MEDICATION_DISCLAIMER` explicitly stating prescription rows are historical encounter orders and must not be treated as active medications.
5. If a patient has zero clinical events beyond demographics, return the deterministic summary directly to prevent LLM fabrication.
6. Otherwise invoke local Ollama (`llama3.2:latest`, `format=HandoffSummaryContent.model_json_schema()`, `temperature=0.0`, `num_ctx=4096`, `num_predict=1024`), strip any unverified `cited_references`, ensure missingness/no-`note/` notices are preserved, and fall back deterministically on timeout, disconnect, or validation failure.

### Clinician Q&A Workflow
1. Validate `subject_id` and `ClinicianQuestionRequest` (`3..500` chars).
2. Run deterministic `route_question(question)` (the LLM **never** writes or executes SQL):
   - Strips matched unsupported clinical-note phrases (`discharge summary`, `radiology`, `progress note`, `allergies`, etc.) before matching structured domain keywords.
   - If the question targets only unsupported notes/absent domains or matches no clinical domain, immediately returns `answer_status="insufficient_evidence"` (`generation_mode="insufficient_evidence_guard"`, zero fabricated references).
3. Execute bounded (`<= 12` records/domain) parameterized SQLAlchemy queries strictly scoped to `subject_id` (and optional `hadm_id`).
4. If zero records exist for the routed domain(s), return `answer_status="insufficient_evidence"`.
5. Otherwise invoke local Ollama (`LLMQuestionAnswerPayload` JSON schema), filter `cited_references` strictly against retrieved `EvidenceItem.source_reference` values, and fall back deterministically if Ollama is unavailable, times out, or produces invalid/truncated JSON.

### Lab Trend Safety Guarantees
- Never invents clinical thresholds: `derived_range_status` is derived **only** from source `ref_range_lower` / `ref_range_upper` and strictly separated from `source_abnormal_flag`.
- Preserves NULL `valuenum` (`is_missing_numeric=true`, never zero-filled), missing units (`unit_consistency="missing_units"`), mixed units (`unit_consistency="mixed_units"`, suppressing unsafe deltas), and duplicate timestamps (`has_duplicate_charttime=true`, never silently dropped).

---

## 4. Verification & Test Results

### Automated Pytest Suite (Zero Regression)
- **Syntax check:** `.venv\Scripts\python.exe -m compileall -q backend alembic scripts tests` -> Passed (exit code `0`)
- **Full Pytest run:** `.venv\Scripts\python.exe -m pytest tests/ -v` -> **`37 passed`** (0 failures):
  - `tests/test_data_cleaning.py` (Phase 1): **8 / 8 passed**
  - `tests/test_database.py` (Phase 2): **10 / 10 passed**
  - `tests/test_api_and_llm.py` (Phase 3A): **11 / 11 passed**
  - `tests/test_phase3b_intelligence.py` (Phase 3B synthetic fixtures): **8 / 8 passed** (handoff LLM + ref stripping, empty patient history, missing domains, timeout/invalid JSON fallback, lab trend ordering/duplicates/date ranges/recent labs, missing units/ref ranges/mixed units, Q&A grounding + fallback, unsupported questions -> `insufficient_evidence`, patient isolation, SQL injection resistance, input validation)

### Live PostgreSQL (`127.0.0.1:5433`) & Local Ollama (`127.0.0.1:11434`) Smoke Tests
- **PostgreSQL 16.16 (`clara_db`):** Connected; `22 / 22` clinical tables accessible; `pgvector` honestly reported as `False` (`_float8`).
- **Ollama `0.40.18` (`llama3.2:latest` + `nomic-embed-text:latest`):** Healthy & reachable locally; `ALLOW_EXTERNAL_LLM=false`.
- **Lab Trend live smoke (`GET /labs/trends/{itemid}` & `/labs/recent`):** Verified on live demo patient (`itemid=50902`, `21` numeric measurements, `derived_trend_direction="decreased"`, `109` distinct recent lab tests).
- **Handoff Summary live smoke (`GET /handoff-summary`):** Succeeded via `generation_mode="ollama_local"`, `model_used="llama3.2:latest"`, `fallback_reason=None`, `10` verified cited references grounded against `48` PostgreSQL `EvidenceItem`s (`43.85s`).
- **Clinician Q&A live smoke (`POST /ask`):**
  - Supported admissions/diagnoses question: Verified both live `ollama_local` synthesis (`5.82s`, `12` verified cited refs / `16` DB evidence items) and clean automatic `deterministic_fallback` (`status="supported"`, `8` direct DB facts, `12` cited refs / `16` evidence items) when 3.2B JSON output exceeded the 1,024-token generation bound.
  - Unsupported radiology/discharge-summary question: Returned immediately via `generation_mode="insufficient_evidence_guard"`, `answer_status="insufficient_evidence"`, `cited_references=[]`.

---

## 5. Dataset Limitations, Known Issues & Future Improvements

1. **MIMIC-IV Clinical Database Demo 2.2 only:** 100 patients, 22 structured tables, shifted calendar years, and **no `note/` module** (no discharge summaries, progress notes, or radiology reports).
2. **`pgvector` unavailable on native Windows PostgreSQL 16.16:** `clinical_embeddings.embedding` remains a `DOUBLE PRECISION[]` placeholder (`0` rows); vector similarity search is deferred.
3. **3.2B local model JSON verbosity:** On large multi-domain prompts, `llama3.2:latest` can occasionally hit the `num_predict=1024` token cap and emit truncated JSON. CLARA's strict Pydantic validator catches this reliably and serves the verified deterministic summary instead; future phases can expose configurable `OLLAMA_NUM_PREDICT` or switch `.env` to `llama3:latest` (8B, already installed locally).
4. **Query routing scope:** Phase 3B uses deterministic regex-based clinical domain routing for predictability and safety; future phases can add optional lab-name entity lookup against `d_labitems` for single-analyte Q&A queries (e.g., filtering specifically to Creatinine or Hemoglobin inside `/ask`).
5. **Doctor Authentication:** Optional constant-time Bearer / `X-API-Key` foundation is implemented (`API_AUTH_ENABLED`); production clinician OIDC/JWT + RBAC remains planned for future phases.
