# CLARA — Dataset Documentation (MIMIC-IV Clinical Database Demo 2.2)

## 1. Dataset Overview & Governance

- **Active Dataset:** **MIMIC-IV Clinical Database Demo 2.2** (`mimic-iv-clinical-database-demo-2.2`), downloaded separately to a local directory outside this Git repository. CLARA intentionally targets this demo cohort (`100` patients) for local development and validation rather than assuming access to the full MIMIC-IV release.
- **Storage Policy:** Raw dataset files MUST remain outside the repository (never copied into `data/` or committed to Git). Local cleaned Parquet outputs reside under `data/processed/` (Git-ignored).
- **Privacy, Licensing & DUA Compliance:**
  - All work with MIMIC-IV must comply with the applicable PhysioNet / MIMIC Data-Use Agreement (DUA) and source license terms (`LICENSE.txt`, `README.txt`, `SHA256SUMS.txt` retained in the local source directory).
  - Downloading via Kaggle does **not** automatically grant permission for dataset redistribution or external third-party AI processing.
  - Raw and processed patient-level records, clinical values, and text fields must never be uploaded to GitHub, transmitted to external AI APIs, exposed to coding agents, or printed in logs/reports.
- **Clinical Notes Availability (`note/` module absent):** MIMIC-IV Clinical Database Demo 2.2 contains `hosp/` and `icu/` modules only and **does not include a `note/` module** (no discharge summaries or radiology reports). Consequently, note-based clinical RAG retrieval is **not currently available or implemented**; the architecture remains ready for future authorized clinical-note integration.
- **No-Assumptions Policy:** Table names, directory structures, column headers, and data types vary across MIMIC-IV releases. CLARA verifies every table and column against the actual local metadata inventory before cleaning or modeling.

---

## 2. Metadata-Only Audit Workflow

Phase 0 provides [`scripts/inspect_dataset.py`](../scripts/inspect_dataset.py) to inspect any external local MIMIC-IV directory without exposing patient-level records.

### Command

```powershell
python scripts/inspect_dataset.py "<EXTERNAL_DATASET_DIR>" --output-dir data/audit
```

### What the Script Inspects (Metadata Only)
- Available files and relative directory layout
- File extensions (including compound extensions such as `.csv.gz`)
- File sizes (bytes and human-readable units)
- CSV / CSV.GZ column headers
- Inferred column data types (`integer`, `float`, `boolean`, `datetime`, `string`, `empty`)
- Exact row counts
- Per-column missing-value counts and percentages
- Exact duplicate-row counts (with a configurable row/memory safety limit for very large tables)
- Presence of key relational identifier **column names** (`subject_id`, `hadm_id`, `stay_id`) without reading or outputting any identifier values

### Outputs
- `data/audit/dataset_inventory.json` (gitignored, machine-readable metadata inventory)
- `data/audit/dataset_inventory.md` (gitignored, human-readable metadata summary)

---

## 3. Audited Dataset Metadata Summary

> *Metadata-only summary derived from running `scripts/inspect_dataset.py` against the local external directory `mimic-iv-clinical-database-demo-2.2`. Contains zero patient records, zero clinical values, and zero free-text notes. Full per-column inventory is stored locally (gitignored) in `data/audit/dataset_inventory.json` and `data/audit/dataset_inventory.md`.*

### 3.1 High-Level Inventory

| Metric | Observed Value |
| :--- | :--- |
| **Dataset Directory Name** | `mimic-iv-clinical-database-demo-2.2` |
| **Total Files** | 35 (32 `.csv`, 3 `.txt`) |
| **Total Size** | 128.49 MB (134,734,986 bytes) |
| **Total Tabular Rows** | 1,398,600 |
| **Exact Duplicate Rows** | 0 across all 32 CSV tables |
| **Modules Present** | `hosp/` (22 tables), `icu/` (9 tables), root `demo_subject_id.csv` (1 table), plus `LICENSE.txt`, `README.txt`, `SHA256SUMS.txt` |
| **Dedicated Clinical Notes Module (`note/`)** | **Not present** in this release |

### 3.2 Audited Tables Overview

| Module | Table | Size | Rows | Columns | Key Columns Present |
| :--- | :--- | ---: | ---: | ---: | :--- |
| root | `demo_subject_id.csv` | 911 B | 100 | 1 | `subject_id` |
| `hosp` | `patients.csv` | 3.49 KB | 100 | 6 | `subject_id` |
| `hosp` | `admissions.csv` | 46.26 KB | 275 | 16 | `subject_id`, `hadm_id` |
| `hosp` | `transfers.csv` | 99.60 KB | 1,190 | 7 | `subject_id`, `hadm_id`, `transfer_id` |
| `hosp` | `services.csv` | 13.87 KB | 319 | 5 | `subject_id`, `hadm_id` |
| `hosp` | `diagnoses_icd.csv` | 125.63 KB | 4,506 | 5 | `subject_id`, `hadm_id` |
| `hosp` | `procedures_icd.csv` | 28.15 KB | 722 | 6 | `subject_id`, `hadm_id` |
| `hosp` | `drgcodes.csv` | 31.90 KB | 454 | 7 | `subject_id`, `hadm_id` |
| `hosp` | `hcpcsevents.csv` | 3.80 KB | 61 | 6 | `subject_id`, `hadm_id` |
| `hosp` | `labevents.csv` | 11.70 MB | 107,727 | 16 | `subject_id`, `hadm_id` |
| `hosp` | `microbiologyevents.csv` | 638.84 KB | 2,899 | 25 | `subject_id`, `hadm_id` |
| `hosp` | `omr.csv` | 119.55 KB | 2,964 | 5 | `subject_id` |
| `hosp` | `prescriptions.csv` | 2.98 MB | 18,087 | 21 | `subject_id`, `hadm_id` |
| `hosp` | `pharmacy.csv` | 3.24 MB | 15,306 | 27 | `subject_id`, `hadm_id` |
| `hosp` | `emar.csv` | 4.99 MB | 35,835 | 12 | `subject_id`, `hadm_id` |
| `hosp` | `emar_detail.csv` | 6.90 MB | 72,018 | 33 | `subject_id` |
| `hosp` | `poe.csv` | 4.24 MB | 45,154 | 12 | `subject_id`, `hadm_id` |
| `hosp` | `poe_detail.csv` | 230.46 KB | 3,795 | 5 | `subject_id` |
| `hosp` | `provider.csv` | 276.92 KB | 40,508 | 1 | — |
| `hosp` | `d_icd_diagnoses.csv` | 8.44 MB | 109,775 | 3 | — |
| `hosp` | `d_icd_procedures.csv` | 7.00 MB | 85,257 | 3 | — |
| `hosp` | `d_hcpcs.csv` | 3.18 MB | 89,200 | 4 | — |
| `hosp` | `d_labitems.csv` | 62.07 KB | 1,622 | 4 | — |
| `icu` | `icustays.csv` | 21.77 KB | 140 | 8 | `subject_id`, `hadm_id`, `stay_id` |
| `icu` | `chartevents.csv` | 61.70 MB | 668,862 | 11 | `subject_id`, `hadm_id`, `stay_id`, `caregiver_id` |
| `icu` | `datetimeevents.csv` | 1.59 MB | 15,280 | 10 | `subject_id`, `hadm_id`, `stay_id`, `caregiver_id` |
| `icu` | `inputevents.csv` | 5.10 MB | 20,404 | 26 | `subject_id`, `hadm_id`, `stay_id`, `caregiver_id` |
| `icu` | `ingredientevents.csv` | 4.28 MB | 25,728 | 17 | `subject_id`, `hadm_id`, `stay_id`, `caregiver_id` |
| `icu` | `outputevents.csv` | 789.02 KB | 9,362 | 9 | `subject_id`, `hadm_id`, `stay_id`, `caregiver_id` |
| `icu` | `procedureevents.csv` | 267.49 KB | 1,468 | 22 | `subject_id`, `hadm_id`, `stay_id`, `caregiver_id` |
| `icu` | `d_items.csv` | 359.99 KB | 4,014 | 9 | — |
| `icu` | `caregiver.csv` | 89.02 KB | 15,468 | 1 | `caregiver_id` |

### 3.3 Key Structural Findings for Phase 1 Planning

1. **Uncompressed CSV format:** This local Kaggle copy contains uncompressed `.csv` files rather than `.csv.gz` archives. Phase 1 loaders should support both `.csv` and `.csv.gz`.
2. **Nullable `hadm_id` in outpatient/ED-adjacent `hosp` tables:** `hadm_id` is absent in 26.38% of `hosp/labevents.csv` (28,420 rows), 33.49% of `hosp/microbiologyevents.csv` (971 rows), 2.81% of `hosp/emar.csv` (1,006 rows), and 4.54% of `hosp/transfers.csv` (54 rows). Phase 1 foreign-key design must allow nullable `hadm_id` on these tables so non-inpatient longitudinal records are preserved.
3. **ICU relational completeness:** All 7 clinical event/stay tables under `icu/` have 0% missingness on `subject_id`, `hadm_id`, and `stay_id`.
4. **Column naming & identifier typing nuances:**
   - `icu/procedureevents.csv` uses uppercase `ORIGINALAMOUNT` and `ORIGINALRATE`, whereas `icu/inputevents.csv` and `icu/ingredientevents.csv` use lowercase `originalamount` and `originalrate`.
   - Code columns such as `hosp/drgcodes.csv:drg_code` and `hosp/prescriptions.csv:ndc` should be stored as text identifiers in PostgreSQL rather than floating-point numbers to preserve formatting.
5. **100%-missing columns in the demo cohort:** `hosp/microbiologyevents.csv:quantity`, `hosp/pharmacy.csv:expirationdate`, and `hosp/pharmacy.csv:fill_quantity` are completely empty in this cohort and must remain explicitly nullable rather than imputed.
6. **Unstructured clinical text availability:** No `note/` module (e.g., discharge summaries or radiology reports) is included in `mimic-iv-clinical-database-demo-2.2`. Available short text/comment fields include `hosp/labevents.csv:comments` (18,454 non-null) and `hosp/microbiologyevents.csv:comments` (2,088 non-null), alongside coded clinical descriptions. Phase 2 hybrid retrieval should prioritize SQL for structured records and support `pgvector` embeddings for available clinical comment/text fields as well as optional future `MIMIC-IV-Note` ingestion.

---

## 4. Phase 1 Cleaning Pipeline Status (Completed)

Phase 1 preprocessing and validation have been implemented under [`scripts/data_cleaning/`](../scripts/data_cleaning/) (CLI entrypoint: [`scripts/clean_dataset.py`](../scripts/clean_dataset.py)):

- **Selected Tables:** 22 of 32 audited CSV tables covering CLARA's 10 core clinical domains (`1,091,288` source rows -> `1,091,288` cleaned rows; `0` duplicates removed; `0` hard-quarantined rows).
- **Excluded Tables:** 10 of 32 tables (`307,312` rows) excluded with explicit justifications in [`docs/data-cleaning-report.md`](data-cleaning-report.md).
- **Entirely Empty Columns Excluded:** `hosp/microbiologyevents.csv:quantity`, `hosp/pharmacy.csv:expirationdate`, and `hosp/pharmacy.csv:fill_quantity`.
- **Schema & Code Corrections Verified:**
  - `icu/procedureevents.csv` uppercase `ORIGINALAMOUNT` and `ORIGINALRATE` normalized to lowercase `originalamount` and `originalrate` (`float64`).
  - Clinical code columns (`icd_code`, `drg_code`, `ndc`, `gsn`, `formulary_drug_cd`, `emar_id`, `poe_id`) preserved verbatim as strings with leading zeros intact.
  - Nullable `hadm_id` records preserved as nullable `Int64` in `labevents`, `microbiologyevents`, `emar`, and `transfers`.
  - Missing numeric clinical measurements preserved strictly as `NULL`/`NaN` (verified zero-imputation safeguard across all tables).
  - Real EHR order-cancellation anomalies (`stoptime < starttime` in `prescriptions` and `pharmacy`) retained with explicit boolean quality flags rather than silently discarded.
- **Outputs:** 22 Snappy-compressed Parquet files under local Git-ignored `data/processed/` (`14.82 MB`), machine-readable summary under local Git-ignored `data/audit/cleaning_summary.json`, and full documentation in [`docs/data-cleaning-report.md`](data-cleaning-report.md).

---

## 5. Phase 2 PostgreSQL Database Integration (Completed)

All 22 cleaned Parquet datasets (`1,091,288` total clinical and dictionary rows) are integrated into a local PostgreSQL 16 database (`clara_db`) via SQLAlchemy 2.0, Alembic migrations (`0001_initial_mimic_iv`), and the reproducible ingestion pipeline under [`scripts/database/`](../scripts/database/):

- **Schema & Migrations:** [`backend/db/models.py`](../backend/db/models.py) and [`alembic/versions/0001_initial_mimic_iv_schema.py`](../alembic/versions/0001_initial_mimic_iv_schema.py) define all 22 clinical/dictionary tables plus the future-ready `clinical_embeddings` table (`23` tables total).
- **Safe Local Setup & Reset:** Credentials are stored strictly in local Git-ignored `.env` (modeled on [`.env.example`](../.env.example)), PostgreSQL data files stay outside the Git repository, and [`scripts/database/reset_db.py`](../scripts/database/reset_db.py) resets only localhost development instances via Alembic.
- **`pgvector` & Notes Status:** MIMIC-IV Demo 2.2 has no `note/` module, so zero embeddings are generated in Phase 2. On native Windows PostgreSQL 16 without bundled `pgvector`, `clinical_embeddings` remains schema-compatible via `DOUBLE PRECISION[]` and ready for `CREATE EXTENSION vector` upgrade once `pgvector` is installed (e.g., via Docker `pgvector/pgvector:pg16`, WSL2 `postgresql-16-pgvector`, or Windows `pgvector` binaries).
- **Validation Report:** Full actual row-count reconciliation, constraint checks, indexes, and `pgvector` inspection results are documented in [`docs/database-validation-report.md`](database-validation-report.md).
- **Next Phase (Phase 3 — Not Yet Started):** FastAPI backend, patient-scoped structured SQL retrieval services, local Ollama synthesis with source citations, and deterministic fallback.
