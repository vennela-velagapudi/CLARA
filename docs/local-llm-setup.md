# CLARA — Local LLM & Embedding Setup Guide (Ollama)

CLARA defaults strictly to **local-only AI inference** via **Ollama**. No patient records are sent to OpenAI, Gemini, Claude, or any other external API.

---

## 1. Verified Local Hardware Profile

Inspected prior to model selection on the development workstation:

| Resource | Observed Specification |
| :--- | :--- |
| **CPU** | 13th Gen Intel Core i5-13450HX (10 cores / 16 logical processors) |
| **System RAM** | 15.69 GB |
| **Dedicated GPU** | NVIDIA GeForce RTX 3050 6GB Laptop GPU |
| **Integrated GPU** | Intel UHD Graphics |
| **Disk Free (C:)** | 633.98 GB free (of 903.69 GB) |

---

## 2. Ollama Status & Selected Local Models

- **Ollama Version Installed:** `0.40.18` (running locally on `http://127.0.0.1:11434`).
- **Selected Default LLM (`OLLAMA_MODEL`):** `llama3.2:latest`
  - **Specs:** 3.2B parameters, `Q4_K_M`, 2.0 GB on disk, 131,072-token context window.
  - **Why selected:** Already installed locally (zero download required), fits comfortably inside the RTX 3050 6 GB VRAM with room for KV cache, fast structured JSON generation, and leaves ample system RAM for PostgreSQL 16 and FastAPI.
  - **Alternative already installed locally:** `llama3:latest` (8.0B, `Q4_0`, 4.7 GB) can be selected at any time by updating `OLLAMA_MODEL` in `.env`—no code changes required.
- **Selected Local Embedding Model (`OLLAMA_EMBEDDING_MODEL`):** `nomic-embed-text:latest`
  - **Specs:** 137M parameters (`nomic-bert`), `F16`, 274 MB on disk, 768 embedding dimensions.
  - **Why selected:** Already installed locally in Ollama, lightweight, local-only, and exposed through CLARA's replaceable `EmbeddingProvider` interface (`backend/retrieval/embeddings.py`).

---

## 3. Environment Configuration (`.env`)

Model selection is never hardcoded in application routes or services. Configure via local Git-ignored `.env` (modeled on [`.env.example`](../.env.example)):

```dotenv
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=llama3.2:latest
OLLAMA_EMBEDDING_MODEL=nomic-embed-text:latest
LLM_TIMEOUT_SECONDS=60
ENABLE_DETERMINISTIC_FALLBACK=true
ALLOW_EXTERNAL_LLM=false
```

> **Local-only guardrail:** `OllamaClient` rejects non-local `OLLAMA_BASE_URL` hosts whenever `ALLOW_EXTERNAL_LLM=false`.

---

## 4. Windows Installation & Model Pull Reference (For Fresh Machines)

If setting up CLARA on a new Windows machine where Ollama is not yet installed:

```powershell
# 1. Install Ollama for Windows via winget
winget install --id Ollama.Ollama --exact --source winget

# 2. Verify Ollama CLI and local service
ollama --version
ollama list

# 3. Pull the recommended lightweight local models (only after verifying RAM/VRAM/disk)
ollama pull llama3.2:latest
ollama pull nomic-embed-text:latest
```

---

## 5. `pgvector` & Future Vector Retrieval Path

- **Current Limitation:** Native Windows PostgreSQL 16.16 does **not** have `pgvector` installed; `clinical_embeddings.embedding` is currently a `DOUBLE PRECISION[]` (`_float8`) placeholder column (`0` rows).
- **No `note/` module in MIMIC-IV Demo 2.2:** Discharge summaries and radiology notes are absent from the current dataset. Numeric structured records are intentionally not vectorized indiscriminately.
- **Enabling Native Vector Storage Later:**
  1. Run PostgreSQL 16 with `pgvector` enabled (via `docker compose up -d postgres` using `pgvector/pgvector:pg16`, WSL2 `postgresql-16-pgvector`, or native Windows PostgreSQL 16 `pgvector` binaries).
  2. Verify `SELECT * FROM pg_available_extensions WHERE name = 'vector';` returns a version.
  3. Create an Alembic migration to execute `CREATE EXTENSION IF NOT EXISTS vector;`, convert `clinical_embeddings.embedding` to `vector(768)` (matching `nomic-embed-text:latest`), and add an HNSW/IVFFlat index.
  4. Ingest authorized unstructured clinical text before activating hybrid semantic retrieval.
