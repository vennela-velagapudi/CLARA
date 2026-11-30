# CLARA — Phase 1 Data Cleaning Report (MIMIC-IV Clinical Database Demo 2.2)

> **Privacy & Governance Notice:** This report contains aggregate schema, cleaning, and validation statistics only. Zero patient-level records, clinical values, or free-text clinical entries are included. Raw and processed clinical datasets remain local and Git-ignored.

---

## 1. Dataset Name and Version

- **Dataset:** `mimic-iv-clinical-database-demo-2.2`
- **Version:** MIMIC-IV Clinical Database Demo `2.2` (intentional demo cohort; not full MIMIC-IV)
- **Pipeline Version:** `1.0.0`
- **Execution Timestamp (UTC):** `2026-11-30T16:19:19.183663+00:00`
- **Input Format Observed:** Uncompressed `.csv` files (pipeline supports both `.csv` and `.csv.gz`)
- **Source Governance:** Local files include `LICENSE.txt`, `README.txt`, and `SHA256SUMS.txt`. Contributors must comply with the applicable PhysioNet / MIMIC data-use terms and license restrictions; Kaggle distribution does not grant permission for redistribution or external third-party AI processing.

---

## 2. Source Modules and Tables

- **Audited Source CSV Tables:** `32` (`1,398,600` total rows)
- **Selected for Cleaning:** `22` tables (`1,091,288` source rows -> `1,091,288` cleaned rows)
- **Excluded from Cleaning:** `10` tables (`307,312` source rows)
- **Modules Present:** `hosp/` (hospital EHR tables), `icu/` (ICU MetaVision tables), and root `demo_subject_id.csv`
- **Modules Absent:** No `note/` module (no discharge summaries or radiology reports exist in MIMIC-IV Demo 2.2)

---

## 3. Original Row Counts & Final Cleaned Row Counts

| Target Table | Source File | Domain | Raw Rows | Duplicates Removed | Quarantined Rows | Cleaned Rows | Selected Cols | Excluded Cols |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `patients` | `hosp/patients.csv` | Patient demographics | 100 | 0 | 0 | 100 | 6 | 0 |
| `admissions` | `hosp/admissions.csv` | Hospital admissions and encounter history | 275 | 0 | 0 | 275 | 15 | 1 |
| `diagnoses_icd` | `hosp/diagnoses_icd.csv` | Diagnoses and diagnosis descriptions | 4,506 | 0 | 0 | 4,506 | 5 | 0 |
| `d_icd_diagnoses` | `hosp/d_icd_diagnoses.csv` | Diagnoses and diagnosis descriptions | 109,775 | 0 | 0 | 109,775 | 3 | 0 |
| `drgcodes` | `hosp/drgcodes.csv` | Diagnoses and diagnosis descriptions | 454 | 0 | 0 | 454 | 7 | 0 |
| `labevents` | `hosp/labevents.csv` | Laboratory events and lab item descriptions | 107,727 | 0 | 0 | 107,727 | 15 | 1 |
| `d_labitems` | `hosp/d_labitems.csv` | Laboratory events and lab item descriptions | 1,622 | 0 | 0 | 1,622 | 4 | 0 |
| `prescriptions` | `hosp/prescriptions.csv` | Prescriptions and medication information | 18,087 | 0 | 0 | 18,087 | 18 | 3 |
| `emar` | `hosp/emar.csv` | Prescriptions and medication information | 35,835 | 0 | 0 | 35,835 | 10 | 2 |
| `pharmacy` | `hosp/pharmacy.csv` | Prescriptions and medication information | 15,306 | 0 | 0 | 15,306 | 19 | 8 |
| `procedures_icd` | `hosp/procedures_icd.csv` | Procedures and procedure descriptions | 722 | 0 | 0 | 722 | 6 | 0 |
| `d_icd_procedures` | `hosp/d_icd_procedures.csv` | Procedures and procedure descriptions | 85,257 | 0 | 0 | 85,257 | 3 | 0 |
| `icustays` | `icu/icustays.csv` | ICU stays and ICU clinical events | 140 | 0 | 0 | 140 | 8 | 0 |
| `d_items` | `icu/d_items.csv` | ICU stays and ICU clinical events | 4,014 | 0 | 0 | 4,014 | 9 | 0 |
| `icu_chartevents` | `icu/chartevents.csv` | ICU stays and ICU clinical events | 668,862 | 0 | 0 | 668,862 | 10 | 1 |
| `icu_inputevents` | `icu/inputevents.csv` | ICU stays and ICU clinical events | 20,404 | 0 | 0 | 20,404 | 21 | 5 |
| `icu_outputevents` | `icu/outputevents.csv` | ICU stays and ICU clinical events | 9,362 | 0 | 0 | 9,362 | 8 | 1 |
| `icu_procedureevents` | `icu/procedureevents.csv` | Procedures and procedure descriptions | 1,468 | 0 | 0 | 1,468 | 19 | 3 |
| `transfers` | `hosp/transfers.csv` | Transfers and care-unit history | 1,190 | 0 | 0 | 1,190 | 7 | 0 |
| `services` | `hosp/services.csv` | Services and relevant hospital history | 319 | 0 | 0 | 319 | 5 | 0 |
| `omr` | `hosp/omr.csv` | Services and relevant hospital history | 2,964 | 0 | 0 | 2,964 | 5 | 0 |
| `microbiologyevents` | `hosp/microbiologyevents.csv` | Microbiology information | 2,899 | 0 | 0 | 2,899 | 23 | 2 |

**Selected Tables Total:** `1,091,288` raw rows -> `1,091,288` cleaned rows (`0` duplicates removed, `0` rows quarantined).

---

## 4. Selected Tables and Source-to-Target Column Mapping

Only clinically and relationally necessary tables and columns were selected for CLARA's 10 core clinical domains. Every source column in each selected table is explicitly accounted for below.

### `patients` (`hosp/patients.csv`)

- **Clinical Domain:** Patient demographics
- **Selection Reason:** Core patient registry providing subject_id, demographics, and mortality date.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Primary patient identifier required for patient-scoped retrieval. |
| `gender` | Selected | `gender` | `string` | Patient biological sex / recorded gender for clinical context. |
| `anchor_age` | Selected | `anchor_age` | `int64` | De-identified patient age at anchor_year. |
| `anchor_year` | Selected | `anchor_year` | `int64` | Shifted reference year for relative longitudinal timing. |
| `anchor_year_group` | Selected | `anchor_year_group` | `string` | Calendar year band for dataset temporal context. |
| `dod` | Selected | `dod` | `date` | Date of death when recorded; NULL indicates survival or unrecorded mortality. |

### `admissions` (`hosp/admissions.csv`)

- **Clinical Domain:** Hospital admissions and encounter history
- **Selection Reason:** Core longitudinal encounter spine linking subject_id to hadm_id with admission/discharge timestamps and outcomes.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier linking encounter to patient. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Primary hospital admission identifier. |
| `admittime` | Selected | `admittime` | `datetime` | Hospital admission timestamp. |
| `dischtime` | Selected | `dischtime` | `datetime` | Hospital discharge timestamp. |
| `deathtime` | Selected | `deathtime` | `datetime` | In-hospital death timestamp when applicable (94.55% NULL represents survivors). |
| `admission_type` | Selected | `admission_type` | `string` | Admission urgency/category (e.g., emergency, elective, observation). |
| `admit_provider_id` | Excluded | — | — | De-identified provider code lacks clinician name/role metadata and is not needed for patient handoff summaries. |
| `admission_location` | Selected | `admission_location` | `string` | Origin location prior to admission (e.g., ED, transfer). |
| `discharge_location` | Selected | `discharge_location` | `string` | Discharge disposition (e.g., home, rehab, hospice); preserves missingness. |
| `insurance` | Selected | `insurance` | `string` | Payer/coverage category for social/care-transition context. |
| `language` | Selected | `language` | `string` | Recorded patient language relevant to care transitions. |
| `marital_status` | Selected | `marital_status` | `string` | Social support context for discharge planning; preserves missingness. |
| `race` | Selected | `race` | `string` | Recorded race/ethnicity demographic context. |
| `edregtime` | Selected | `edregtime` | `datetime` | Emergency department registration timestamp when admitted via ED. |
| `edouttime` | Selected | `edouttime` | `datetime` | Emergency department departure timestamp when admitted via ED. |
| `hospital_expire_flag` | Selected | `hospital_expire_flag` | `int64` | Binary indicator (0/1) of in-hospital mortality. |

### `diagnoses_icd` (`hosp/diagnoses_icd.csv`)

- **Clinical Domain:** Diagnoses and diagnosis descriptions
- **Selection Reason:** Longitudinal ICD-9/ICD-10 diagnosis history per admission.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `seq_num` | Selected | `seq_num` | `int64` | Diagnosis priority rank within admission (1 = primary diagnosis). |
| `icd_code` | Selected | `icd_code` | `code_string` | ICD diagnosis code preserved as string to retain leading zeros and alphanumeric formatting. |
| `icd_version` | Selected | `icd_version` | `int64` | ICD version (9 or 10) required for unambiguous dictionary join. |

### `d_icd_diagnoses` (`hosp/d_icd_diagnoses.csv`)

- **Clinical Domain:** Diagnoses and diagnosis descriptions
- **Selection Reason:** Reference dictionary mapping (icd_code, icd_version) to human-readable diagnosis descriptions.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `icd_code` | Selected | `icd_code` | `code_string` | ICD diagnosis code preserved as string. |
| `icd_version` | Selected | `icd_version` | `int64` | ICD version (9 or 10). |
| `long_title` | Selected | `long_title` | `string` | Human-readable clinical diagnosis title. |

### `drgcodes` (`hosp/drgcodes.csv`)

- **Clinical Domain:** Diagnoses and diagnosis descriptions
- **Selection Reason:** Admission-level Diagnosis Related Group (DRG) descriptions, severity, and mortality ratings for case complexity.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `drg_type` | Selected | `drg_type` | `string` | DRG classification system (e.g., HCFA, APR). |
| `drg_code` | Selected | `drg_code` | `code_string` | DRG code preserved as string (never float) to keep leading zeros intact. |
| `description` | Selected | `description` | `string` | Human-readable DRG clinical summary description. |
| `drg_severity` | Selected | `drg_severity` | `nullable_int64` | APR-DRG clinical severity score (nullable for non-APR DRGs). |
| `drg_mortality` | Selected | `drg_mortality` | `nullable_int64` | APR-DRG mortality risk score (nullable for non-APR DRGs). |

### `labevents` (`hosp/labevents.csv`)

- **Clinical Domain:** Laboratory events and lab item descriptions
- **Selection Reason:** Longitudinal inpatient and outpatient laboratory results, reference ranges, abnormal flags, and lab comments.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `labevent_id` | Selected | `labevent_id` | `int64` | Unique laboratory event identifier for citation provenance. |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `nullable_int64` | Hospital admission identifier; preserved as nullable integer for outpatient/ED labs. |
| `specimen_id` | Selected | `specimen_id` | `int64` | Groups lab measurements drawn from the same biological specimen. |
| `itemid` | Selected | `itemid` | `int64` | Foreign key to d_labitems defining the lab test. |
| `order_provider_id` | Excluded | — | — | De-identified provider ID is 84.38% missing and lacks clinician metadata. |
| `charttime` | Selected | `charttime` | `datetime` | Time specimen was acquired/charted; primary timeline timestamp. |
| `storetime` | Selected | `storetime` | `datetime` | Time result was verified/stored; nullable when unrecorded. |
| `value` | Selected | `value` | `string` | Raw lab result value (preserves qualitative/text results such as NEG or comments). |
| `valuenum` | Selected | `valuenum` | `float64` | Numeric lab measurement; NULL preserved strictly (never zero-filled). |
| `valueuom` | Selected | `valueuom` | `string` | Unit of measurement as reported; preserved without unsafe conversion. |
| `ref_range_lower` | Selected | `ref_range_lower` | `float64` | Lower normal reference bound when defined. |
| `ref_range_upper` | Selected | `ref_range_upper` | `float64` | Upper normal reference bound when defined. |
| `flag` | Selected | `flag` | `string` | Abnormal flag (e.g., abnormal); NULL indicates normal/unflagged. |
| `priority` | Selected | `priority` | `string` | Lab order urgency (e.g., ROUTINE, STAT). |
| `comments` | Selected | `comments` | `string` | Structured/semi-structured laboratory result comments when present. |

### `d_labitems` (`hosp/d_labitems.csv`)

- **Clinical Domain:** Laboratory events and lab item descriptions
- **Selection Reason:** Reference dictionary mapping lab itemid to test label, fluid, and category.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `itemid` | Selected | `itemid` | `int64` | Primary laboratory item identifier. |
| `label` | Selected | `label` | `string` | Human-readable lab test name (4 missing labels preserved as NULL). |
| `fluid` | Selected | `fluid` | `string` | Specimen fluid type (e.g., Blood, Urine). |
| `category` | Selected | `category` | `string` | Lab test category (e.g., Chemistry, Hematology). |

### `prescriptions` (`hosp/prescriptions.csv`)

- **Clinical Domain:** Prescriptions and medication information
- **Selection Reason:** Inpatient medication orders with drug names, NDC/GSN codes, doses, routes, and active intervals.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `pharmacy_id` | Selected | `pharmacy_id` | `int64` | Links prescription order to pharmacy dispensing and eMAR records. |
| `poe_id` | Selected | `poe_id` | `code_string` | Links to provider order entry identifier when present. |
| `poe_seq` | Excluded | — | — | Internal POE sequence number not needed when poe.csv is excluded. |
| `order_provider_id` | Excluded | — | — | De-identified ordering provider ID lacks clinician metadata. |
| `starttime` | Selected | `starttime` | `datetime` | Medication start timestamp. |
| `stoptime` | Selected | `stoptime` | `datetime` | Medication stop timestamp (nullable if active/unrecorded). |
| `drug_type` | Selected | `drug_type` | `string` | Medication component role (MAIN, BASE, ADDITIVE). |
| `drug` | Selected | `drug` | `string` | Medication name. |
| `formulary_drug_cd` | Selected | `formulary_drug_cd` | `code_string` | Hospital formulary drug code preserved as string. |
| `gsn` | Selected | `gsn` | `code_string` | Generic Sequence Number preserved as string to retain leading zeros. |
| `ndc` | Selected | `ndc` | `code_string` | National Drug Code preserved strictly as string (never float) to keep leading zeros. |
| `prod_strength` | Selected | `prod_strength` | `string` | Medication product strength description. |
| `form_rx` | Excluded | — | — | 99.93% missing in demo cohort (only 12 non-null rows); redundant with prod_strength and form_unit_disp. |
| `dose_val_rx` | Selected | `dose_val_rx` | `string` | Prescribed dose value (kept as string because EHR doses include ranges such as 5-10). |
| `dose_unit_rx` | Selected | `dose_unit_rx` | `string` | Prescribed dose unit. |
| `form_val_disp` | Selected | `form_val_disp` | `string` | Dispensed formulation quantity (string to preserve ranges/fractions). |
| `form_unit_disp` | Selected | `form_unit_disp` | `string` | Dispensed formulation unit. |
| `doses_per_24_hrs` | Selected | `doses_per_24_hrs` | `nullable_int64` | Scheduled doses per 24 hours; NULL preserved for PRN/one-time orders. |
| `route` | Selected | `route` | `string` | Administration route (e.g., PO, IV). |

### `emar` (`hosp/emar.csv`)

- **Clinical Domain:** Prescriptions and medication information
- **Selection Reason:** Electronic Medication Administration Record verifying medications actually administered vs merely ordered.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `nullable_int64` | Hospital admission identifier; preserved as nullable integer. |
| `emar_id` | Selected | `emar_id` | `code_string` | Unique eMAR event identifier for provenance. |
| `emar_seq` | Selected | `emar_seq` | `int64` | Chronological sequence number per patient. |
| `poe_id` | Excluded | — | — | Internal order-entry linkage; pharmacy_id already links eMAR to prescriptions/pharmacy. |
| `pharmacy_id` | Selected | `pharmacy_id` | `nullable_int64` | Links administration back to prescription/pharmacy order when recorded. |
| `enter_provider_id` | Excluded | — | — | 91.80% missing and de-identified without clinician role metadata. |
| `charttime` | Selected | `charttime` | `datetime` | Timestamp of medication administration event. |
| `medication` | Selected | `medication` | `string` | Administered medication name (4.40% missing preserved). |
| `event_txt` | Selected | `event_txt` | `string` | Administration status text (e.g., Administered, Not Given, Held). |
| `scheduletime` | Selected | `scheduletime` | `datetime` | Scheduled administration time when applicable. |
| `storetime` | Selected | `storetime` | `datetime` | Record storage timestamp. |

### `pharmacy` (`hosp/pharmacy.csv`)

- **Clinical Domain:** Prescriptions and medication information
- **Selection Reason:** Pharmacy dispensing status, dosing schedules, and frequencies complementing prescriptions and eMAR; explicitly excludes 100%-empty columns.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `pharmacy_id` | Selected | `pharmacy_id` | `int64` | Primary pharmacy order identifier. |
| `poe_id` | Excluded | — | — | Internal order-entry ID; poe.csv is excluded. |
| `starttime` | Selected | `starttime` | `datetime` | Order start timestamp. |
| `stoptime` | Selected | `stoptime` | `datetime` | Order stop timestamp. |
| `medication` | Selected | `medication` | `string` | Medication name. |
| `proc_type` | Selected | `proc_type` | `string` | Order processing category (e.g., Unit Dose, IV). |
| `status` | Selected | `status` | `string` | Pharmacy order status (e.g., Discontinued, Active). |
| `entertime` | Selected | `entertime` | `datetime` | Timestamp order entered pharmacy workflow. |
| `verifiedtime` | Selected | `verifiedtime` | `datetime` | Timestamp pharmacist verified order. |
| `route` | Selected | `route` | `string` | Medication administration route. |
| `frequency` | Selected | `frequency` | `string` | Dosing frequency (e.g., DAILY, Q6H, PRN). |
| `disp_sched` | Selected | `disp_sched` | `string` | Dispensing schedule hours when scheduled. |
| `infusion_type` | Selected | `infusion_type` | `string` | Infusion classification when applicable. |
| `sliding_scale` | Selected | `sliding_scale` | `string` | Sliding-scale insulin/dosing flag when applicable. |
| `lockout_interval` | Excluded | — | — | 98.35% missing PCA pump-specific operational setting. |
| `basal_rate` | Excluded | — | — | 98.35% missing PCA pump-specific operational setting. |
| `one_hr_max` | Excluded | — | — | 99.61% missing PCA pump-specific operational setting. |
| `doses_per_24_hrs` | Selected | `doses_per_24_hrs` | `nullable_int64` | Doses per 24 hours. |
| `duration` | Selected | `duration` | `nullable_int64` | Prescribed course duration when finite. |
| `duration_interval` | Selected | `duration_interval` | `string` | Duration unit/interval. |
| `expiration_value` | Excluded | — | — | Operational pharmacy shelf-life/expiration metadata not relevant to clinical handoff. |
| `expiration_unit` | Excluded | — | — | Operational pharmacy shelf-life unit paired with expiration_value. |
| `expirationdate` | Excluded | — | — | 100.00% empty column in MIMIC-IV Demo 2.2 audit; excluded per schema hygiene rules. |
| `dispensation` | Selected | `dispensation` | `string` | Dispensing cabinet/mechanism context. |
| `fill_quantity` | Excluded | — | — | 100.00% empty column in MIMIC-IV Demo 2.2 audit; excluded per schema hygiene rules. |

### `procedures_icd` (`hosp/procedures_icd.csv`)

- **Clinical Domain:** Procedures and procedure descriptions
- **Selection Reason:** Longitudinal ICD-9/ICD-10 coded hospital procedures per admission.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `seq_num` | Selected | `seq_num` | `int64` | Procedure sequence order within admission. |
| `chartdate` | Selected | `chartdate` | `date` | Date procedure was performed. |
| `icd_code` | Selected | `icd_code` | `code_string` | ICD procedure code preserved strictly as string to retain leading zeros. |
| `icd_version` | Selected | `icd_version` | `int64` | ICD version (9 or 10). |

### `d_icd_procedures` (`hosp/d_icd_procedures.csv`)

- **Clinical Domain:** Procedures and procedure descriptions
- **Selection Reason:** Reference dictionary mapping (icd_code, icd_version) to human-readable procedure titles.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `icd_code` | Selected | `icd_code` | `code_string` | ICD procedure code preserved as string. |
| `icd_version` | Selected | `icd_version` | `int64` | ICD version (9 or 10). |
| `long_title` | Selected | `long_title` | `string` | Human-readable clinical procedure description. |

### `icustays` (`icu/icustays.csv`)

- **Clinical Domain:** ICU stays and ICU clinical events
- **Selection Reason:** Core ICU stay spine linking subject_id and hadm_id to stay_id with care unit and length of stay.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `stay_id` | Selected | `stay_id` | `int64` | Primary ICU stay identifier. |
| `first_careunit` | Selected | `first_careunit` | `string` | Initial ICU care unit. |
| `last_careunit` | Selected | `last_careunit` | `string` | Final ICU care unit prior to ICU discharge/transfer. |
| `intime` | Selected | `intime` | `datetime` | ICU admission timestamp. |
| `outtime` | Selected | `outtime` | `datetime` | ICU discharge timestamp. |
| `los` | Selected | `los` | `float64` | ICU length of stay in fractional days. |

### `d_items` (`icu/d_items.csv`)

- **Clinical Domain:** ICU stays and ICU clinical events
- **Selection Reason:** Reference dictionary mapping ICU itemid to vital, input, output, and procedure labels.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `itemid` | Selected | `itemid` | `int64` | Primary ICU item identifier. |
| `label` | Selected | `label` | `string` | Human-readable ICU clinical parameter name. |
| `abbreviation` | Selected | `abbreviation` | `string` | Clinical abbreviation displayed in ICU charting. |
| `linksto` | Selected | `linksto` | `string` | Target ICU event table (chartevents, inputevents, outputevents, procedureevents, datetimeevents). |
| `category` | Selected | `category` | `string` | Clinical domain category (e.g., Routine Vital Signs, Respiratory). |
| `unitname` | Selected | `unitname` | `string` | Default measurement unit when defined. |
| `param_type` | Selected | `param_type` | `string` | Measurement type (Numeric, Text, Checkbox, Solution, etc.). |
| `lownormalvalue` | Selected | `lownormalvalue` | `float64` | Lower normal reference bound when defined (99.53% NULL preserved). |
| `highnormalvalue` | Selected | `highnormalvalue` | `float64` | Upper normal reference bound when defined (99.45% NULL preserved). |

### `icu_chartevents` (`icu/chartevents.csv`)

- **Clinical Domain:** ICU stays and ICU clinical events
- **Selection Reason:** Primary ICU vitals, ventilator settings, neurological assessments, and bedside clinical observations.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `stay_id` | Selected | `stay_id` | `int64` | ICU stay identifier. |
| `caregiver_id` | Excluded | — | — | De-identified caregiver ID lacks role/specialty metadata and caregiver.csv is excluded. |
| `charttime` | Selected | `charttime` | `datetime` | Clinical observation timestamp. |
| `storetime` | Selected | `storetime` | `datetime` | Chart entry storage timestamp. |
| `itemid` | Selected | `itemid` | `int64` | Foreign key to d_items defining the charted observation. |
| `value` | Selected | `value` | `string` | Recorded observation value (numeric or categorical text). |
| `valuenum` | Selected | `valuenum` | `float64` | Numeric observation measurement; NULL preserved strictly for non-numeric entries. |
| `valueuom` | Selected | `valueuom` | `string` | Unit of measurement as charted. |
| `warning` | Selected | `warning` | `nullable_int64` | Charting warning indicator (0/1) when recorded. |

### `icu_inputevents` (`icu/inputevents.csv`)

- **Clinical Domain:** ICU stays and ICU clinical events
- **Selection Reason:** ICU continuous infusions, vasopressors, IV fluids, and enteral/parenteral inputs critical for ICU handoffs.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `stay_id` | Selected | `stay_id` | `int64` | ICU stay identifier. |
| `caregiver_id` | Excluded | — | — | De-identified caregiver ID lacks role metadata. |
| `starttime` | Selected | `starttime` | `datetime` | Infusion/input start timestamp. |
| `endtime` | Selected | `endtime` | `datetime` | Infusion/input end timestamp. |
| `storetime` | Selected | `storetime` | `datetime` | Record storage timestamp. |
| `itemid` | Selected | `itemid` | `int64` | Foreign key to d_items identifying the administered fluid/medication. |
| `amount` | Selected | `amount` | `float64` | Administered amount over [starttime, endtime]. |
| `amountuom` | Selected | `amountuom` | `string` | Unit of administered amount. |
| `rate` | Selected | `rate` | `float64` | Infusion rate when continuous (NULL for boluses). |
| `rateuom` | Selected | `rateuom` | `string` | Infusion rate unit. |
| `orderid` | Selected | `orderid` | `int64` | Groups co-administered components of a single infusion order. |
| `linkorderid` | Selected | `linkorderid` | `int64` | Links rate adjustments across a continuous infusion episode. |
| `ordercategoryname` | Selected | `ordercategoryname` | `string` | High-level input category (e.g., Continuous Med, Fluids/Intake). |
| `secondaryordercategoryname` | Excluded | — | — | Secondary administrative grouping; primary ordercategoryname and itemid suffice. |
| `ordercomponenttypedescription` | Excluded | — | — | Low-level MetaVision UI component descriptor. |
| `ordercategorydescription` | Selected | `ordercategorydescription` | `string` | Delivery mode description (e.g., Continuous IV, Bolus). |
| `patientweight` | Selected | `patientweight` | `float64` | Patient weight (kg) used for weight-based dosing calculations. |
| `totalamount` | Selected | `totalamount` | `float64` | Total volume of fluid bag when applicable. |
| `totalamountuom` | Selected | `totalamountuom` | `string` | Unit of totalamount. |
| `isopenbag` | Excluded | — | — | MetaVision bag-tracking operational flag not needed for clinical retrieval. |
| `continueinnextdept` | Excluded | — | — | Transfer workflow UI flag; transfers.csv tracks unit transitions directly. |
| `statusdescription` | Selected | `statusdescription` | `string` | Infusion completion status (e.g., FinishedRunning, ChangeDose/Rate, Stopped). |
| `originalamount` | Selected | `originalamount` | `float64` | Originally ordered amount before adjustments. |
| `originalrate` | Selected | `originalrate` | `float64` | Originally ordered rate before adjustments. |

### `icu_outputevents` (`icu/outputevents.csv`)

- **Clinical Domain:** ICU stays and ICU clinical events
- **Selection Reason:** ICU urine, drain, and fluid output measurements essential for fluid-balance handoff review.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `stay_id` | Selected | `stay_id` | `int64` | ICU stay identifier. |
| `caregiver_id` | Excluded | — | — | De-identified caregiver ID lacks role metadata. |
| `charttime` | Selected | `charttime` | `datetime` | Output measurement timestamp. |
| `storetime` | Selected | `storetime` | `datetime` | Record storage timestamp. |
| `itemid` | Selected | `itemid` | `int64` | Foreign key to d_items identifying output source (e.g., Foley, chest tube). |
| `value` | Selected | `value` | `float64` | Measured output volume. |
| `valueuom` | Selected | `valueuom` | `string` | Output unit (e.g., mL). |

### `icu_procedureevents` (`icu/procedureevents.csv`)

- **Clinical Domain:** Procedures and procedure descriptions
- **Selection Reason:** Bedside ICU procedures (intubation, central lines, ventilation, dialysis) with start/end durations; normalizes uppercase ORIGINALAMOUNT and ORIGINALRATE.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `stay_id` | Selected | `stay_id` | `int64` | ICU stay identifier. |
| `caregiver_id` | Excluded | — | — | De-identified caregiver ID is 16.49% missing and lacks clinician metadata. |
| `starttime` | Selected | `starttime` | `datetime` | Procedure start timestamp. |
| `endtime` | Selected | `endtime` | `datetime` | Procedure end timestamp. |
| `storetime` | Selected | `storetime` | `datetime` | Record storage timestamp. |
| `itemid` | Selected | `itemid` | `int64` | Foreign key to d_items identifying the ICU procedure. |
| `value` | Selected | `value` | `float64` | Procedure duration/quantity value. |
| `valueuom` | Selected | `valueuom` | `string` | Unit for procedure value (e.g., min, hour, None). |
| `location` | Selected | `location` | `string` | Anatomical insertion/procedure site when applicable (75.95% NULL preserved). |
| `locationcategory` | Selected | `locationcategory` | `string` | Anatomical site category when applicable. |
| `orderid` | Selected | `orderid` | `int64` | Unique procedure order identifier. |
| `linkorderid` | Selected | `linkorderid` | `int64` | Linked order identifier for related procedure updates. |
| `ordercategoryname` | Selected | `ordercategoryname` | `string` | Clinical procedure category (e.g., Ventilation, Invasive Lines). |
| `ordercategorydescription` | Selected | `ordercategorydescription` | `string` | Procedure documentation type. |
| `patientweight` | Selected | `patientweight` | `float64` | Recorded patient weight at procedure time. |
| `isopenbag` | Excluded | — | — | MetaVision operational flag irrelevant to procedure review. |
| `continueinnextdept` | Excluded | — | — | Transfer workflow UI flag; transfers.csv tracks care-unit transitions directly. |
| `statusdescription` | Selected | `statusdescription` | `string` | Procedure completion status. |
| `ORIGINALAMOUNT` | Selected | `originalamount` | `float64` | Normalized from uppercase ORIGINALAMOUNT to lowercase originalamount for schema consistency with icu/inputevents.csv. |
| `ORIGINALRATE` | Selected | `originalrate` | `float64` | Normalized from uppercase ORIGINALRATE to lowercase originalrate and stored as float64 for consistency with icu/inputevents.csv. |

### `transfers` (`hosp/transfers.csv`)

- **Clinical Domain:** Transfers and care-unit history
- **Selection Reason:** Complete chronological ward, ED, ICU, and discharge transitions supporting physician handoffs across care units.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `nullable_int64` | Hospital admission identifier; preserved as nullable integer for ED-only visits. |
| `transfer_id` | Selected | `transfer_id` | `int64` | Primary transfer event identifier. |
| `eventtype` | Selected | `eventtype` | `string` | Transfer event type (ED, admit, transfer, discharge). |
| `careunit` | Selected | `careunit` | `string` | Hospital ward or ICU care unit (NULL on discharge events). |
| `intime` | Selected | `intime` | `datetime` | Care-unit entry timestamp. |
| `outtime` | Selected | `outtime` | `datetime` | Care-unit exit timestamp (NULL on discharge events). |

### `services` (`hosp/services.csv`)

- **Clinical Domain:** Services and relevant hospital history
- **Selection Reason:** Tracks clinical service transitions (e.g., MED -> SURG -> CMED) directly reflecting physician team handoffs.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `int64` | Hospital admission identifier. |
| `transfertime` | Selected | `transfertime` | `datetime` | Timestamp of clinical service assignment or handoff. |
| `prev_service` | Selected | `prev_service` | `string` | Prior clinical service (NULL on initial admission service; 86.21% NULL is clinically meaningful). |
| `curr_service` | Selected | `curr_service` | `string` | Current responsible clinical service. |

### `omr` (`hosp/omr.csv`)

- **Clinical Domain:** Services and relevant hospital history
- **Selection Reason:** Online Medical Record outpatient measurements (blood pressure, BMI, weight, height, eGFR) providing longitudinal baseline context between hospitalizations.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier (no hadm_id exists because OMR captures outpatient longitudinal visits). |
| `chartdate` | Selected | `chartdate` | `date` | Date of outpatient clinical measurement. |
| `seq_num` | Selected | `seq_num` | `int64` | Sequence index for multiple same-day measurements. |
| `result_name` | Selected | `result_name` | `string` | Outpatient measurement name (e.g., Blood Pressure, BMI, Weight). |
| `result_value` | Selected | `result_value` | `string` | Recorded value (kept as string because values include formatted strings such as systolic/diastolic BP). |

### `microbiologyevents` (`hosp/microbiologyevents.csv`)

- **Clinical Domain:** Microbiology information
- **Selection Reason:** Culture specimens, identified organisms, antibiotic susceptibilities, and clinical comments; preserves nullable hadm_id and excludes 100%-empty quantity column.

| Source Column | Status | Target Column | Target Type | Reason |
| :--- | :--- | :--- | :--- | :--- |
| `microevent_id` | Selected | `microevent_id` | `int64` | Primary microbiology event identifier. |
| `subject_id` | Selected | `subject_id` | `int64` | Patient identifier. |
| `hadm_id` | Selected | `hadm_id` | `nullable_int64` | Hospital admission identifier; preserved as nullable integer. |
| `micro_specimen_id` | Selected | `micro_specimen_id` | `int64` | Groups tests/isolates from the same culture specimen. |
| `order_provider_id` | Excluded | — | — | 89.55% missing and de-identified without clinician metadata. |
| `chartdate` | Selected | `chartdate` | `date` | Culture collection date. |
| `charttime` | Selected | `charttime` | `datetime` | Culture collection timestamp (nullable when only date recorded). |
| `spec_itemid` | Selected | `spec_itemid` | `int64` | Specimen type item code. |
| `spec_type_desc` | Selected | `spec_type_desc` | `string` | Specimen description (e.g., BLOOD CULTURE, URINE). |
| `test_seq` | Selected | `test_seq` | `int64` | Test sequence within specimen. |
| `storedate` | Selected | `storedate` | `date` | Result storage date. |
| `storetime` | Selected | `storetime` | `datetime` | Result storage timestamp. |
| `test_itemid` | Selected | `test_itemid` | `int64` | Microbiology test code. |
| `test_name` | Selected | `test_name` | `string` | Microbiology test name. |
| `org_itemid` | Selected | `org_itemid` | `nullable_int64` | Identified organism code (NULL when no growth/negative culture). |
| `org_name` | Selected | `org_name` | `string` | Identified organism name (56.61% NULL represents negative/no-growth cultures). |
| `isolate_num` | Selected | `isolate_num` | `nullable_int64` | Isolate number when organism grown. |
| `quantity` | Excluded | — | — | 100.00% empty column in MIMIC-IV Demo 2.2 audit; excluded per schema hygiene rules. |
| `ab_itemid` | Selected | `ab_itemid` | `nullable_int64` | Antibiotic susceptibility item code. |
| `ab_name` | Selected | `ab_name` | `string` | Tested antibiotic name. |
| `dilution_text` | Selected | `dilution_text` | `string` | MIC dilution text (e.g., <=0.5). |
| `dilution_comparison` | Selected | `dilution_comparison` | `string` | MIC comparison operator. |
| `dilution_value` | Selected | `dilution_value` | `float64` | Numeric MIC dilution threshold when reported. |
| `interpretation` | Selected | `interpretation` | `string` | Susceptibility interpretation (S/I/R). |
| `comments` | Selected | `comments` | `string` | Microbiology clinical notes/comments (e.g., NO GROWTH). |

---

## 5. Excluded Tables and Reasons

| Source Table | Module | Original Rows | Original Columns | Reason for Exclusion |
| :--- | :--- | ---: | ---: | :--- |
| `demo_subject_id.csv` | `root` | 100 | 1 | Cohort ID list (100 subject_ids) is fully redundant with hosp/patients.csv; used only as a read-only cohort verification reference. |
| `hosp/d_hcpcs.csv` | `hosp` | 89,200 | 4 | HCPCS billing code dictionary (89,200 rows) is excluded because hosp/hcpcsevents.csv is excluded in Phase 1. |
| `hosp/hcpcsevents.csv` | `hosp` | 61 | 6 | Only 61 outpatient/billing HCPCS rows exist in the demo cohort; clinical procedures are already captured in hosp/procedures_icd.csv and icu/procedureevents.csv. |
| `hosp/emar_detail.csv` | `hosp` | 72,018 | 33 | Granular barcode-scan and IV-bag administration metadata (33 columns, >70% missing across most fields) is not needed for longitudinal physician handoffs; hosp/emar.csv and hosp/prescriptions.csv provide core medication records. |
| `hosp/poe.csv` | `hosp` | 45,154 | 12 | Low-level computerized provider order-entry (CPOE) transaction logs duplicate higher-level clinical events captured in prescriptions, emar, labevents, microbiologyevents, and procedures_icd. |
| `hosp/poe_detail.csv` | `hosp` | 3,795 | 5 | Auxiliary key-value detail table for hosp/poe.csv; excluded alongside hosp/poe.csv. |
| `hosp/provider.csv` | `hosp` | 40,508 | 1 | Single-column de-identified provider_id list (40,508 rows) contains no clinician names, roles, or specialties. |
| `icu/caregiver.csv` | `icu` | 15,468 | 1 | Single-column de-identified caregiver_id list (15,468 rows) contains no clinician role or specialty metadata. |
| `icu/datetimeevents.csv` | `icu` | 15,280 | 10 | Date-valued ICU nursing documentation fields are secondary to primary ICU physiologic vitals (chartevents), infusions (inputevents), outputs (outputevents), and procedures (procedureevents). |
| `icu/ingredientevents.csv` | `icu` | 25,728 | 17 | Component-level nutritional/fluid ingredient breakdowns of icu/inputevents.csv duplicate order-level infusion data already captured in icu/inputevents.csv. |

---

## 6. Missing-Value Statistics

Missing clinical measurements are preserved strictly as `NULL` / `NaN` / `<NA>` and are **never** replaced with `0`. Below are all selected columns containing non-zero missingness in the cleaned datasets:

| Table | Column | Cleaned Missing Count | Cleaned Missing % | Zero-Imputation Check |
| :--- | :--- | ---: | ---: | :--- |
| `patients` | `dod` | 69 | 69.00% | Passed |
| `admissions` | `deathtime` | 260 | 94.55% | Passed |
| `admissions` | `discharge_location` | 42 | 15.27% | Passed |
| `admissions` | `marital_status` | 12 | 4.36% | Passed |
| `admissions` | `edregtime` | 93 | 33.82% | Passed |
| `admissions` | `edouttime` | 93 | 33.82% | Passed |
| `drgcodes` | `drg_severity` | 233 | 51.32% | Passed |
| `drgcodes` | `drg_mortality` | 233 | 51.32% | Passed |
| `labevents` | `hadm_id` | 28,420 | 26.38% | Passed |
| `labevents` | `storetime` | 992 | 0.92% | Passed |
| `labevents` | `value` | 9,588 | 8.90% | Passed |
| `labevents` | `valuenum` | 12,481 | 11.59% | Passed |
| `labevents` | `valueuom` | 14,381 | 13.35% | Passed |
| `labevents` | `ref_range_lower` | 18,728 | 17.38% | Passed |
| `labevents` | `ref_range_upper` | 18,728 | 17.38% | Passed |
| `labevents` | `flag` | 67,452 | 62.61% | Passed |
| `labevents` | `priority` | 9,329 | 8.66% | Passed |
| `labevents` | `comments` | 89,273 | 82.87% | Passed |
| `d_labitems` | `label` | 4 | 0.25% | Passed |
| `prescriptions` | `poe_id` | 118 | 0.65% | Passed |
| `prescriptions` | `stoptime` | 14 | 0.08% | Passed |
| `prescriptions` | `formulary_drug_cd` | 12 | 0.07% | Passed |
| `prescriptions` | `gsn` | 2,519 | 13.93% | Passed |
| `prescriptions` | `ndc` | 21 | 0.12% | Passed |
| `prescriptions` | `prod_strength` | 9 | 0.05% | Passed |
| `prescriptions` | `dose_val_rx` | 9 | 0.05% | Passed |
| `prescriptions` | `dose_unit_rx` | 9 | 0.05% | Passed |
| `prescriptions` | `form_val_disp` | 9 | 0.05% | Passed |
| `prescriptions` | `form_unit_disp` | 9 | 0.05% | Passed |
| `prescriptions` | `doses_per_24_hrs` | 7,383 | 40.82% | Passed |
| `prescriptions` | `route` | 6 | 0.03% | Passed |
| `emar` | `hadm_id` | 1,006 | 2.81% | Passed |
| `emar` | `pharmacy_id` | 6,463 | 18.04% | Passed |
| `emar` | `medication` | 1,576 | 4.40% | Passed |
| `emar` | `event_txt` | 311 | 0.87% | Passed |
| `emar` | `scheduletime` | 13 | 0.04% | Passed |
| `pharmacy` | `stoptime` | 81 | 0.53% | Passed |
| `pharmacy` | `medication` | 1,013 | 6.62% | Passed |
| `pharmacy` | `verifiedtime` | 6 | 0.04% | Passed |
| `pharmacy` | `route` | 87 | 0.57% | Passed |
| `pharmacy` | `frequency` | 87 | 0.57% | Passed |
| `pharmacy` | `disp_sched` | 6,397 | 41.79% | Passed |
| `pharmacy` | `infusion_type` | 14,272 | 93.24% | Passed |
| `pharmacy` | `sliding_scale` | 13,266 | 86.67% | Passed |
| `pharmacy` | `doses_per_24_hrs` | 6,040 | 39.46% | Passed |
| `pharmacy` | `duration` | 11,297 | 73.81% | Passed |
| `pharmacy` | `duration_interval` | 87 | 0.57% | Passed |
| `pharmacy` | `dispensation` | 90 | 0.59% | Passed |
| `d_items` | `unitname` | 2,422 | 60.34% | Passed |
| `d_items` | `lownormalvalue` | 3,995 | 99.53% | Passed |
| `d_items` | `highnormalvalue` | 3,992 | 99.45% | Passed |
| `icu_chartevents` | `storetime` | 1,159 | 0.17% | Passed |
| `icu_chartevents` | `valuenum` | 411,388 | 61.51% | Passed |
| `icu_chartevents` | `valueuom` | 506,291 | 75.69% | Passed |
| `icu_chartevents` | `warning` | 1,159 | 0.17% | Passed |
| `icu_inputevents` | `rate` | 9,366 | 45.90% | Passed |
| `icu_inputevents` | `rateuom` | 9,366 | 45.90% | Passed |
| `icu_inputevents` | `totalamount` | 3,314 | 16.24% | Passed |
| `icu_inputevents` | `totalamountuom` | 3,312 | 16.23% | Passed |
| `icu_procedureevents` | `location` | 1,115 | 75.95% | Passed |
| `icu_procedureevents` | `locationcategory` | 1,115 | 75.95% | Passed |
| `transfers` | `hadm_id` | 54 | 4.54% | Passed |
| `transfers` | `careunit` | 275 | 23.11% | Passed |
| `transfers` | `outtime` | 275 | 23.11% | Passed |
| `services` | `prev_service` | 275 | 86.21% | Passed |
| `microbiologyevents` | `hadm_id` | 971 | 33.49% | Passed |
| `microbiologyevents` | `charttime` | 183 | 6.31% | Passed |
| `microbiologyevents` | `storedate` | 16 | 0.55% | Passed |
| `microbiologyevents` | `storetime` | 16 | 0.55% | Passed |
| `microbiologyevents` | `org_itemid` | 1,641 | 56.61% | Passed |
| `microbiologyevents` | `org_name` | 1,641 | 56.61% | Passed |
| `microbiologyevents` | `isolate_num` | 1,641 | 56.61% | Passed |
| `microbiologyevents` | `ab_itemid` | 1,863 | 64.26% | Passed |
| `microbiologyevents` | `ab_name` | 1,863 | 64.26% | Passed |
| `microbiologyevents` | `dilution_text` | 1,900 | 65.54% | Passed |
| `microbiologyevents` | `dilution_comparison` | 1,901 | 65.57% | Passed |
| `microbiologyevents` | `dilution_value` | 1,901 | 65.57% | Passed |
| `microbiologyevents` | `interpretation` | 1,863 | 64.26% | Passed |
| `microbiologyevents` | `comments` | 811 | 27.98% | Passed |

### Entirely Empty Source Columns Identified and Excluded

- `hosp/microbiologyevents.csv:quantity` — 100.00% empty (`2,899` / `2,899` rows); excluded.
- `hosp/pharmacy.csv:expirationdate` — 100.00% empty (`15,306` / `15,306` rows); excluded.
- `hosp/pharmacy.csv:fill_quantity` — 100.00% empty (`15,306` / `15,306` rows); excluded.

---

## 7. Duplicate Statistics

| Table | Input Rows | Exact Full-Row Duplicates | Primary Key Columns | PK Duplicate Count |
| :--- | ---: | ---: | :--- | ---: |
| `patients` | 100 | 0 | `subject_id` | 0 |
| `admissions` | 275 | 0 | `hadm_id` | 0 |
| `diagnoses_icd` | 4,506 | 0 | `subject_id`, `hadm_id`, `seq_num` | 0 |
| `d_icd_diagnoses` | 109,775 | 0 | `icd_code`, `icd_version` | 0 |
| `drgcodes` | 454 | 0 | `subject_id`, `hadm_id`, `drg_type`, `drg_code` | 0 |
| `labevents` | 107,727 | 0 | `labevent_id` | 0 |
| `d_labitems` | 1,622 | 0 | `itemid` | 0 |
| `prescriptions` | 18,087 | 0 | *(event table — no single PK)* | — |
| `emar` | 35,835 | 0 | `emar_id` | 0 |
| `pharmacy` | 15,306 | 0 | `pharmacy_id` | 0 |
| `procedures_icd` | 722 | 0 | `subject_id`, `hadm_id`, `seq_num`, `chartdate`, `icd_code`, `icd_version` | 0 |
| `d_icd_procedures` | 85,257 | 0 | `icd_code`, `icd_version` | 0 |
| `icustays` | 140 | 0 | `stay_id` | 0 |
| `d_items` | 4,014 | 0 | `itemid` | 0 |
| `icu_chartevents` | 668,862 | 0 | *(event table — no single PK)* | — |
| `icu_inputevents` | 20,404 | 0 | *(event table — no single PK)* | — |
| `icu_outputevents` | 9,362 | 0 | *(event table — no single PK)* | — |
| `icu_procedureevents` | 1,468 | 0 | *(event table — no single PK)* | — |
| `transfers` | 1,190 | 0 | `transfer_id` | 0 |
| `services` | 319 | 0 | `subject_id`, `hadm_id`, `transfertime`, `curr_service` | 0 |
| `omr` | 2,964 | 0 | `subject_id`, `chartdate`, `seq_num`, `result_name` | 0 |
| `microbiologyevents` | 2,899 | 0 | `microevent_id` | 0 |

---

## 8. Invalid Records, Quarantine Statistics, and Retained EHR Anomalies

Hard integrity violations (missing required IDs, unparseable numeric/date strings, negative `anchor_age` or `los`, `dischtime < admittime`, `outtime < intime`) are quarantined and never silently dropped. Real EHR operational anomalies (such as cancelled medication orders where `stoptime < starttime`) are retained with an explicit boolean quality flag column so clinicians do not lose order-cancellation context.

| Table | Quarantined Rows | Quarantine Reasons | Retained Soft EHR Anomalies (Flagged) |
| :--- | ---: | :--- | :--- |
| `patients` | 0 | None | None |
| `admissions` | 0 | None | None |
| `diagnoses_icd` | 0 | None | None |
| `d_icd_diagnoses` | 0 | None | None |
| `drgcodes` | 0 | None | None |
| `labevents` | 0 | None | None |
| `d_labitems` | 0 | None | None |
| `prescriptions` | 0 | None | `stoptime_before_starttime`: 753 |
| `emar` | 0 | None | None |
| `pharmacy` | 0 | None | `stoptime_before_starttime`: 637 |
| `procedures_icd` | 0 | None | None |
| `d_icd_procedures` | 0 | None | None |
| `icustays` | 0 | None | None |
| `d_items` | 0 | None | None |
| `icu_chartevents` | 0 | None | None |
| `icu_inputevents` | 0 | None | None |
| `icu_outputevents` | 0 | None | None |
| `icu_procedureevents` | 0 | None | None |
| `transfers` | 0 | None | None |
| `services` | 0 | None | None |
| `omr` | 0 | None | None |
| `microbiologyevents` | 0 | None | None |

---

## 9. Data Type Corrections, Column Normalization, and Code Preservation

### Key Schema & Type Corrections Applied

- **Nullable Integer Identifiers (`Int64`):** `hadm_id` in `labevents`, `microbiologyevents`, `emar`, and `transfers` (and optional integer fields such as `pharmacy_id`, `drg_severity`, `drg_mortality`, `doses_per_24_hrs`, `org_itemid`, `ab_itemid`, `warning`) are stored as Arrow-backed nullable 64-bit integers rather than floats.
- **Uppercase Column Normalization:** `icu/procedureevents.csv` columns `ORIGINALAMOUNT` and `ORIGINALRATE` were normalized to lowercase `originalamount` and `originalrate` (`float64`) for consistency with `icu/inputevents.csv`.
- **Clinical Code String Preservation:** `icd_code`, `drg_code`, `ndc`, `gsn`, `formulary_drug_cd`, `emar_id`, and `poe_id` were loaded as raw strings and explicitly verified against leading-zero stripping and `.0` float-artifact corruption.
- **Clinical Unit Preservation:** No unsafe clinical unit conversions were performed; only whitespace trimming/collapsing and empty-to-NULL hygiene were applied.

### Clinical Code Preservation Verification

| Table | Code Column | Dtype | Non-Null Count | Raw Leading-Zero Rows | Clean Leading-Zero Rows | Exact Match | Status |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- | :--- |
| `diagnoses_icd` | `icd_code` | `string` | 4,506 | 60 | 60 | True | Passed |
| `d_icd_diagnoses` | `icd_code` | `string` | 109,775 | 1,067 | 1,067 | True | Passed |
| `drgcodes` | `drg_code` | `string` | 454 | 48 | 48 | True | Passed |
| `prescriptions` | `poe_id` | `string` | 17,969 | 0 | 0 | True | Passed |
| `prescriptions` | `formulary_drug_cd` | `string` | 18,075 | 0 | 0 | True | Passed |
| `prescriptions` | `gsn` | `string` | 15,568 | 15,563 | 15,563 | True | Passed |
| `prescriptions` | `ndc` | `string` | 18,066 | 9,861 | 9,861 | True | Passed |
| `emar` | `emar_id` | `string` | 35,835 | 0 | 0 | True | Passed |
| `procedures_icd` | `icd_code` | `string` | 722 | 247 | 247 | True | Passed |
| `d_icd_procedures` | `icd_code` | `string` | 85,257 | 70,999 | 70,999 | True | Passed |

---

## 10. Referential Integrity Checks

| Child Table | Child Column(s) | Parent Table | Total Rows | Nullable FK Rows Preserved | Evaluated Non-Null Rows | Orphan Rows | Status |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| `admissions` | `subject_id` | `patients` | 275 | 0 | 275 | 0 | Passed |
| `diagnoses_icd` | `subject_id` | `patients` | 4,506 | 0 | 4,506 | 0 | Passed |
| `diagnoses_icd` | `hadm_id` | `admissions` | 4,506 | 0 | 4,506 | 0 | Passed |
| `diagnoses_icd` | `icd_code`, `icd_version` | `d_icd_diagnoses` | 4,506 | 0 | 4,506 | 0 | Passed |
| `drgcodes` | `subject_id` | `patients` | 454 | 0 | 454 | 0 | Passed |
| `drgcodes` | `hadm_id` | `admissions` | 454 | 0 | 454 | 0 | Passed |
| `labevents` | `subject_id` | `patients` | 107,727 | 0 | 107,727 | 0 | Passed |
| `labevents` | `hadm_id` | `admissions` | 107,727 | 28,420 (26.38%) | 79,307 | 0 | Passed |
| `labevents` | `itemid` | `d_labitems` | 107,727 | 0 | 107,727 | 0 | Passed |
| `prescriptions` | `subject_id` | `patients` | 18,087 | 0 | 18,087 | 0 | Passed |
| `prescriptions` | `hadm_id` | `admissions` | 18,087 | 0 | 18,087 | 0 | Passed |
| `emar` | `subject_id` | `patients` | 35,835 | 0 | 35,835 | 0 | Passed |
| `emar` | `hadm_id` | `admissions` | 35,835 | 1,006 (2.81%) | 34,829 | 0 | Passed |
| `pharmacy` | `subject_id` | `patients` | 15,306 | 0 | 15,306 | 0 | Passed |
| `pharmacy` | `hadm_id` | `admissions` | 15,306 | 0 | 15,306 | 0 | Passed |
| `procedures_icd` | `subject_id` | `patients` | 722 | 0 | 722 | 0 | Passed |
| `procedures_icd` | `hadm_id` | `admissions` | 722 | 0 | 722 | 0 | Passed |
| `procedures_icd` | `icd_code`, `icd_version` | `d_icd_procedures` | 722 | 0 | 722 | 0 | Passed |
| `icustays` | `subject_id` | `patients` | 140 | 0 | 140 | 0 | Passed |
| `icustays` | `hadm_id` | `admissions` | 140 | 0 | 140 | 0 | Passed |
| `icu_chartevents` | `subject_id` | `patients` | 668,862 | 0 | 668,862 | 0 | Passed |
| `icu_chartevents` | `hadm_id` | `admissions` | 668,862 | 0 | 668,862 | 0 | Passed |
| `icu_chartevents` | `stay_id` | `icustays` | 668,862 | 0 | 668,862 | 0 | Passed |
| `icu_chartevents` | `itemid` | `d_items` | 668,862 | 0 | 668,862 | 0 | Passed |
| `icu_inputevents` | `subject_id` | `patients` | 20,404 | 0 | 20,404 | 0 | Passed |
| `icu_inputevents` | `hadm_id` | `admissions` | 20,404 | 0 | 20,404 | 0 | Passed |
| `icu_inputevents` | `stay_id` | `icustays` | 20,404 | 0 | 20,404 | 0 | Passed |
| `icu_inputevents` | `itemid` | `d_items` | 20,404 | 0 | 20,404 | 0 | Passed |
| `icu_outputevents` | `subject_id` | `patients` | 9,362 | 0 | 9,362 | 0 | Passed |
| `icu_outputevents` | `hadm_id` | `admissions` | 9,362 | 0 | 9,362 | 0 | Passed |
| `icu_outputevents` | `stay_id` | `icustays` | 9,362 | 0 | 9,362 | 0 | Passed |
| `icu_outputevents` | `itemid` | `d_items` | 9,362 | 0 | 9,362 | 0 | Passed |
| `icu_procedureevents` | `subject_id` | `patients` | 1,468 | 0 | 1,468 | 0 | Passed |
| `icu_procedureevents` | `hadm_id` | `admissions` | 1,468 | 0 | 1,468 | 0 | Passed |
| `icu_procedureevents` | `stay_id` | `icustays` | 1,468 | 0 | 1,468 | 0 | Passed |
| `icu_procedureevents` | `itemid` | `d_items` | 1,468 | 0 | 1,468 | 0 | Passed |
| `transfers` | `subject_id` | `patients` | 1,190 | 0 | 1,190 | 0 | Passed |
| `transfers` | `hadm_id` | `admissions` | 1,190 | 54 (4.54%) | 1,136 | 0 | Passed |
| `services` | `subject_id` | `patients` | 319 | 0 | 319 | 0 | Passed |
| `services` | `hadm_id` | `admissions` | 319 | 0 | 319 | 0 | Passed |
| `omr` | `subject_id` | `patients` | 2,964 | 0 | 2,964 | 0 | Passed |
| `microbiologyevents` | `subject_id` | `patients` | 2,899 | 0 | 2,899 | 0 | Passed |
| `microbiologyevents` | `hadm_id` | `admissions` | 2,899 | 971 (33.49%) | 1,928 | 0 | Passed |

- **Cohort Reference Parity (`demo_subject_id.csv`):** `100` reference subjects vs `100` cleaned patients (`0` missing, `0` extra) — **Passed**.

### Preserved Nullable `hadm_id` Justification

Per CLARA's longitudinal clinical integrity rules, patient-level records with missing `hadm_id` are **preserved** (never discarded or fabricated):

- `labevents`: Outpatient, clinic, and pre-admission lab orders occur outside an inpatient stay.
- `microbiologyevents`: Outpatient and ED microbiology cultures legitimately lack an inpatient `hadm_id`.
- `emar`: Emergency department or pre-admission medication administrations may occur prior to inpatient admission assignment.
- `transfers`: Emergency department visits that do not result in inpatient admission legitimately carry `NULL` `hadm_id`.
- `omr`: Outpatient Medical Records are longitudinal clinic measurements without inpatient admission IDs.

---

## 11. Final Cleaned Row Counts & Output File Descriptions

All cleaned outputs are written locally to `data/processed/` (Git-ignored) in Snappy-compressed Apache Parquet format and read-back verified:

| Output File | Rows | Columns | File Size | Read-Back Verified |
| :--- | ---: | ---: | ---: | :--- |
| `data/processed/patients.parquet` | 100 | 6 | 5.46 KB | Passed |
| `data/processed/admissions.parquet` | 275 | 16 | 22.23 KB | Passed |
| `data/processed/diagnoses_icd.parquet` | 4,506 | 5 | 24.70 KB | Passed |
| `data/processed/d_icd_diagnoses.parquet` | 109,775 | 3 | 3.23 MB | Passed |
| `data/processed/drgcodes.parquet` | 454 | 7 | 14.52 KB | Passed |
| `data/processed/labevents.parquet` | 107,727 | 15 | 1.83 MB | Passed |
| `data/processed/d_labitems.parquet` | 1,622 | 4 | 25.15 KB | Passed |
| `data/processed/prescriptions.parquet` | 18,087 | 19 | 515.10 KB | Passed |
| `data/processed/emar.parquet` | 35,835 | 10 | 989.81 KB | Passed |
| `data/processed/pharmacy.parquet` | 15,306 | 20 | 515.43 KB | Passed |
| `data/processed/procedures_icd.parquet` | 722 | 6 | 13.64 KB | Passed |
| `data/processed/d_icd_procedures.parquet` | 85,257 | 3 | 2.18 MB | Passed |
| `data/processed/icustays.parquet` | 140 | 8 | 11.75 KB | Passed |
| `data/processed/d_items.parquet` | 4,014 | 9 | 126.80 KB | Passed |
| `data/processed/icu_chartevents.parquet` | 668,862 | 10 | 4.12 MB | Passed |
| `data/processed/icu_inputevents.parquet` | 20,404 | 22 | 858.08 KB | Passed |
| `data/processed/icu_outputevents.parquet` | 9,362 | 8 | 161.33 KB | Passed |
| `data/processed/icu_procedureevents.parquet` | 1,468 | 20 | 80.09 KB | Passed |
| `data/processed/transfers.parquet` | 1,190 | 7 | 36.66 KB | Passed |
| `data/processed/services.parquet` | 319 | 5 | 9.11 KB | Passed |
| `data/processed/omr.parquet` | 2,964 | 5 | 26.33 KB | Passed |
| `data/processed/microbiologyevents.parquet` | 2,899 | 23 | 115.33 KB | Passed |

**Total Processed Parquet Size:** `14.82 MB` across `22` Parquet files.

---

## 12. Automated Validation Summary

- **All Selected Schemas Validated:** `True`
- **Zero-Imputation Safeguard Passed (All Tables):** `True`
- **Clinical Code Preservation Passed (All Tables):** `True`
- **Referential Integrity Checks Passed:** `True` (`43` / `43`)
- **Parquet Read-Back Verification Passed (All Tables):** `True`
- **Raw Source Files Untouched (SHA-256 Before/After):** `True` (`35` source files verified)

---

## 13. Known Dataset Limitations

1. **Demo Cohort Size:** MIMIC-IV Clinical Database Demo 2.2 contains `100` de-identified patients (`275` hospital admissions, `140` ICU stays), suitable for local engineering, validation, and prototype development—not population-level epidemiological inference.
2. **No Clinical Notes Module (`note/`):** This release does **not** include discharge summaries, radiology reports, or nursing notes (`MIMIC-IV-Note`). Note-based RAG retrieval is therefore **not** available in the current dataset; the architecture remains ready for future authorized note integration.
3. **Date Shifting:** MIMIC-IV shifts all calendar dates into synthetic future years while preserving intra-patient relative chronology.
4. **Sparse Operational Fields:** Certain source tables (`emar_detail`, `poe`, `hcpcsevents`) and 100%-empty columns (`microbiologyevents.quantity`, `pharmacy.expirationdate`, `pharmacy.fill_quantity`) are excluded in Phase 1 and documented above.
5. **Retained EHR Order-Time Inversions:** Real hospital order-cancellation workflows occasionally record `stoptime < starttime` (e.g., in `prescriptions` or `pharmacy`). Rather than silently deleting these orders or fabricating timestamps, CLARA preserves them with explicit boolean anomaly flags.

---

## 14. Reproducibility Instructions

To reproduce the complete Phase 1 cleaning pipeline locally (without modifying raw data):

```powershell
# 1. Create and activate local virtual environment (if not already present)
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Run the reproducible Phase 1 cleaning pipeline
.venv\Scripts\python.exe scripts\clean_dataset.py "<PATH_TO_MIMIC_IV_DEMO_2.2>"

# 3. Run automated Phase 1 unit & validation tests
.venv\Scripts\python.exe -m pytest tests/test_data_cleaning.py -v
```

Outputs:
- Cleaned Parquet tables: `data/processed/*.parquet` (local, Git-ignored)
- Machine-readable summary: `data/audit/cleaning_summary.json` (local, Git-ignored)
- Documentation report: `docs/data-cleaning-report.md` (aggregate metadata only)
