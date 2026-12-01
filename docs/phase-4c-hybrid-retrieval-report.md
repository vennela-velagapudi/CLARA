# CLARA — Phase 4C Report: Hybrid SQL + Vector Retrieval Fusion

**Date:** 2026-12-01  
**Branch:** `main`  
**Database:** PostgreSQL `16.16` + `pgvector 0.8.7` (`pgvector/pgvector:pg16` on `127.0.0.1:5433`, `clara_db`)  
**Embeddings:** `38,883 / 38,883` (`100.00%`) 768-dim vectors across 10 structured MIMIC-IV Demo 2.2 domains (`nomic-embed-text:latest` via local Ollama)  
**Local LLM:** `llama3.2:latest` via local Ollama (`ALLOW_EXTERNAL_LLM=false`)

> **Privacy Notice:** This report contains architectural details, aggregate counts, verification outcomes, and latency timings only. Zero patient-level clinical records, diagnoses, medications, lab values, or generated clinical narratives appear in this document.

---

## 1. Executive Summary

Phase 4C completes CLARA's end-to-end **Hybrid SQL + pgvector Retrieval Fusion** pipeline strictly scoped to individual patients (`subject_id`, and optional `hadm_id`). Clinician questions routed through `/retrieve`, `/ask`, and `/chat` now intelligently combine authoritative parameterized SQL queries with patient-isolated `pgvector` HNSW cosine search, deduplicating overlapping records, preserving exact relational fields, enforcing context budgets, grounding local Ollama `llama3.2:latest` responses with strict citation verification, and degrading gracefully to SQL or deterministic fallback whenever vector search or local LLM inference is unavailable.

---

## 2. Architecture & Component Overview

```text
Clinician Question (subject_id, optional hadm_id, retrieval_mode="auto|sql|vector|hybrid")
   │
   ▼
1. Patient Existence Validation (404 if subject_id absent; 422 if subject_id <= 0)
   │
   ▼
2. Deterministic Query Router (`backend/retrieval/query_router.py`)
   ├── unsupported_clinical_notes / out_of_scope  ──► mode = "none" (insufficient_evidence_guard)
   ├── exact_factual / missing_data               ──► mode = "sql"  (SQL-only, zero embedding cost)
   └── diagnosis_medication / lab_trend /         ──► mode = "hybrid" (SQL + pgvector)
       timeline / broad_summary /
       historical_longitudinal /
       semantic_clinical_context
   │
   ├──► A. Parameterized SQL Leg (`ClinicalRepository` + `LabTrendRepository`)
   │       WHERE subject_id = :subject_id [AND hadm_id = :hadm_id]
   │
   └──► B. Patient-Scoped pgvector Leg (`OllamaEmbeddingProvider` + `search_patient_embeddings`)
           Local nomic-embed-text:latest (768 dims) -> WHERE subject_id = :subject_id
           ORDER BY embedding <=> :query_vec ASC (HNSW cosine index) -> threshold filter
   │
   ▼
3. Weighted Rank Fusion & Canonical Deduplication (`backend/retrieval/hybrid_retrieval.py`)
   - Deduplicate on `(source_table, source_record_id)`
   - Preserve exact SQL structured fields on overlap; upgrade `retrieval_method = "hybrid"`
   - Enforce `item.subject_id == subject_id` invariant
   │
   ▼
4. Bounded Evidence Context Builder (`backend/retrieval/evidence_context.py`)
   - Single-patient identity verification (`ValueError` on any foreign `subject_id`)
   - Enforce `HYBRID_MAX_FUSED_ITEMS` (24) & `HYBRID_MAX_CONTEXT_CHARS` (10,000)
   - Attach historical medication disclaimer & explicit missing-data / Demo 2.2 limitations
   │
   ▼
5. Grounded Local Ollama Synthesis (`llama3.2:latest`) OR Deterministic Fallback
   - Strict Pydantic JSON schema validation (`LLMQuestionAnswerPayload`)
   - Citation allowlist filtering (strips any reference absent from retrieved evidence)
```

### Files Added & Updated
- **New modules:**
  - `backend/schemas/retrieval.py` — Request/response schemas (`HybridRetrievalRequest`, `RankedEvidenceItem`, `RetrievalMetadata`, `RetrievalTiming`, `HybridRetrievalResponse`).
  - `backend/retrieval/query_router.py` — Deterministic 10-intent clinical query router with same-patient follow-up domain inheritance (never overriding unsupported-note guards).
  - `backend/retrieval/hybrid_retrieval.py` — Reusable `HybridRetrievalService` and `fuse_sql_and_vector_results()` with separate SQL/embed/search/fusion latency tracking and graceful vector-error degradation.
  - `backend/retrieval/evidence_context.py` — Reusable `build_evidence_context()` enforcing single-patient isolation, deduplication, context size/item caps, and clinical disclaimers.
  - `backend/api/v1/retrieval.py` — Exposes `POST /api/v1/patients/{subject_id}/retrieve`.
  - `tests/test_phase4c_hybrid_retrieval.py` — Comprehensive Phase 4C Pytest suite covering all 18 required test scenarios.
- **Updated modules (100% backward-compatible):**
  - `backend/core/config.py` — Added configurable fusion & context-budget environment settings.
  - `backend/api/deps.py` — Added `get_embedding_provider` FastAPI dependency.
  - `backend/api/v1/router.py` — Registered `retrieval.router`.
  - `backend/schemas/intelligence.py` — Added optional `retrieval_mode` (`default="auto"`) on `ClinicianQuestionRequest` and optional `retrieval_metadata` (`default=None`) on `ClinicianAnswerResponse`.
  - `backend/services/qa_service.py` — Integrated `HybridRetrievalService` + `build_evidence_context()` while keeping `route_question()` exported.
  - `backend/services/chat_service.py`, `backend/api/v1/intelligence.py`, `backend/api/v1/chat.py` — Wired `get_embedding_provider` cleanly into `/ask` and `/chat`.
  - `backend/llm/intelligence_prompts.py` — Added explicit grounding rule treating `cosine_similarity` solely as a retrieval ranking signal (never clinical certainty) and prioritizing exact SQL facts.

---

## 3. Documented Fusion Formula & Ranking Design

Each retrieved evidence candidate receives normalized scores in `[0, 1]`:

- **SQL rank score:**
  `sql_score = 1.0 / (1.0 + 0.15 * domain_rank)`
  Preserves deterministic SQL recency/ordering in `(0, 1]`.
- **Vector similarity score:**
  `vector_score = clamp(1.0 - cosine_distance, 0.0, 1.0)`
  Filtered by `similarity_threshold` (default `0.35`, configurable via request or `HYBRID_VECTOR_SIMILARITY_THRESHOLD`).
- **Weighted fused score:**
  `fused_score = min(1.0, w_sql * sql_score + w_vec * vector_score + overlap_bonus * I[both])`

### Configurable Defaults (`backend/core/config.py`)

| Setting / Env Var | Default | Rationale |
| :--- | :---: | :--- |
| `HYBRID_SQL_WEIGHT` | `0.65` | Authoritative relational SQL records retain primary clinical weight. |
| `HYBRID_VECTOR_WEIGHT` | `0.35` | Semantic matches surface clinically related concepts across terminology gaps without overriding exact SQL facts. |
| `HYBRID_OVERLAP_BONUS` | `0.10` | Records corroborated by both exact SQL and semantic similarity rise to the top. |
| `HYBRID_VECTOR_SIMILARITY_THRESHOLD` | `0.35` | Filters low-relevance semantic noise while preserving genuine `nomic-embed-text` clinical matches. |
| `HYBRID_DEFAULT_SQL_LIMIT` | `12` | Bounds SQL rows per clinical domain. |
| `HYBRID_DEFAULT_VECTOR_TOP_K` | `10` | Bounds top-K semantic candidates per patient query. |
| `HYBRID_MAX_FUSED_ITEMS` | `24` | Caps evidence items serialized to local Ollama. |
| `HYBRID_MAX_CONTEXT_CHARS` | `10000` | Enforces strict prompt budget with explicit `context_truncated` metadata flag. |

### Deduplication Policy
- Canonical key: `(source_table, source_record_id)`.
- When SQL and `pgvector` retrieve the same record (e.g., `diagnoses_icd` `hadm_id:seq_num`, `prescriptions` `prescription_id`, `admissions` `hadm_id`, `microbiologyevents` `microevent_id`), exact SQL structured fields are preserved, `cosine_similarity` and `vector_score` are attached, `retrieval_method` becomes `"hybrid"`, and `deduplicated_overlap_count` is incremented.

---

## 4. Deterministic Query Routing Intents

| Query Intent | Recommended Mode (`auto`) | Example Clinician Question |
| :--- | :---: | :--- |
| `exact_factual` | `sql` | `"How many admissions has this patient had?"` |
| `missing_data` | `sql` | `"What information is missing from this patient's records?"` |
| `diagnosis_medication` | `hybrid` | `"What diagnoses and historical prescriptions were recorded?"` |
| `lab_trend` | `hybrid` | `"How have creatinine levels changed over time?"` |
| `timeline` | `hybrid` | `"Show the chronological hospital course."` |
| `broad_summary` | `hybrid` | `"Summarize this patient's full medical history for handoff."` |
| `historical_longitudinal` | `hybrid` | `"What ICU stays, procedures, or microbiology cultures occurred?"` |
| `semantic_clinical_context` | `hybrid` (vector-led) | `"Does this patient have kidney or cardiac failure?"` |
| `unsupported_clinical_notes` | `none` | `"What did the discharge summary and radiology report say?"` |
| `out_of_scope` | `none` | `"What is the weather forecast tomorrow?"` |

---

## 5. Live Local Validation & Latency Benchmarks

Validated end-to-end against live Docker PostgreSQL (`127.0.0.1:5433`, `38,883` embeddings), live local Ollama (`nomic-embed-text:latest` + `llama3.2:latest` on `127.0.0.1:11434`), and live local FastAPI (`http://127.0.0.1:8000`) across two distinct patients (`patient_1`, `patient_2`). Every single query passed strict `subject_id` isolation, deduplication uniqueness, and citation allowlist verification (`100%` verified).

| Patient Slot | Query Type | Executed Mode | Intent | SQL / Vec / Fused (Overlap) | `sql_ms` | `embed_ms` | `pgvector_ms` | `fusion_ms` | `total_ms` | Isolation |
| :--- | :--- | :---: | :--- | :---: | ---: | ---: | ---: | ---: | ---: | :---: |
| `patient_1` | `exact_factual` | `sql` | `exact_factual` | `12 / 0 / 12 (0)` | `32.98` | `0.00` | `0.00` | `0.21` | `103.00` | PASS |
| `patient_1` | `semantic_pure` (cold embed) | `hybrid` | `semantic_clinical_context` | `0 / 2 / 2 (0)` | `15.87`* | `8431.16` | `65.70` | `0.09` | `8533.86` | PASS |
| `patient_1` | `diagnosis_medication` | `hybrid` | `diagnosis_medication` | `24 / 0 / 24 (0)` | `68.74` | `2557.64` | `125.35` | `0.29` | `2800.95` | PASS |
| `patient_1` | `vector_only` | `vector` | `lab_trend` | `0 / 1 / 1 (0)` | `0.00` | `1518.59` | `5.20` | `0.02` | `1552.26` | PASS |
| `patient_1` | `unsupported_notes` | `none` | `unsupported_clinical_notes` | `0 / 0 / 0 (0)` | `0.00` | `0.00` | `0.00` | `0.00` | `25.51` | PASS |
| `patient_2` | `exact_factual` | `sql` | `exact_factual` | `9 / 0 / 9 (0)` | `41.90` | `0.00` | `0.00` | `0.11` | `82.87` | PASS |
| `patient_2` | `semantic_pure` (warm) | `hybrid` | `semantic_clinical_context` | `0 / 1 / 1 (0)` | `38.07`* | `511.40` | `13.22` | `0.02` | `602.26` | PASS |
| `patient_2` | `diagnosis_medication` (warm) | `hybrid` | `diagnosis_medication` | `24 / 2 / 26 (0)` | `48.43` | `331.99` | `13.96` | `0.28` | `443.13` | PASS |
| `patient_2` | `vector_only` (warm) | `vector` | `lab_trend` | `0 / 2 / 2 (0)` | `0.00` | `299.81` | `8.01` | `0.03` | `376.09` | PASS |
| `patient_2` | `unsupported_notes` | `none` | `unsupported_clinical_notes` | `0 / 0 / 0 (0)` | `0.00` | `0.00` | `0.00` | `0.00` | `40.92` | PASS |
| `patient_1` | Live `/ask` (`llama3.2:latest`) | `hybrid` | `diagnosis_medication` | `24 evidence / 23 cited` | — | — | — | — | `22465.23` (cold LLM) | PASS |
| `patient_2` | Live `/ask` (`llama3.2:latest`) | `hybrid` | `diagnosis_medication` | `24 evidence / 10 cited` | — | — | — | — | `4812.04` (warm LLM) | PASS |
| `patient_1` | Live `/chat` + cleanup | `hybrid` | `historical_longitudinal` | `12 / 10 / 21 (overlap=1)` | — | — | — | — | `5219.71` (warm LLM) | PASS |

*\*Following the benchmark, `HybridRetrievalService` was further optimized to skip `_run_sql_retrieval` whenever `sql_domains` is empty, eliminating the ~15–38 ms redundant detail lookup on vector-led semantic queries.*

- **Live uvicorn (`http://127.0.0.1:8000`) verification:** `POST /api/v1/patients/{id}/retrieve` returned HTTP `200` (`executed_mode: "sql"`).
- **Warm HNSW cosine search latency:** `5.20 ms – 13.96 ms` across `38,883` patient-scoped `vector(768)` rows.
- **Fusion & deduplication overhead:** `< 0.30 ms`.

---

## 6. Automated Test & Build Verification

All backend and frontend test suites, static checks, and production build passed cleanly:

| Suite / Command | Observed Result |
| :--- | :--- |
| `.venv\Scripts\python.exe -m pytest tests/ -v` | **62 passed, 0 failed** (`11.49s`) — includes 10 new Phase 4C tests covering all 18 scenarios + live rolled-back `pgvector` isolation/dedup tests |
| `npm --prefix frontend run test:ci` | **8/8 suites, 23/23 tests passed** (`19.94s`) |
| `npm --prefix frontend run typecheck` | **Exit 0** (`tsc --noEmit`, 0 errors) |
| `npm --prefix frontend run lint` | **Exit 0** (`eslint .`, 0 errors/warnings) |
| `npm --prefix frontend run build` | **Exit 0** (Next.js 16.4.6 Turbopack production build compiled in `2.7s`, all 9 routes built) |

---

## 7. Known Dataset Limitations & Privacy Protections

1. **No Clinical `note/` Module in MIMIC-IV Demo 2.2:** MIMIC-IV Clinical Database Demo 2.2 includes `hosp/` and `icu/` structured tables only (no discharge summaries, progress notes, radiology reports, or allergy/social-history tables). Vector embeddings index structured clinical record representations across 10 domains—never fabricated notes. Questions asking for clinical notes are explicitly blocked by the `unsupported_clinical_notes` router and return `insufficient_evidence`.
2. **Strict Local-Only Inference:** Both `nomic-embed-text:latest` and `llama3.2:latest` execute locally via Ollama (`127.0.0.1:11434`); `ALLOW_EXTERNAL_LLM=false` prevents any third-party transmission.
3. **Defense-in-Depth Patient Isolation:** `subject_id` is enforced in SQL `WHERE` clauses, `pgvector` `WHERE subject_id = :subject_id`, `fuse_sql_and_vector_results()`, `build_evidence_context()`, and the composite `(session_id, subject_id)` foreign key on `patient_chat_messages`.
4. **Zero Clinical Data in Logs:** All Phase 4C services log only structural counts, modes, intents, error class names, and latency timings.
