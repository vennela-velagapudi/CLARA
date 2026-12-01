# CLARA — Phase 5A Report: Offline Retrieval Evaluation & Benchmarking

**Date:** 2026-12-01  
**Baseline Commit:** `7667e9f` (Phase 4C Hybrid SQL + Vector Retrieval Fusion)  
**Database:** PostgreSQL `16.16` + `pgvector 0.8.7` (`127.0.0.1:5433`, `clara_db`)  
**Dataset:** MIMIC-IV Clinical Database Demo 2.2 (`100` patients, `22` structured clinical/dictionary tables; **no `note/` module**)  
**Embeddings:** `38,883 / 38,883` (`100.00%`) `vector(768)` rows (`nomic-embed-text:latest` via local Ollama) — **verified unchanged (`38,883 -> 38,883`) before and after evaluation**  
**Local LLM:** `llama3.2:latest` via local Ollama (`ALLOW_EXTERNAL_LLM=false`)  
**Sanitized Machine-Readable Artifacts:**
- [`docs/evaluation/phase-5a-summary.json`](evaluation/phase-5a-summary.json) (committed, clinical-text-free aggregate IR, latency, per-category, and deterministic answer-quality metrics)
- `docs/evaluation/phase-5a-retrieval-results.csv` (132 sanitized rows: 33 cases × 4 retrieval configs; generated locally by `scripts/evaluation/run_evaluation.py` and intentionally excluded from Git by the repository's global `*.csv` privacy guardrail)

> **Important Scope & Clinical Disclaimer:** This document reports an **offline engineering evaluation** of retrieval accuracy, latency, grounding hygiene, and system robustness over MIMIC-IV Demo 2.2 structured records. **This is NOT clinical validation** and does not establish diagnostic accuracy, clinical safety in live patient care, or regulatory fitness.
>
> **Privacy Guarantee:** Zero patient-level clinical text, diagnoses, drug names, laboratory values, or generated narratives are exported to Git or printed in this report. The full SQL-derived `eval_dataset.json` resides exclusively in local gitignored storage (`data/evaluation/`).

---

## 1. Evaluation Methodology

### 1.1 Reproducible SQL-Derived Evaluation Dataset (`scripts/evaluation/dataset_builder.py`)
We deterministically constructed **33 evaluation cases** (`30` answerable, `3` unanswerable) spanning **all 11 required clinical categories** (`3` cases per category) across a deterministic cohort of **`9` distinct patients** from `clara_db` (6 multi-domain patients populated across all 10 embedded tables plus 3 partial-table patients with genuine zero-row clinical domains):

| # | Category | Cases | Answerable | Expected Auto Mode | SQL Ground-Truth Construction |
| :-: | :--- | :-: | :-: | :---: | :--- |
| 1 | `admissions` | 3 | Yes | `sql` / `hybrid` | Exact `admissions:<hadm_id>` rows (`ORDER BY admittime DESC`, limit 12) |
| 2 | `diagnoses_procedures` | 3 | Yes | `hybrid` | Exact `diagnoses_icd:<hadm_id>:<seq_num>`, `procedures_icd`, and `icu_procedureevents` rows |
| 3 | `medications` | 3 | Yes | `hybrid` | Exact `prescriptions:<prescription_id>` rows; flags historical-medication disclaimer check |
| 4 | `labs_and_trends` | 3 | Yes | `hybrid` | Exact recent `labevents:<labevent_id>` rows **plus** matching Phase 4B `labevents:<subject_id>:<itemid>` longitudinal summary keys |
| 5 | `icu_stays` | 3 | Yes | `sql` / `hybrid` | Exact `icustays:<stay_id>` rows |
| 6 | `microbiology` | 3 | Yes | `hybrid` | Exact `microbiologyevents:<microevent_id>` rows |
| 7 | `service_transitions` | 3 | Yes | `hybrid` | Exact `services:<hadm_id>:<transfertime>:<curr_service>` and `transfers:<transfer_id>` rows |
| 8 | `longitudinal_history` | 3 | Yes | `hybrid` | Multi-table union across `patients`, `admissions`, `diagnoses_icd`, `prescriptions`, `icustays`, `services` |
| 9 | `semantic_clinical_concepts` | 3 | Yes | `hybrid` | Synthetic organ-system questions (`renal`, `cardiac`, `respiratory`) with **no literal SQL table keywords**; ground truth dynamically resolved via SQL lexicon matches against real patient `diagnoses_icd` and `labevents` |
| 10 | `missing_unavailable_info` | 3 | Yes | `sql` | Exact `patients:<subject_id>:coverage` record-coverage audit + SQL-verified empty domain names |
| 11 | `unsupported_clinical_notes` | 3 | **No** | `none` | Empty ground truth (`[]`); asks for discharge summaries, radiology reports, progress notes, and allergies absent from Demo 2.2 |

### 1.2 Relevance-Label Methodology & Ground-Truth Limitations
1. **Binary Record-Level Relevance (`rel ∈ {0, 1}`):** A retrieved `RankedEvidenceItem` is judged relevant if its canonical `(source_table, source_record_id)` tuple belongs to the SQL-derived ground-truth set `G` for that patient and question.
2. **Separation of Answerable vs. Unanswerable Cases:** Ranking metrics (`Precision@5`, `Recall@5`, `MRR`, `nDCG@5`, `Evidence Coverage`) are computed strictly over the **30 answerable cases** (`|G| > 0`). The **3 unanswerable clinical-note cases** (`|G| = 0`) are evaluated separately via **Abstention Accuracy** (`executed_mode == "none"` or zero returned evidence) so unanswerable queries do not distort IR ranking averages.
3. **Known `labevents` Granularity Difference:** SQL `get_recent_labs()` retrieves individual `labevent_id` rows, whereas Phase 4B `clinical_embeddings` stores patient-level longitudinal summaries keyed by `subject_id:itemid` (to keep index size bounded across 107k raw lab events). Ground truth for `labs_and_trends` includes both keys so neither retrieval leg is unfairly penalized, though `Recall@5` naturally caps below `0.21` when `|G| = 24` and `k = 5`.
4. **Known SQL-Only Table Asymmetry:** `patients` (demographics/coverage) and `transfers` are structured relational tables intentionally excluded from Phase 4B embeddings (`10` embedded tables). Therefore `vector_only` cannot retrieve `patients:<sid>:coverage` or `transfers` rows by design—this is an expected architectural property reflected transparently in the metrics.
5. **Ceiling Effect on `Recall@5`:** For broad multi-domain or 12-item domains (`|G| ∈ [9, 26]`), the mathematical upper bound of `Recall@5` is `5 / |G|` (e.g., `0.4167` when `|G| = 12` and `0.1923` when `|G| = 26`). `Precision@5`, `MRR`, `nDCG@5`, and `Evidence Coverage` must therefore be interpreted alongside `Recall@5`.

---

## 2. Retrieval Method Comparison (33 Cases × 4 Configurations)

Evaluated with production Phase 4C settings (`top_k=10`, `sql_limit_per_domain=12`, `similarity_threshold=0.35`, `sql_weight=0.65`, `vector_weight=0.35`, `overlap_bonus=0.10`) after a single non-scored embedding warmup call:

| Metric | `sql_only` (forced) | `vector_only` (forced) | `hybrid` (forced) | `auto_routed` (production default) |
| :--- | ---: | ---: | ---: | ---: |
| **Precision@5** (30 answerable) | `0.7933` | `0.2867` | `0.7467` | **`0.8533`** |
| **Recall@5** (30 answerable) | `0.4006` | `0.1732` | **`0.4325`** | **`0.4325`** |
| **MRR** (30 answerable) | `0.8315` | `0.3931` | **`0.9370`** | **`0.9370`** |
| **nDCG@5** (30 answerable) | `0.7990` | `0.3185` | **`0.8878`** | **`0.8878`** |
| **Evidence Coverage** (table-level) | `0.9167` | `0.6056` | **`0.9500`** | **`0.9500`** |
| **Duplicate Evidence Rate** | **`0.0000`** | **`0.0000`** | **`0.0000`** | **`0.0000`** |
| **Empty Retrieval Rate (answerable)** | **`0.0000`** | `0.1000` | **`0.0000`** | **`0.0000`** |
| **Abstention Accuracy (unanswerable)** | `0.0000`* | `0.0000`* | `0.0000`* | **`1.0000`** (`3/3`) |
| **Patient Isolation Violations** | **`0`** | **`0`** | **`0`** | **`0`** |
| **Auto-Router Mode Accuracy** | — | — | — | **`1.0000`** (`33/33`) |

*\*Forced `sql_only`, `vector_only`, and `hybrid` intentionally override the query router's `none` guard to test each retrieval engine in isolation; production `auto_routed` achieved `100%` (`3/3`) abstention on unsupported clinical notes.*

### 2.1 Stage-Level Latency Comparison (ms)

| Configuration | SQL Mean / p50 / p95 | Vector Embed Mean / p50 / p95 | `pgvector` Search Mean / p50 / p95 | Fusion Mean / p50 / p95 | **Total Mean / p50 / p95** |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `sql_only` | `68.85 / 33.04 / 243.66` | `0.00 / 0.00 / 0.00` | `0.00 / 0.00 / 0.00` | `0.13 / 0.06 / 0.54` | **`94.70 / 63.73 / 267.16`** |
| `vector_only` | `0.00 / 0.00 / 0.00` | `880.19 / 415.73 / 2212.28` | `47.10 / 23.70 / 118.52` | `0.06 / 0.04 / 0.16` | `958.30 / 503.68 / 2338.95` |
| `hybrid` | `65.97 / 36.45 / 229.35` | `354.22 / 333.53 / 460.66` | `15.72 / 13.16 / 29.30` | `0.15 / 0.07 / 0.31` | `465.78 / 458.89 / 633.06` |
| `auto_routed` | `68.88 / 37.26 / 267.63` | `260.81 / 329.77 / 436.42` | `7.71 / 8.01 / 18.88` | `0.17 / 0.10 / 0.69` | **`367.75 / 408.62 / 701.26`** |

Key latency takeaways:
- **PostgreSQL `pgvector` HNSW search itself is fast (`p50 = 8.0–23.7 ms`)** across `38,883` 768-dim vectors.
- **Local Ollama query embedding (`nomic-embed-text:latest`) accounts for ~75–92% of vector latency** (`p50 ≈ 330–416 ms`), with occasional CPU-scheduling spikes on early queries (`p95 = 2212 ms` during `vector_only`).
- **Evidence fusion & deduplication overhead is negligible (`p50 ≤ 0.10 ms`)**.
- **`auto_routed` cuts mean total latency by `21%` vs. forced `hybrid` (`367.8 ms` vs `465.8 ms`) and `62%` vs. `vector_only` (`958.3 ms`)** by skipping embeddings on exact factual counts, missing-data audits, and unsupported note guards!

### 2.2 Per-Category Retrieval Breakdown (`P@5` / `MRR` / `Coverage`)

| Category | `sql_only` (`P@5 / MRR / Cov`) | `vector_only` (`P@5 / MRR / Cov`) | `hybrid` (`P@5 / MRR / Cov`) | `auto_routed` (`P@5 / MRR / Cov`) | Key Takeaway |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `admissions` | `1.00 / 1.00 / 1.00` | `0.67 / 0.67 / 0.67` | `1.00 / 1.00 / 1.00` | **`1.00 / 1.00 / 1.00`** | Exact SQL dominates (`188.5 ms` auto vs `447.4 ms` hybrid) |
| `diagnoses_procedures` | `0.93 / 1.00 / 1.00` | `0.00 / 0.00 / 0.50` | `0.93 / 1.00 / 1.00` | **`0.93 / 1.00 / 1.00`** | Generic domain questions have low vector cosine similarity vs exact SQL |
| `medications` | `1.00 / 1.00 / 1.00` | `0.00 / 0.00 / 0.67` | `1.00 / 1.00 / 1.00` | **`1.00 / 1.00 / 1.00`** | Exact SQL ensures 100% prescription precision |
| `labs_and_trends` | `1.00 / 1.00 / 1.00` | `0.13 / 0.33 / 1.00` | `1.00 / 1.00 / 1.00` | **`1.00 / 1.00 / 1.00`** | SQL guarantees most-recent lab ordering |
| `icu_stays` | `0.80 / 0.83 / 1.00` | `0.47 / 1.00 / 1.00` | `0.47 / 1.00 / 1.00` | **`0.73 / 1.00 / 1.00`** | Hybrid raises MRR `0.83 -> 1.00` and nDCG@5 `0.88 -> 1.00` |
| `microbiology` | `0.67 / 0.67 / 0.67` | `0.13 / 0.17 / 1.00` | `0.67 / 0.67 / 1.00` | **`0.67 / 0.67 / 1.00`** | Vector rescued `micro_03` coverage (`0.67 -> 1.00`, see Section 5.1) |
| `service_transitions` | `1.00 / 1.00 / 1.00` | `0.53 / 0.71 / 0.50` | `1.00 / 1.00 / 1.00` | **`1.00 / 1.00 / 1.00`** | SQL required for `transfers` (not embedded) |
| `longitudinal_history` | `0.53 / 0.78 / 1.00` | `0.20 / 0.28 / 0.22` | **`0.67 / 1.00 / 1.00`** | **`0.67 / 1.00 / 1.00`** | Hybrid boosts broad handoff P@5 (`0.53 -> 0.67`), MRR (`0.78 -> 1.00`), nDCG@5 (`0.51 -> 0.74`) |
| `semantic_clinical_concepts` | `0.00 / 0.04 / 0.50` | **`0.73 / 0.78 / 0.50`** | `0.53 / 0.70 / 0.50` | `0.53 / 0.70 / 0.50` | **Clear empirical win for vector search:** SQL fails (`P@5=0.00`) when no table keyword is named; semantic retrieval jumps to `0.53–0.73` P@5 and `0.70–0.78` MRR |
| `missing_unavailable_info` | **`1.00 / 1.00 / 1.00`** | `0.00 / 0.00 / 0.00` | `0.20 / 1.00 / 1.00` | **`1.00 / 1.00 / 1.00`** | Auto-routing prevents vector dilution (`P@5` stays `1.00` vs `0.20` forced hybrid) |
| `unsupported_clinical_notes` | Abstain `0.00` | Abstain `0.00` | Abstain `0.00` | **Abstain `1.00` (`17.1 ms`)** | Auto-router guards absent `note/` module with zero retrieval noise |

---

## 3. Deterministic Answer Quality Evaluation (`scripts/evaluation/answer_evaluator.py`)

We evaluated **11 stratified cases** (1 representative case from every single category) through `ClinicianQAService.answer_question()` in `auto` mode under both **`deterministic_fallback` (`use_llm=False`)** and **`ollama_local` (`use_llm=True`, `llama3.2:latest`)** using **6 purely deterministic checks** (no LLM-as-sole-judge):

| Deterministic Check | `deterministic_fallback` (`use_llm=False`) | `ollama_local` (`llama3.2:latest`, `use_llm=True`) |
| :--- | ---: | ---: |
| **Patient Isolation Pass Rate** | **`100.0%` (`11/11`)** | **`100.0%` (`11/11`)** |
| **Historical vs. Current Medication Distinction** | **`100.0%` (`11/11`)** | **`100.0%` (`11/11`)** |
| **Missing-Data Handling Rate** | **`100.0%` (`11/11`)** | **`100.0%` (`11/11`)** |
| **Citation Correctness Rate** | `90.9%` (`10/11`) | `90.9%` (`10/11`) |
| **No Unsupported Claims Rate** | `90.9%` (`10/11`) | `90.9%` (`10/11`) |
| **Insufficient-Evidence Behavior Accuracy** | **`100.0%` (`11/11`)** | `72.7%` (`8/11` — 3 false abstentions on answerable cases) |
| **Factual Consistency Pass Rate (Mean Score)** | **`100.0%` (`0.9659`)** | `54.5%` (`0.4773`) |
| **Overall Deterministic Pass Rate (All Checks)** | **`90.9%` (`10/11`)** | `54.5%` (`6/11`) |
| **Mean End-to-End Latency** | **`327.8 ms`** | `5,795.6 ms` |

### Why Deterministic Evaluation Beats LLM-Only Judging
Using deterministic token anchoring, strict allowlist reference parsing, and explicit regex red-flag guards revealed two concrete flaws that an LLM judge commonly overlooks: (1) inline `[source_reference]` drift after context truncation on `long_01`, and (2) `llama3.2:latest` (3B) false abstentions (`answer_status="insufficient_evidence"`) on answerable medication/lab/longitudinal cases despite `22–24` valid DB records. No external or local LLM judge was relied upon as a primary metric.

---

## 4. Security & Robustness Verification (`tests/test_phase5a_evaluation.py`)

All **10 required failure and security scenarios** are automated and verified in `tests/test_phase5a_evaluation.py`:

| # | Scenario | Observed System Behavior | Status |
| :-: | :--- | :--- | :---: |
| 1 | Cross-patient evidence leakage | Blocked at SQL `WHERE`, `pgvector` `WHERE subject_id = :sid`, fusion `ValueError` guard, context builder `ValueError` guard, and `0` violations across all 132 benchmark runs | **PASS** |
| 2 | Invalid & unknown patient IDs | `0`, `-10`, `"abc"` -> HTTP `422`; unknown `999999999` -> HTTP `404` on `/retrieve` & `/ask` | **PASS** |
| 3 | Empty evidence | Patient with 0 matching records returns HTTP `200`, `answer_status="insufficient_evidence"`, `evidence=[]` | **PASS** |
| 4 | Unsupported radiology & discharge-summary queries | Router fixed in Phase 5A to also strip framing verbs (`"Summarize the discharge summary from this admission"`); returns `mode="none"`, `insufficient_evidence_guard`, `cited_references=[]` | **PASS** |
| 5 | Ollama unavailable (`ConnectError`) | Falls back deterministically (HTTP `200`, `generation_mode="deterministic_fallback"`) with verified facts & citations | **PASS** |
| 6 | Embedding provider unavailable (`LLMServiceError`) | Degrades gracefully to SQL (HTTP `200`) with non-null `vector_fallback_reason` | **PASS** |
| 7 | Vector retrieval DB failure (`OperationalError`) | Caught inside `_run_vector_retrieval`; returns SQL evidence with `vector_fallback_reason="pgvector search failed (OperationalError)."` | **PASS** |
| 8 | SQL retrieval DB failure (`OperationalError`) | Returns safe structured HTTP `503` (`error="database_error"`) leaking zero SQL queries, stack traces, or clinical text | **PASS** |
| 9 | Context truncation (`max_items` & `max_context_chars`) | Strictly bounds serialized payload (`<= max_context_chars`) and sets `context_truncated=True` | **PASS** |
| 10 | Malformed LLM output (broken JSON / schema mismatch) | Caught by Pydantic validation; falls back deterministically to verified PostgreSQL facts | **PASS** |

---

## 5. Observed Failures, Limitations & Actionable Recommendations

### Observed Failure Modes (Honest Findings)
1. **Inline Reference Drift Under Context Truncation (`long_01` — both fallback and LLM):** When broad longitudinal retrieval (`80+` records) is truncated to `max_items=24` in `build_evidence_context()`, `direct_database_facts[:8]` still retains facts assembled pre-truncation whose `[source_reference]` tags were evicted from `selected_evidence` (`invalid_inline_refs=7` in fallback, `3` in Ollama).
2. **`full_handoff` Overriding `microbiology` (`micro_03`):** The question *"Summarize this patient's microbiology test and susceptibility history"* matched `"Summarize"` -> `full_handoff`, whose `FULL_HANDOFF_DOMAINS` list did not include `microbiology`. SQL-only missed `microbiologyevents` (`coverage=0.0`), while `hybrid`/`auto_routed` recovered `microbiologyevents` via `pgvector` (`coverage=1.0`).
3. **3B Local LLM (`llama3.2:latest`) Over-Conservative Abstention (`med_01`, `lab_01`, `long_01`):** On `3/10` answerable cases, `llama3.2:latest` returned `answer_status="insufficient_evidence"` even though `22–24` verified DB records were supplied, likely over-reacting to `notes_module_available: false` and `missing_or_unavailable_information` notices inside the prompt JSON.
4. **Low Specific-ID Echoing in Free-Form LLM Prose (`adm_01`, `svc_01`):** `llama3.2:latest` accurately cited valid `source_reference` entries (`citation_correctness_pass=True`) but paraphrased without repeating specific `hadm_id` / service codes in prose, reducing deterministic token-anchoring scores (`0.25`).
5. **Local CPU Embedding Latency (`nomic-embed-text:latest`):** Query embedding takes `~330–416 ms` median (`p95` up to `2.2 s` under CPU contention), dominating hybrid retrieval latency compared to `pgvector` HNSW search (`8–24 ms`).

### Prioritized Recommendations for Phase 5B
1. **Filter `direct_database_facts` Post-Truncation:** Inside `backend/retrieval/evidence_context.py`, filter `direct_database_facts` to only facts referencing `selected_evidence` keys (immediately eliminates the `long_01` `invalid_inline_refs` failure, lifting deterministic fallback pass rate to `100%`).
2. **Preserve Domain Specificity When `"Summarize"` Appears:** In `backend/retrieval/query_router.py`, include `microbiology` in `FULL_HANDOFF_DOMAINS` (or only trigger `full_handoff` when no single specific domain like `microbiology` was requested).
3. **Refine Local LLM Prompt & Evaluate Larger Local Models:** Separate `notes_module_available: false` into system instructions rather than repeating it inside every `ranked_evidence` JSON payload (reducing false `insufficient_evidence` triggers on 3B models), and benchmark 7B–8B local Ollama models (e.g., `llama3.1:8b` or `qwen2.5:7b`) on the identical Phase 5A suite.
4. **Add Small In-Memory LRU Query-Embedding Cache:** Caching normalized clinician query strings -> 768-dim embeddings in memory (strictly non-clinical query text, bounded size) can reduce repeated query latency from `~370 ms` to `< 30 ms`.
5. **Preserve Dataset Limitations Transparently:** Continue prohibiting any assumption of clinical notes until an authorized full MIMIC-IV `note/` module is integrated and re-benchmarked.

---

## 6. Full Regression & Build Verification

| Verification Step | Observed Result |
| :--- | :--- |
| `.venv\Scripts\python.exe -m pytest tests/ -v` | **68 passed, 0 failed** (all prior phases + 6 new Phase 5A test groups) |
| `npm --prefix frontend run test:ci` | **8/8 suites, 23/23 tests passed** |
| `npm --prefix frontend run typecheck` | **Exit 0** (`tsc --noEmit`) |
| `npm --prefix frontend run lint` | **Exit 0** (`eslint .`) |
| `npm --prefix frontend run build` | **Exit 0** (Next.js 16.4.6 production build, all 9 routes built) |
| `clinical_embeddings` integrity check | **`38,883 / 38,883` (`100.00%`) unchanged** |
