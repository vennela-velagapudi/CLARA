# CLARA — Phase 4A PostgreSQL `pgvector` Setup & Verification Report

**Phase:** 4A — PostgreSQL `pgvector` Setup, Safe Cutover, and 768-Dim Schema Upgrade  
**Target Runtime:** Docker `pgvector/pgvector:pg16` (`PostgreSQL 16.16`, `pgvector 0.8.7`) on `127.0.0.1:5433`  
**Local Embedding Model Target:** Ollama `nomic-embed-text:latest` (`768` dimensions, local-only)  
**Privacy Notice:** Zero raw MIMIC-IV clinical records, credentials, or embeddings are committed to Git or exposed in logs.

---

## 1. Installation Method & Cutover Architecture

Native Windows PostgreSQL 16 does not bundle `pgvector`, upstream `pgvector` does not publish signed Windows `.dll` binaries (requiring Visual Studio C++ Build Tools), and `C:\Program Files\PostgreSQL\16` requires Administrator elevation and is shared with the separate Windows PostgreSQL service on port `5432`.

To achieve a reproducible, official `pgvector` installation with **zero risk to port `5432` or existing clinical data**, Phase 4A used Docker Desktop (`Docker 29.10.1`, `Docker Compose v5.8.1`) with the official `pgvector/pgvector:pg16` image (`docker-compose.yml`) through a staged cutover:

1. **External Backup (Outside Git):** Exported `clara_db` via `pg_dump -Fc --no-owner --no-privileges` to `C:\Users\Vennela Velagapudi\.clara_backups\clara_db_pre_pgvector_20261201.dump` (`15,424,462` bytes / `14.71 MB`, `186` TOC objects covering all `26` tables, `78` constraints, and `44` indexes).
2. **Staging Verification on Port `5434`:** Started `clara-postgres` (`pgvector/pgvector:pg16`) on temporary port `127.0.0.1:5434` using persistent Docker volume `clara_clara_pgdata`, restored the backup (`pg_restore` exit code `0`), reconciled 100% parity against `127.0.0.1:5433` (`26/26` tables, `1,091,292` non-Alembic rows, `49/49` FKs, `47/47` indexes, Alembic `0002_patient_chat_tables`), and verified `CREATE EXTENSION vector;` (`0.8.7`) and 768-dim similarity/dimension checks.
3. **Approved Non-Destructive Cutover to Port `5433`:**
   - Stopped only the Windows CLARA cluster on port `5433` (`pg_ctl stop -m fast`), keeping `C:\Users\Vennela Velagapudi\.clara_pgdata` intact on disk as a cold backup.
   - Confirmed the separate Windows PostgreSQL service on port `5432` remained running and untouched.
   - Rebound the already-verified `clara-postgres` container (`clara_clara_pgdata`) to `127.0.0.1:5433->5432/tcp` via `docker compose up -d postgres`.

---

## 2. Schema Upgrade & Alembic Migration (`0003_enable_pgvector_768`)

- **Migration:** [`alembic/versions/0003_enable_pgvector_768.py`](../alembic/versions/0003_enable_pgvector_768.py) (`0002_patient_chat_tables -> 0003_enable_pgvector_768 (head)`):
  1. Executes `CREATE EXTENSION IF NOT EXISTS vector;`.
  2. Converts `clinical_embeddings.embedding` from `DOUBLE PRECISION[]` (`_float8`) to native `vector(768)` (preserving NULLs; 0 rows existed prior to upgrade).
  3. Creates HNSW cosine similarity index `ix_clinical_embeddings_embedding_hnsw_cosine ON clinical_embeddings USING hnsw (embedding vector_cosine_ops)`.
- **ORM & Health Alignment:**
  - Updated `ClinicalEmbedding.embedding` in [`backend/db/models.py`](../backend/db/models.py) to `Vector(768).with_variant(JSON(), "sqlite")`.
  - Updated `DatabaseSettings` defaults in [`backend/db/config.py`](../backend/db/config.py) to `nomic-embed-text:latest` / `768` dims.
  - Propagated `available_version` and `enabled_version` (`0.8.7`) through [`backend/retrieval/embeddings.py`](../backend/retrieval/embeddings.py) and [`backend/api/v1/health.py`](../backend/api/v1/health.py) so `/api/v1/health/database` reports `vector_search_ready: true` accurately.

---

## 3. Verification Results

| Check | Command / Target | Observed Outcome |
| :--- | :--- | :--- |
| **PostgreSQL & Extension** | `127.0.0.1:5433` (`clara-postgres`, `clara_db`) | **PostgreSQL `16.16`**, **`pgvector 0.8.7`** (`available_on_server=True`, `enabled_in_database=True`) |
| **Separate Service (`:5432`)** | `pg_isready -h 127.0.0.1 -p 5432` | **Accepting connections (untouched)** |
| **Alembic State** | `.venv\Scripts\python.exe -m alembic current` | **`0003_enable_pgvector_768 (head)`** |
| **Schema & Row Integrity** | All `26` tables (`22` clinical + `clinical_embeddings` + `2` chat + `alembic_version`) | **`1,091,292` non-Alembic rows preserved** (`1,091,288` clinical, `4` chat sessions, `0` chat messages, `0` embeddings); `clinical_embeddings.embedding` verified as `vector(768)` with HNSW cosine index |
| **Backend Pytest Suite** | `.venv\Scripts\python.exe -m pytest tests/ -v` | **48/48 passed** (`9.03s`), including all 5 new tests in [`tests/test_phase4a_pgvector.py`](../tests/test_phase4a_pgvector.py) (extension/index check, 768-dim insert & cosine/L2 similarity, 384/769-dim rejection, patient-scoped vector filtering, live health endpoint) and all 10 database integrity tests |
| **Frontend Verification** | `typecheck`, `lint`, `test:ci` | **0 TypeScript errors**, **0 ESLint errors**, **8/8 Jest suites (23/23 tests) passed** |
| **Live App & Chatbot Check** | FastAPI (`:8000`) + Next.js (`:3000`) + Docker PG (`:5433`) | **`/api/v1/health/database` HTTP `200` (`vector_search_ready=True`, `pgvector 0.8.7`)**, patients directory, patient chatbot isolation, and frontend routes verified HTTP `200` |

---

## 4. Operations, Backup & Rollback Recovery Procedures

### Routine Start / Stop (Docker `clara-postgres`)
```powershell
# Start CLARA PostgreSQL 16 + pgvector on 127.0.0.1:5433
docker compose up -d postgres

# Stop container (data persists safely in Docker volume clara_clara_pgdata)
docker compose stop postgres
```

### Preserved Backups (Outside Git Repository)
- **Custom `pg_dump` Archive:** `C:\Users\Vennela Velagapudi\.clara_backups\clara_db_pre_pgvector_20261201.dump` (`14.71 MB`)
- **Original Windows Cluster Directory (Cold Backup):** `C:\Users\Vennela Velagapudi\.clara_pgdata`

### Rollback to Original Windows Cluster (If Ever Needed)
1. Stop Docker container: `docker compose stop postgres`
2. Start preserved Windows cluster on `127.0.0.1:5433`:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\database\start_clara_postgres.ps1
   ```
3. To restore the external `pg_dump` backup into a fresh `clara_db`:
   ```powershell
   & "C:\Program Files\PostgreSQL\16\bin\pg_restore.exe" -h 127.0.0.1 -p 5433 -U clara_user -d clara_db --clean --if-exists --no-owner --no-privileges "C:\Users\Vennela Velagapudi\.clara_backups\clara_db_pre_pgvector_20261201.dump"
   ```
