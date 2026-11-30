# CLARA — Security, Privacy & Clinical Data Governance (Phase 3A)

This document summarizes the privacy, compliance, and security controls enforced across Phases 0–3A of CLARA.

---

## 1. Clinical Data Governance & MIMIC-IV Compliance

- **Dataset:** MIMIC-IV Clinical Database Demo 2.2 (`100` de-identified patients, `22` cleaned structured tables, no `note/` module).
- **DUA & License Compliance:** Contributors must comply with the applicable PhysioNet / MIMIC Data-Use Agreement and dataset license terms. Downloading via Kaggle does not grant permission for redistribution or third-party AI transmission.
- **Zero Clinical Data in Git:** Raw MIMIC-IV CSVs remain outside the Git repository. Cleaned Parquet files (`data/processed/`), local audit reports (`data/audit/`), PostgreSQL data directories (`~/.clara_pgdata`), and `.env` secrets are excluded from Git tracking via [`.gitignore`](../.gitignore).

---

## 2. Local-Only AI Processing Controls

| Control | Implementation |
| :--- | :--- |
| **External LLM Blocking** | `ALLOW_EXTERNAL_LLM=false` by default; `OllamaClient` raises `external_llm_blocked` if `OLLAMA_BASE_URL` points to any non-local host. |
| **Local Embeddings Only** | `OllamaEmbeddingProvider` calls local `http://127.0.0.1:11434/api/embed` exclusively; no external embedding APIs are configured or permitted. |
| **Deterministic Fallback** | When local Ollama is offline, times out, or fails schema validation, `LongitudinalSummaryService` returns a verified deterministic SQL summary rather than failing silently or routing to cloud APIs. |
| **Anti-Hallucination Grounding** | Structured LLM responses are validated via Pydantic (`StructuredClinicalSummary`), `source_references` are filtered strictly against retrieved PostgreSQL record IDs, and absence of `note/` clinical notes is always disclosed. |

---

## 3. Application & Database Security Controls

- **Zero Hardcoded Secrets:** Database credentials (`POSTGRES_PASSWORD`, `DATABASE_URL`) and optional API tokens (`API_AUTH_TOKEN`) are read exclusively from local Git-ignored `.env` via Pydantic Settings.
- **Localhost-Only Database Binding:** CLARA's local PostgreSQL 16 cluster binds strictly to `127.0.0.1:5433` with `scram-sha-256` authentication in `pg_hba.conf`.
- **SQL Injection Prevention:** All retrieval queries in `backend/retrieval/clinical_repository.py` use parameterized SQLAlchemy 2.0 `select()` queries with FastAPI `Path(gt=0)` / `Query(...)` parameter validation.
- **Patient-Level Data Isolation:** Every patient-scoped query filters strictly on `subject_id == requested_subject_id` at the SQL predicate level and is covered by automated cross-patient isolation tests (`tests/test_api_and_llm.py`).
- **Safe Logging & Error Handling:**
  - `backend/core/logging.py` installs `SensitiveDataRedactingFilter` to strip credential URLs and Bearer tokens from logs, and never logs patient records or LLM prompt payloads (`LOG_CLINICAL_CONTENT=false`).
  - `backend/core/exceptions.py` returns sanitized JSON errors (`401`, `404`, `422`, `500`, `503`) without exposing database credentials, SQL statements, or Python stack traces.
- **Authentication & Authorization Foundation:** `backend/core/security.py` attaches `require_clinical_access` to all `/api/v1/patients/*` endpoints. In local development (`API_AUTH_ENABLED=false`), requests execute under `local_clinician_dev`; setting `API_AUTH_ENABLED=true` and `API_AUTH_TOKEN` immediately enforces constant-time Bearer / `X-API-Key` validation, ready for full OIDC/JWT + RBAC integration in later phases.
