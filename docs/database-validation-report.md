# CLARA — Phase 2 Database Validation Report

> **Privacy & Accuracy Notice:** Generated directly from live PostgreSQL validation queries against `clara_db`. Contains aggregate row counts, schema constraints, index metadata, and verification results only. Zero patient-level clinical records or credentials are included.

---

## 1. Environment & Connection Summary

- **Generated (UTC):** `2026-11-30T17:31:28.120449+00:00`
- **PostgreSQL Server:** `PostgreSQL 16.16, compiled by Visual C++ build 1944, 64-bit`
- **Database / User:** `clara_db` / `clara_user`
- **Alembic Revision:** `0001_initial_mimic_iv`
- **Dataset Integrated:** MIMIC-IV Clinical Database Demo 2.2 (`22` cleaned Parquet tables -> `22` clinical/dictionary tables + `1` future-ready `clinical_embeddings` table = `23` tables)
- **`pgvector` Extension Status:** Not available on this PostgreSQL server installation — `clinical_embeddings` uses `DOUBLE PRECISION[]` placeholder column and is ready for upgrade when `pgvector` is installed.
- **`clinical_embeddings.embedding` Column Type:** `_float8` (`0` rows — no embeddings generated in Phase 2; no `note/` module exists in MIMIC-IV Demo 2.2)

---

## 2. Automated Validation Checklist (10 / 10 Core Checks)

| # | Validation Check | Observed Status |
| ---: | :--- | :--- |
| 1 | All 23 expected tables exist (`22` clinical + `clinical_embeddings`) | PASSED |
| 2 | Database row counts match cleaned Parquet files (`1,091,288` / `1,091,288`) | PASSED |
| 3 | Primary-key constraints enforced (duplicate insert rejected) | PASSED |
| 4 | Foreign-key constraints enforced (orphan insert rejected) | PASSED |
| 5 | Nullable identifiers (`hadm_id`) remain nullable and preserved | PASSED |
| 6 | Medical & drug codes preserve text dtype and leading zeros | PASSED |
| 7 | Patient-scoped queries isolate records strictly by `subject_id` | PASSED |
| 8 | Re-running ingestion creates zero duplicate records | PASSED |
| 9 | Failed/aborted transactions roll back cleanly | PASSED |
| 10 | `pgvector` availability accurately inspected and reported | PASSED |

**Overall Phase 2 Validation:** `PASSED`

---

## 3. Row-Count Reconciliation (Parquet vs. PostgreSQL)

| Table | Primary Key | Parquet Rows | PostgreSQL Rows | Match | FKs | Secondary Indexes |
| :--- | :--- | ---: | ---: | :--- | ---: | ---: |
| `admissions` | `hadm_id` | 275 | 275 | Yes | 1 | 1 |
| `clinical_embeddings` | `embedding_id` | *(future vector table)* | 0 | N/A (0 rows) | 3 | 4 |
| `d_icd_diagnoses` | `icd_code`, `icd_version` | 109,775 | 109,775 | Yes | 0 | 0 |
| `d_icd_procedures` | `icd_code`, `icd_version` | 85,257 | 85,257 | Yes | 0 | 0 |
| `d_items` | `itemid` | 4,014 | 4,014 | Yes | 0 | 0 |
| `d_labitems` | `itemid` | 1,622 | 1,622 | Yes | 0 | 0 |
| `diagnoses_icd` | `subject_id`, `hadm_id`, `seq_num` | 4,506 | 4,506 | Yes | 3 | 2 |
| `drgcodes` | `subject_id`, `hadm_id`, `drg_type`, `drg_code` | 454 | 454 | Yes | 2 | 1 |
| `emar` | `emar_id` | 35,835 | 35,835 | Yes | 2 | 3 |
| `icu_chartevents` | `chartevent_id` | 668,862 | 668,862 | Yes | 4 | 3 |
| `icu_inputevents` | `inputevent_id` | 20,404 | 20,404 | Yes | 4 | 3 |
| `icu_outputevents` | `outputevent_id` | 9,362 | 9,362 | Yes | 4 | 2 |
| `icu_procedureevents` | `procedureevent_id` | 1,468 | 1,468 | Yes | 4 | 3 |
| `icustays` | `stay_id` | 140 | 140 | Yes | 2 | 2 |
| `labevents` | `labevent_id` | 107,727 | 107,727 | Yes | 3 | 4 |
| `microbiologyevents` | `microevent_id` | 2,899 | 2,899 | Yes | 2 | 3 |
| `omr` | `subject_id`, `chartdate`, `seq_num`, `result_name` | 2,964 | 2,964 | Yes | 1 | 1 |
| `patients` | `subject_id` | 100 | 100 | Yes | 0 | 0 |
| `pharmacy` | `pharmacy_id` | 15,306 | 15,306 | Yes | 2 | 2 |
| `prescriptions` | `prescription_id` | 18,087 | 18,087 | Yes | 2 | 3 |
| `procedures_icd` | `subject_id`, `hadm_id`, `seq_num`, `chartdate`, `icd_code`, `icd_version` | 722 | 722 | Yes | 3 | 2 |
| `services` | `subject_id`, `hadm_id`, `transfertime`, `curr_service` | 319 | 319 | Yes | 2 | 1 |
| `transfers` | `transfer_id` | 1,190 | 1,190 | Yes | 2 | 2 |

**Total Clinical Rows Reconciled:** `1,091,288` PostgreSQL rows == `1,091,288` Parquet rows across `22` tables (`46` foreign-key constraints, `42` secondary indexes).

---

## 4. Nullable `hadm_id` Preservation Verification

| Table | Column | Schema Nullable | Preserved NULL Rows | Status |
| :--- | :--- | :--- | ---: | :--- |
| `labevents` | `hadm_id` | True | 28,420 | PASSED |
| `emar` | `hadm_id` | True | 1,006 | PASSED |
| `transfers` | `hadm_id` | True | 54 | PASSED |
| `microbiologyevents` | `hadm_id` | True | 971 | PASSED |

---

## 5. Clinical Code Text Formatting & Leading-Zero Verification

| Table | Column | PostgreSQL Type | Leading-Zero Rows | Float-Artifact Rows | Status |
| :--- | :--- | :--- | ---: | ---: | :--- |
| `diagnoses_icd` | `icd_code` | `character varying` | 60 | 0 | PASSED |
| `d_icd_diagnoses` | `icd_code` | `character varying` | 1,067 | 0 | PASSED |
| `drgcodes` | `drg_code` | `character varying` | 48 | 0 | PASSED |
| `prescriptions` | `ndc` | `character varying` | 9,861 | 0 | PASSED |
| `prescriptions` | `gsn` | `text` | 15,563 | 0 | PASSED |
| `procedures_icd` | `icd_code` | `character varying` | 247 | 0 | PASSED |
| `d_icd_procedures` | `icd_code` | `character varying` | 70,999 | 0 | PASSED |

---

## 6. Idempotent Ingestion Rerun Verification

| Table | Rows Before Rerun | Rows Inserted on Rerun | Rows After Rerun | Status |
| :--- | ---: | ---: | ---: | :--- |
| `patients` | 100 | 0 | 100 | PASSED |
| `admissions` | 275 | 0 | 275 | PASSED |
| `drgcodes` | 454 | 0 | 454 | PASSED |
| `prescriptions` | 18,087 | 0 | 18,087 | PASSED |
| `transfers` | 1,190 | 0 | 1,190 | PASSED |

---

## 7. Secondary Indexes Created

| Table | Index Name | Indexed Columns | Unique |
| :--- | :--- | :--- | :--- |
| `admissions` | `ix_admissions_subject_admittime` | `subject_id`, `admittime` | False |
| `clinical_embeddings` | `ix_clinical_embeddings_hadm_id` | `hadm_id` | False |
| `clinical_embeddings` | `ix_clinical_embeddings_source` | `source_table`, `source_record_id` | False |
| `clinical_embeddings` | `ix_clinical_embeddings_subject_id` | `subject_id` | False |
| `clinical_embeddings` | `uq_clinical_embeddings_source_model` | `source_table`, `source_record_id`, `embedding_model` | True |
| `diagnoses_icd` | `ix_diagnoses_icd_code_ver` | `icd_code`, `icd_version` | False |
| `diagnoses_icd` | `ix_diagnoses_icd_subject_hadm` | `subject_id`, `hadm_id` | False |
| `drgcodes` | `ix_drgcodes_subject_hadm` | `subject_id`, `hadm_id` | False |
| `emar` | `ix_emar_hadm_charttime` | `hadm_id`, `charttime` | False |
| `emar` | `ix_emar_storetime` | `storetime` | False |
| `emar` | `ix_emar_subject_charttime` | `subject_id`, `charttime` | False |
| `icu_chartevents` | `ix_icu_chartevents_hadm_id` | `hadm_id` | False |
| `icu_chartevents` | `ix_icu_chartevents_stay_itemid_charttime` | `stay_id`, `itemid`, `charttime` | False |
| `icu_chartevents` | `ix_icu_chartevents_subject_charttime` | `subject_id`, `charttime` | False |
| `icu_inputevents` | `ix_icu_inputevents_itemid` | `itemid` | False |
| `icu_inputevents` | `ix_icu_inputevents_stay_starttime_endtime` | `stay_id`, `starttime`, `endtime` | False |
| `icu_inputevents` | `ix_icu_inputevents_subject_starttime` | `subject_id`, `starttime` | False |
| `icu_outputevents` | `ix_icu_outputevents_stay_itemid_charttime` | `stay_id`, `itemid`, `charttime` | False |
| `icu_outputevents` | `ix_icu_outputevents_subject_charttime` | `subject_id`, `charttime` | False |
| `icu_procedureevents` | `ix_icu_procedureevents_itemid` | `itemid` | False |
| `icu_procedureevents` | `ix_icu_procedureevents_stay_starttime_endtime` | `stay_id`, `starttime`, `endtime` | False |
| `icu_procedureevents` | `ix_icu_procedureevents_subject_starttime` | `subject_id`, `starttime` | False |
| `icustays` | `ix_icustays_hadm_id` | `hadm_id` | False |
| `icustays` | `ix_icustays_subject_intime` | `subject_id`, `intime` | False |
| `labevents` | `ix_labevents_hadm_charttime` | `hadm_id`, `charttime` | False |
| `labevents` | `ix_labevents_storetime` | `storetime` | False |
| `labevents` | `ix_labevents_subject_charttime` | `subject_id`, `charttime` | False |
| `labevents` | `ix_labevents_subject_itemid_charttime` | `subject_id`, `itemid`, `charttime` | False |
| `microbiologyevents` | `ix_microbiology_hadm_id` | `hadm_id` | False |
| `microbiologyevents` | `ix_microbiology_storetime` | `storetime` | False |
| `microbiologyevents` | `ix_microbiology_subject_chartdate` | `subject_id`, `chartdate` | False |
| `omr` | `ix_omr_subject_chartdate` | `subject_id`, `chartdate` | False |
| `pharmacy` | `ix_pharmacy_hadm_starttime` | `hadm_id`, `starttime` | False |
| `pharmacy` | `ix_pharmacy_subject_starttime` | `subject_id`, `starttime` | False |
| `prescriptions` | `ix_prescriptions_hadm_starttime` | `hadm_id`, `starttime` | False |
| `prescriptions` | `ix_prescriptions_pharmacy_id` | `pharmacy_id` | False |
| `prescriptions` | `ix_prescriptions_subject_starttime` | `subject_id`, `starttime` | False |
| `procedures_icd` | `ix_procedures_icd_code_ver` | `icd_code`, `icd_version` | False |
| `procedures_icd` | `ix_procedures_icd_subject_hadm` | `subject_id`, `hadm_id` | False |
| `services` | `ix_services_hadm_transfertime` | `hadm_id`, `transfertime` | False |
| `transfers` | `ix_transfers_hadm_id` | `hadm_id` | False |
| `transfers` | `ix_transfers_subject_intime` | `subject_id`, `intime` | False |

---

## 8. `pgvector` Status & Future Clinical-Note Readiness

- **Server Availability (`pg_available_extensions`):** `False`
- **Enabled in `clara_db` (`pg_extension`):** `False`
- **Current Dataset Limitation:** MIMIC-IV Clinical Database Demo 2.2 contains no `note/` module (no discharge summaries or radiology reports). No embeddings were generated in Phase 2, and numeric structured clinical records were intentionally not vectorized.
- **Compatibility Guarantee:** `clinical_embeddings` is created via Alembic with all required metadata columns (`embedding_id`, nullable `subject_id`/`hadm_id`/`stay_id`, `source_table`, `source_record_id`, `content_reference`, `content_text`, `embedding_model`, `embedding_dimension`, `embedding`, `created_at`, `metadata_json`) and unique provenance constraint. When `pgvector` is installed (either via `pgvector/pgvector:pg16` Docker image, WSL2 `postgresql-16-pgvector`, or Windows `pgvector` binaries), `CREATE EXTENSION vector` and `ALTER TABLE clinical_embeddings ALTER COLUMN embedding TYPE vector(384)` activate native vector similarity search without schema redesign.
