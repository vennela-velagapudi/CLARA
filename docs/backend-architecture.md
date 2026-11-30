# CLARA — Backend Architecture (Phase 3A)

This document describes the modular FastAPI backend foundation implemented in **Phase 3A** for **CLARA (Clinical Longitudinal Analysis and Retrieval Assistant)** on top of **MIMIC-IV Clinical Database Demo 2.2** and **PostgreSQL 16**.

---

## 1. Architectural Scope (Phase 3A vs. Later Phases)

| Capability | Phase 3A Status | Notes |
| :--- | :--- | :--- |
| **FastAPI application & modular layout** | Implemented & Verified | Separated into `core`, `db`, `schemas`, `retrieval`, `llm`, `services`, and `api/v1` |
| **Patient-scoped SQL retrieval (10 domains)** | Implemented & Verified | Strictly parameterized SQLAlchemy 2.0 queries scoped by `subject_id` |
| **Health endpoints (`/health`, `/database`, `/llm`)** | Implemented & Verified | Inspects app liveness, 22 clinical tables, honest `pgvector` status, and local Ollama |
| **Local Ollama client (`llama3.2:latest`)** | Implemented & Verified | Local-only HTTPX client with structured JSON output, timeouts, and error handling |
| **Longitudinal summary service foundation** | Implemented & Verified | Grounded prompt + Pydantic schema validation + deterministic fallback |
| **Local embedding provider interface (`nomic-embed-text`)** | Interface Implemented | Replaceable `EmbeddingProvider` ABC; production vector search deferred |
| **Production `pgvector` vector similarity / RAG** | Planned (Not Enabled) | Native Windows PG 16 lacks `pgvector`; MIMIC-IV Demo 2.2 has no `note/` module |
| **Next.js / React clinical frontend** | Planned (Not Started) | Deferred to Phase 3B / Phase 4 |

---

## 2. Module Layout (`backend/`)

```text
backend/
├── main.py                              # FastAPI app factory, lifespan DB engine, CORS, /health
├── core/
│   ├── config.py                        # Pydantic AppSettings loaded strictly from .env / env vars
│   ├── logging.py                       # Structured Python logging with credential-redaction filter
│   ├── exceptions.py                    # Safe HTTP error handlers (no stack traces, SQL, or secrets)
│   └── security.py                      # AuthN/AuthZ foundation (dev bypass or constant-time API token)
├── db/                                  # Preserved Phase 2 PostgreSQL + SQLAlchemy 2.0 layer
│   ├── config.py                        # DatabaseSettings (reads POSTGRES_* / DATABASE_URL from .env)
│   ├── models.py                        # 22 clinical/dictionary ORM models + clinical_embeddings
│   └── session.py                       # Engine factory, transactional context, DB & pgvector checks
├── schemas/
│   ├── common.py                        # PaginationMeta, PaginatedResponse, SourceReference
│   ├── health.py                        # AppHealthResponse, DatabaseHealthResponse, LLMHealthResponse
│   ├── clinical.py                      # Patient, admission, diagnosis, lab, med, procedure, timeline DTOs
│   └── summary.py                       # StructuredClinicalSummary & LongitudinalSummaryResponse
├── retrieval/
│   ├── clinical_repository.py           # Patient-scoped SQLAlchemy retrieval across all 10 clinical domains
│   └── embeddings.py                    # Replaceable EmbeddingProvider ABC + OllamaEmbeddingProvider + pgvector check
├── llm/
│   ├── ollama_client.py                 # Local-only Ollama HTTP client (health + structured JSON generation)
│   └── summary_prompt.py                # Grounded summary prompt prohibiting fabricated clinical facts
├── services/
│   └── summary_service.py               # Chronological evidence builder + Ollama synthesis + deterministic fallback
└── api/
    ├── deps.py                          # Request-scoped DB session and Ollama client dependencies
    └── v1/
        ├── router.py                    # Mounts /api/v1/health/* and /api/v1/patients/*
        ├── health.py                    # Database and LLM health endpoints
        └── patients.py                  # Patient listing, demographics, 10 clinical domains, timeline, summary-preview
```

---

## 3. Data Access & Relational Design Guarantees

1. **Zero raw SQL string interpolation:** Every query in `backend/retrieval/clinical_repository.py` uses parameterized SQLAlchemy 2.0 `select()` constructs.
2. **Mandatory patient scoping:** All patient endpoints validate `subject_id > 0`, verify patient existence in `patients` (returning `404` if absent), and filter every child table predicate strictly on `subject_id == requested_subject_id`.
3. **Preservation of MIMIC-IV semantics:**
   - Nullable `hadm_id` records in `labevents`, `emar`, `transfers`, and `microbiologyevents` are preserved verbatim.
   - Nullable clinical measurements (`valuenum`, `dod`, `deathtime`, `discharge_location`) are returned as JSON `null` rather than zero-filled or invented.
   - Clinical codes (`icd_code`, `drg_code`, `ndc`, `gsn`) remain string values with leading zeros preserved.
4. **Source provenance:** Every clinical record returned by the API includes a deterministic `source_reference` (for example `admissions:<hadm_id>`, `labevents:<labevent_id>`, `prescriptions:<prescription_id>`, `diagnoses_icd:<subject_id>:<hadm_id>:<seq_num>`).

---

## 4. Longitudinal Summary Foundation & Deterministic Fallback

`LongitudinalSummaryService` (`backend/services/summary_service.py`):
1. Retrieves a bounded, chronological, patient-scoped evidence bundle from PostgreSQL.
2. Builds verifiable `SourceReference` pointers and a deterministic structured summary directly from the database rows.
3. Sends only the minimal evidence bundle to local Ollama (`format="json"`, `temperature=0.0`).
4. Validates the returned JSON strictly against `StructuredClinicalSummary` and filters `source_references` to only those present in the retrieved database evidence set.
5. Automatically falls back to the deterministic evidence-backed summary whenever Ollama is unreachable, times out, or fails schema validation.

---

## 5. Vector Storage & Clinical-Note Extension Boundary

- MIMIC-IV Clinical Database Demo 2.2 contains `100` patients across `22` cleaned structured tables and **no `note/` module**.
- Native Windows PostgreSQL 16.16 currently does not have `pgvector` installed; `clinical_embeddings.embedding` is a `DOUBLE PRECISION[]` (`_float8`) placeholder.
- `inspect_vector_storage_status()` accurately reports `vector_search_ready: false`. Production semantic search is intentionally deferred until `pgvector` is enabled and an authorized unstructured clinical text dataset is available.
