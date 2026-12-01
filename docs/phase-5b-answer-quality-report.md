# CLARA — Phase 5B Report: Grounded LLM Answer Quality Improvement & Evaluation

**Date:** 2026-12-01  
**Baseline Commit:** `42c11ce` (Phase 5A Offline Retrieval & Answer Evaluation)  
**Hardware:** NVIDIA GeForce RTX 3050 6GB Laptop GPU (`6,144 MiB` VRAM), local PostgreSQL `16.16` + `pgvector 0.8.7` (`127.0.0.1:5433`), local Ollama (`127.0.0.1:11434`, `ALLOW_EXTERNAL_LLM=false`)  
**Embeddings Integrity:** `38,883 / 38,883` (`100.00%`) `vector(768)` rows (`nomic-embed-text:latest`) — **verified unchanged**  
**Default Local LLM:** `llama3.2:latest` (`2.0 GB` disk / `2.9 GB` loaded, `100% GPU`, `OLLAMA_NUM_CTX=6144`)  
**Sanitized Machine-Readable Artifacts:**
- Historical Phase 5A baseline (unchanged): [`docs/evaluation/phase-5a-summary.json`](evaluation/phase-5a-summary.json)
- Historical Phase 5B Run 1 baseline (pre-fix comparison including `llama3:latest`, unchanged): [`docs/evaluation/phase-5b-run1-baseline.json`](evaluation/phase-5b-run1-baseline.json)
- Final Phase 5B Dual-Score Evaluation Summary (Pure LLM + Fallback-Assisted + Fresh Holdout): [`docs/evaluation/phase-5b-summary.json`](evaluation/phase-5b-summary.json)

> **Research Prototype Disclaimer:** **CLARA is a research prototype. It is NOT clinically validated, NOT certified as a medical device, and NOT production-ready for live patient care.** All metrics below reflect offline engineering evaluations over de-identified MIMIC-IV Clinical Database Demo 2.2 structured records.
>
> **Privacy Guarantee:** Zero patient-level clinical text, diagnoses, drug names, laboratory values, or generated clinical answers are committed to Git or included in this report. Full SQL-derived evaluation datasets remain strictly in local gitignored storage (`data/evaluation/`).

---

## 1. Step 1 Root-Cause Analysis (Phase 5A Baseline Failures)

Diagnostic inspection of the 5 failing Phase 5A cases (`adm_01`, `med_01`, `lab_01`, `svc_01`, `long_01`) plus Phase 5B Run 1 identified **five distinct root causes**:

1. **Context Window Crowding & Minified JSON Boilerplate (`med_01`, `lab_01`, `long_01` false abstentions):**
   - `OllamaClient` previously hardcoded `num_ctx = 4096`. Verbose minified raw JSON evidence bundles (`8,429–9,071` chars -> `10,352–10,992` total prompt chars, `~3,000–3,200+` tokens before JSON Schema grammar overhead) crowded the 3B model's context window.
2. **Distracting Abstention Cues Adjacent to Structured Evidence:**
   - `build_qa_user_prompt()` ended with *"If the evidence does not answer the question, return answer_status='insufficient_evidence'"* immediately above `"notes_module_available": false` and historical medication disclaimers. On a 3B model (`llama3.2:latest`), this triggered `3/10` (`30%`) false abstentions on fully answerable structured questions.
3. **Weak Inline Evidence-ID Anchoring & Missing Exact SQL Totals (`adm_01`, `svc_01`):**
   - Prompts did not provide short `[E#]` evidence IDs or a synthetic few-shot example showing inline `[E#]` anchoring next to factual claims, and exact SQL domain counts (e.g., total admissions when `sql_limit_per_domain=12`) were omitted from the context.
4. **Post-Truncation Dangling Inline References (`long_01` citation failure in both fallback and LLM):**
   - When `build_evidence_context()` truncated `82` fused items to `max_items = 24`, `direct_database_facts[:12]` was NOT filtered against `selected_evidence`, leaking evicted `[source_reference]` tags (`invalid_inline_refs=7` in fallback, `3` in LLM).
5. **Unsupported Drug-Allergy Routing Leak (Caught by Phase 5B Run 1 Holdout `p5b_unsup_h1`):**
   - For *"What drug allergies and social history were documented in clinical notes?"*, `UNSUPPORTED_NOTE_PATTERNS` stripped `"allergies"` and `"social history"`, leaving `"drug"`, which falsely routed to `DOMAIN_PATTERNS["medications"]` instead of abstaining (`correct_abstention_rate` dropped to `2/3`).

---

## 2. Implemented Grounding, Context & Router Improvements

1. **Query-Router Drug/Medication Allergy Fix (`backend/retrieval/query_router.py`):**
   - Updated `UNSUPPORTED_NOTE_PATTERNS` to match compound phrases (`drug allergies`, `medication allergies`, `penicillin/antibiotic/food/latex/contrast allergies`, `adverse drug reactions`, `drug intolerances`, `substance use history`, plural `clinical notes` / `radiology reports`) as whole units so they route deterministically to `unsupported_clinical_notes` / `insufficient_evidence_guard` without ever leaking into `medications`, while preserving all legitimate prescription questions.
2. **Structured, Token-Efficient Evidence Presentation (`backend/retrieval/evidence_context.py`, `backend/retrieval/hybrid_retrieval.py`):**
   - Assigns deterministic stable IDs (`E1..En`) mapped 1-to-1 to exact `source_reference`.
   - Renders a compact, scannable `formatted_evidence_text` block preserving `source_table`, `source_record_id`, `hadm_id` (explicit `NULL`), `event_time` (explicit `MISSING`), `value`/`unit` (explicit `NULL`), explicit retrieval origin (`EXACT_SQL`, `HYBRID_SQL_AND_VECTOR`, `SEMANTIC_VECTOR`), `EXACT SQL PATIENT RECORD COUNTS`, and `HISTORICAL MEDICATION RULE`.
   - Strictly filters `direct_database_facts` post-truncation so ZERO evicted `[source_reference]` tags ever leak into fallback or LLM responses.
   - Added configurable `OLLAMA_NUM_CTX` (default `6144`) and `OLLAMA_NUM_PREDICT` (default `1024`) in `backend/core/config.py` and `backend/llm/ollama_client.py`.
3. **Upgraded Grounding Prompts & Strict Citation Resolution (`backend/llm/intelligence_prompts.py`, `backend/services/qa_service.py`):**
   - Rewrote `QA_SYSTEM_PROMPT` with explicit inline `[E#]` citation rules, absence-of-evidence vs. evidence-of-absence distinction, exact ID/date/value/unit preservation, historical-vs-current medication rules, and a concise synthetic few-shot JSON example (zero real patient data).
   - `ClinicianQAService` expands ONLY valid `[E#]` tags to verified `[source_reference]` strings and strips any unretrieved/hallucinated references from `cited_references` (leaving invalid `[E99]` unmapped in prose so strict evaluators still detect hallucinations).

---

## 3. Mandatory Dual Scoring Methodology (Pure LLM vs. Fallback-Assisted)

To prevent deterministic fallback rescues from artificially inflating LLM scores (an issue identified during Run 1 when `llama3:latest` timed out on `60s`), `scripts/evaluation/phase5b_benchmark.py` reports **two strictly separated scores** on every dataset split:

- **A. Pure LLM Performance (`pure_llm`):** Scores **only** answers genuinely produced by that LLM (`ollama_local`, plus `insufficient_evidence_guard` on unanswerable clinical-note cases). Every `llm_timeout`, `llm_invalid_json`, or `llm_schema_validation_failed` fallback counts strictly as a **Pure LLM FAILURE** (`overall_pass=False`, `factual_consistency=0.0`, `citation_correctness=False`).
- **B. Fallback-Assisted System Performance (`fallback_assisted`):** Reports the final user-visible answer quality after deterministic fallback, alongside explicit `fallback_rate`, `timeout_rate`, and `fallback_reasons`.
- Non-applicable metrics (e.g., `json_schema_compliance_rate` and `timeout_rate` for `deterministic_fallback`) are explicitly reported as `N/A` (`null`), never `0.0`.

---

## 4. Benchmark Results: Baseline vs. Run 1 vs. Improved (Phase 5B V2)

### 4.1 Phase 5A 11-Case Apples-to-Apples Set (1 Case per Phase 5A Category)

| Configuration | Score Mode | Overall Pass | Factual Consistency | Citation Correctness | Inline `[E#]` Anchoring | Unsupported Claims | False Abstention (10 ans) | Correct Abstention (1 unsup) | JSON Schema Compliance | Timeout Rate | Fallback Rate | Mean / p95 Latency (ms) |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Phase 5A Baseline** (`llama3.2:latest`, `42c11ce`) | Pure LLM | `54.5%` | `0.4773` | `90.9%` | N/A | `9.1%` | `30.0%` (`3/10`) | `100.0%` | `100.0%` | `0.0%` | `0.0%` | `5,796 / —` |
| **Run 1** `llama3:latest` (8B, `24% CPU / 76% GPU`) | **Pure LLM** | `45.5%` | `0.4318` | `63.6%` | `27.3%` | `0.0%` | `10.0%` (`1/10`) | `100.0%` | `60.0%` | **`40.0%`** (`4/10`) | `40.0%` | `33,736 / 61,189` |
| **Run 1** `llama3:latest` (8B) | Fallback-Assisted | `81.8%` | `0.7955` | `100.0%` | `63.6%` | `0.0%` | `10.0%` (`1/10`) | `100.0%` | `60.0%` | `40.0%` | `40.0%` | `33,736 / 61,189` |
| **Run 1** `llama3.2:latest` (pre-few-shot) | **Pure LLM** | `54.5%` | `0.5398` | `100.0%` | `18.2%` | `0.0%` | `20.0%` (`2/10`) | `100.0%` | `100.0%` | `0.0%` | `0.0%` | `3,667 / 6,695` |
| **V2 Improved** `llama3.2:latest` (default) | **Pure LLM** | **`72.7%`** | **`0.6705`** | `90.9%` | **`72.7%`** | **`0.0%`** | **`10.0%`** (`1/10`) | **`100.0%`** | `90.0%` | **`0.0%`** | `10.0%` (`1` invalid JSON) | `10,931 / 19,929` |
| **V2 Improved** `llama3.2:latest` (default) | **Fallback-Assisted** | **`81.8%`** | **`0.7614`** | **`100.0%`** | **`81.8%`** | **`0.0%`** | **`10.0%`** (`1/10`) | **`100.0%`** | `90.0%` | **`0.0%`** | `10.0%` | `10,931 / 19,929` |
| **V2** `deterministic_fallback` | System (Non-LLM) | **`100.0%`** | **`1.0000`** | **`100.0%`** | **`100.0%`** | **`0.0%`** | **`0.0%`** (`0/10`) | **`100.0%`** | N/A | N/A | N/A | `703 / 1,174` |

**Key Phase 5A -> Phase 5B V2 Gains (`llama3.2:latest`):**
- Pure LLM overall pass improved **`+18.2 pts`** (`54.5% -> 72.7%`); Fallback-Assisted overall pass improved **`+27.3 pts`** (`54.5% -> 81.8%`).
- Pure LLM inline `[E#]` anchoring quadrupled from **`18.2%` (Run 1) -> `72.7%` (V2)** (`+54.5 pts`).
- False abstentions dropped by two-thirds (**`30.0%` -> `10.0%`**), and deterministic fallback improved from `90.9%` (`10/11`) to **`100.0%` (`11/11`)**.

### 4.2 Phase 5B 33-Case Informed Development Set (10 Patients: Prior Dev 22 + Prior Holdout 11)

*Note: Because Run 1 on these 33 cases directly informed our Step 1 drug-allergy router fix and Step 2 few-shot prompt, this entire 33-case set is transparently labeled **`informed_dev_33`**.*

| Configuration | Score Mode | Overall Pass | Factual Consistency | Citation Correctness | Inline `[E#]` Anchoring | Unsupported Claims | False Abstention (30 ans) | Correct Abstention (3 unsup) | JSON Schema Compliance | Timeout Rate | Fallback Rate | Mean / p95 Latency (ms) |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Run 1** `llama3:latest` (8B) | **Pure LLM** | `63.6%` | `0.6212` | `69.7%` | `24.2%` | `0.0%` | `3.3%` (`1/30`) | `66.7%` (`2/3`) | `67.7%` | **`25.8%`** (`8/31`) | `32.3%` (`10/31`) | `40,814 / 60,800` |
| **Run 1** `llama3:latest` (8B) | Fallback-Assisted | `87.9%` | `0.8712` | `97.0%` | `48.5%` | `0.0%` | `3.3%` (`1/30`) | `66.7%` (`2/3`) | `67.7%` | `25.8%` | `32.3%` | `40,814 / 60,800` |
| **Run 1** `llama3.2:latest` | **Pure LLM** | `63.6%` | `0.6572` | `87.9%` | `24.2%` | `0.0%` | `0.0%` (`0/30`) | `66.7%` (`2/3`) | `90.3%` | `0.0%` | `9.7%` (`3/31`) | `8,693 / 19,817` |
| **Run 1** `llama3.2:latest` | Fallback-Assisted | `72.7%` | `0.7481` | `97.0%` | `33.3%` | `0.0%` | `0.0%` (`0/30`) | `66.7%` (`2/3`) | `90.3%` | `0.0%` | `9.7%` | `8,693 / 19,817` |
| **V2 Improved** `llama3.2:latest` | **Pure LLM** | `57.6%`* | `0.5549`* | `72.7%`* | **`57.6%`** (`+33.4 pts`) | **`0.0%`** | `6.7%` (`2/30`) | **`100.0%` (`3/3`)** | `70.0%`* | **`0.0%`** | `30.0%` (`9` invalid JSON)* | `12,676 / 20,509` |
| **V2 Improved** `llama3.2:latest` | **Fallback-Assisted** | **`81.8%`** | **`0.8049`** | **`100.0%`** | **`81.8%`** | **`0.0%`** | `6.7%` (`2/30`) | **`100.0%` (`3/3`)** | `70.0%` | **`0.0%`** | `30.0%` | `12,676 / 20,509` |
| **V2** `deterministic_fallback` | System (Non-LLM) | **`97.0%`** (`32/33`) | **`0.9773`** | **`100.0%`** | **`97.0%`** | **`0.0%`** | **`0.0%`** | **`100.0%` (`3/3`)** | N/A | N/A | N/A | `661 / 1,235` |

*\*Honest tradeoff analysis: V2's detailed few-shot inline `[E#]` prompt boosted Pure LLM inline anchoring (`24.2% -> 57.6%`), lifted `correct_abstention_rate` to `100.0%` (`3/3`), and raised Fallback-Assisted overall pass from `72.7% -> 81.8%`, but caused `llama3.2:latest` to generate longer completions that truncated at `num_predict=1024` on `9/30` dense cases (`llm_invalid_json`), lowering Pure LLM JSON compliance from `90.3% -> 70.0%`. See Section 6.*

### 4.3 Fresh Unseen Holdout Split (`fresh_holdout_11` — 5 Strictly Disjoint Unseen Patients)

Drawn from 5 patients (`3` all-10-table + `2` partial-table) **never used** in Phase 5A or Phase 5B Run 1, covering all 11 clinical categories (including a compound drug/medication allergy + smoking history + radiology report abstention case):

| Configuration | Score Mode | Overall Pass | Factual Consistency | Citation Correctness | Inline `[E#]` Anchoring | Unsupported Claims | False Abstention (10 ans) | Correct Abstention (1 unsup) | Missing-Data Handling | Hist. Med Distinction | Patient Isolation Violations | JSON Schema Compliance | Timeout Rate | Mean / p95 Latency (ms) |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :-: | ---: | ---: | ---: |
| **V2** `llama3.2:latest` | **Pure LLM** | `63.6%` (`7/11`) | `0.6364` | `81.8%` | `63.6%` | **`0.0%`** | **`0.0%` (`0/10`)** | **`100.0%` (`1/1`)** | `81.8%` | `81.8%` | **`0`** | `80.0%` (`2` invalid JSON) | **`0.0%`** | `12,236 / 20,312` |
| **V2** `llama3.2:latest` | **Fallback-Assisted** | **`81.8%`** (`9/11`) | **`0.8182`** | **`100.0%`** | **`81.8%`** | **`0.0%`** | **`0.0%` (`0/10`)** | **`100.0%` (`1/1`)** | **`100.0%`** | **`100.0%`** | **`0`** | `80.0%` | **`0.0%`** | `12,236 / 20,312` |
| **V2** `deterministic_fallback` | System (Non-LLM) | **`100.0%`** (`11/11`) | **`1.0000`** | **`100.0%`** | **`100.0%`** | **`0.0%`** | **`0.0%` (`0/10`)** | **`100.0%` (`1/1`)** | **`100.0%`** | **`100.0%`** | **`0`** | N/A | N/A | `710 / 1,378` |

---

## 5. Local Model Comparison & Hardware Configuration Decision

| Model (Installed Locally) | Disk / Loaded Footprint | RTX 3050 6 GB Split | Phase 5A Pure LLM Pass | 33-Case Pure LLM Pass | Timeout Rate (60s) | Mean Latency | Decision |
| :--- | :---: | :---: | ---: | ---: | ---: | ---: | :--- |
| **`llama3.2:latest`** (3B, Q4_K_M) | `2.0 GB` / `2.9 GB` | **`100% GPU`** (`3,278 / 6,144 MiB`) | **`72.7%`** (V2) | `63.6%` (R1) / `57.6%` (V2) | **`0.0%`** | `3.7–12.7s` | **Keep as Default (`OLLAMA_MODEL=llama3.2:latest`)** |
| **`llama3:latest`** (8B, Q4_0) | `4.7 GB` / `5.6 GB` | **`24% CPU / 76% GPU`** (`4,177 / 6,144 MiB`) | `45.5%` (R1) | `63.6%` (R1) | **`25.8%–40.0%`** | `33.7–40.8s` (`p95 ~61s`) | **Optional higher-VRAM model** (requires >=8 GB VRAM to avoid CPU offloading & 60s timeouts) |

*Note: Two other local tags (`vennelaGenAI:latest` and `ftmodel:latest`, `2.3 GB`, identical digest) use a custom non-chat `{{ .Prompt }}` template with `temperature=0.9` baked in and were excluded from clinical JSON synthesis.*

**Decision:** Keep `llama3.2:latest` as CLARA's default local generation model because it fits 100% in 6 GB GPU VRAM alongside `nomic-embed-text:latest` (`335 MB`, `100% GPU`), achieves `0.0%` timeouts, and delivers higher Pure LLM performance on this hardware than CPU-offloaded `llama3:latest`. Operators with `>= 8 GB` GPU VRAM may optionally set `OLLAMA_MODEL=llama3:latest` in local `.env`.

---

## 6. Remaining Known Issues & Dataset Limitations

1. **JSON Output Length Truncation (`llm_invalid_json`) on Verbose Multi-Item Cases:** Asking `llama3.2:latest` to echo verbatim IDs + inline `[E#]` tags on dense 20–24 item contexts caused `10%–30%` of calls (`1/10` Phase 5A, `2/10` Fresh Holdout, `9/30` 33-case Dev) to exceed `OLLAMA_NUM_PREDICT=1024` mid-JSON and safely fall back to deterministic output. Future work should enforce a tighter item cap in `answer` (e.g., max 4 sentences / 4 `direct_database_facts`) rather than inflating `num_predict` indiscriminately.
2. **Small-Model (3B) Factual Summarization Ceiling:** Even when valid JSON is returned, `llama3.2:latest` occasionally omits exact IDs on `2/10` unseen holdout cases (`p5b_fresh_lab`, `p5b_fresh_svc` style multi-table records). Deterministic fallback remains essential as CLARA's high-reliability safety net (`100%` on both Phase 5A 11-case and Fresh Holdout 11-case).
3. **Transfer-Ahead-of-Service Ordering on `p5b_svc_d2`:** One dev case (`p5b_svc_d2`) scored `0.25` in deterministic fallback because `transfers` rows filled the first 5 summary facts ahead of `services` rows.
4. **MIMIC-IV Demo 2.2 Scope:** Demo 2.2 includes `100` de-identified patients and `22` structured `hosp/` + `icu/` tables only (**no `note/` module**: no discharge summaries, progress notes, radiology reports, or allergy/social-history tables).

---

## 7. Step 6 Full Regression, Safety & Live Smoke Verification

| Check | Command / Scope | Observed Result |
| :--- | :--- | :--- |
| Backend Pytest | `.venv\Scripts\python.exe -m pytest tests/ -v` | **74 passed, 0 failed** (`18.59s`) — includes 6 new Phase 5B grounding, allergy-router, fresh-holdout & dual-scoring tests |
| Frontend Jest | `npm --prefix frontend run test:ci` | **8/8 suites, 23/23 tests passed** (`25.40s`) |
| Frontend TypeScript | `npm --prefix frontend run typecheck` | **Exit 0** (`tsc --noEmit`) |
| Frontend ESLint | `npm --prefix frontend run lint` | **Exit 0** (`eslint .`) |
| Frontend Production Build | `npm --prefix frontend run build` | **Exit 0** (Next.js 16.4.6 compiled in `728 ms`, all 9 routes built) |
| Clinical Embeddings Integrity | `scripts/embeddings/generate_embeddings.py --status-only` | **`38,883 / 38,883` (`100.00%`) unchanged** |
| Live API, Chatbot, Isolation & Drug-Allergy Abstention | Live `http://127.0.0.1:8000` + Docker PG + local Ollama | Verified `/health`, `/health/database`, `/health/llm`, `/health/embeddings`, live `/ask` (`llama3.2:latest`), live drug-allergy abstention (`insufficient_evidence_guard`), and 2-patient isolated `/chat` + cleanup |
