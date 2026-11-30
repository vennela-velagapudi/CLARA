"""Source-to-target schema specification for MIMIC-IV Clinical Database Demo 2.2.

Defines every audited source table (both selected and excluded) and every source
column (both selected and excluded) with explicit clinical/engineering reasons,
target table names, target logical data types, column renames, clinical code
preservation flags, timestamp rules, and foreign-key relationships.

All table and column names here are verified against the Phase 0 metadata-only
audit (`data/audit/dataset_inventory.json`). Zero patient-level values appear here.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ColumnSpec:
    """Specification for a single source column."""

    source_name: str
    selected: bool
    reason: str
    target_name: str | None = None
    dtype: str | None = None  # int64, nullable_int64, float64, string, code_string, datetime, date
    nullable: bool = True
    is_clinical_code: bool = False
    is_unit_column: bool = False
    is_measurement: bool = False

    @property
    def resolved_target_name(self) -> str:
        return self.target_name or self.source_name


@dataclass(frozen=True)
class TimestampPairRule:
    """Chronological ordering rule: end_col should not precede start_col."""

    start_col: str
    end_col: str
    severity: str = "quarantine"  # "quarantine" or "flag"
    description: str = ""


@dataclass(frozen=True)
class ForeignKeySpec:
    """Declarative referential integrity check between cleaned tables."""

    columns: tuple[str, ...]
    ref_table: str
    ref_columns: tuple[str, ...]
    allow_null: bool = False
    null_explanation: str = ""


@dataclass(frozen=True)
class TableSpec:
    """Specification for a source CSV table (selected or excluded)."""

    source_rel_path: str
    module: str
    selected: bool
    reason: str
    target_name: str | None = None
    clinical_domain: str = ""
    primary_key: tuple[str, ...] = ()
    columns: tuple[ColumnSpec, ...] = ()
    timestamp_pairs: tuple[TimestampPairRule, ...] = ()
    foreign_keys: tuple[ForeignKeySpec, ...] = ()
    non_negative_columns: tuple[str, ...] = ()

    @property
    def selected_columns(self) -> tuple[ColumnSpec, ...]:
        return tuple(c for c in self.columns if c.selected)

    @property
    def excluded_columns(self) -> tuple[ColumnSpec, ...]:
        return tuple(c for c in self.columns if not c.selected)


def _col(
    name: str,
    dtype: str,
    reason: str,
    *,
    target_name: str | None = None,
    nullable: bool = True,
    is_clinical_code: bool = False,
    is_unit_column: bool = False,
    is_measurement: bool = False,
) -> ColumnSpec:
    return ColumnSpec(
        source_name=name,
        selected=True,
        reason=reason,
        target_name=target_name,
        dtype=dtype,
        nullable=nullable,
        is_clinical_code=is_clinical_code,
        is_unit_column=is_unit_column,
        is_measurement=is_measurement,
    )


def _drop(name: str, reason: str) -> ColumnSpec:
    return ColumnSpec(source_name=name, selected=False, reason=reason)


# ==============================================================================
# Full Source-to-Target Specification for All 32 Audited MIMIC-IV Demo 2.2 Tables
# ==============================================================================

TABLE_SPECS: tuple[TableSpec, ...] = (
    # --------------------------------------------------------------------------
    # 1. Patient Demographics
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="hosp/patients.csv",
        module="hosp",
        selected=True,
        target_name="patients",
        clinical_domain="Patient demographics",
        reason="Core patient registry providing subject_id, demographics, and mortality date.",
        primary_key=("subject_id",),
        non_negative_columns=("anchor_age",),
        columns=(
            _col("subject_id", "int64", "Primary patient identifier required for patient-scoped retrieval.", nullable=False),
            _col("gender", "string", "Patient biological sex / recorded gender for clinical context.", nullable=False),
            _col("anchor_age", "int64", "De-identified patient age at anchor_year.", nullable=False),
            _col("anchor_year", "int64", "Shifted reference year for relative longitudinal timing.", nullable=False),
            _col("anchor_year_group", "string", "Calendar year band for dataset temporal context.", nullable=False),
            _col("dod", "date", "Date of death when recorded; NULL indicates survival or unrecorded mortality.", nullable=True),
        ),
    ),
    # --------------------------------------------------------------------------
    # 2. Hospital Admissions & Encounter History
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="hosp/admissions.csv",
        module="hosp",
        selected=True,
        target_name="admissions",
        clinical_domain="Hospital admissions and encounter history",
        reason="Core longitudinal encounter spine linking subject_id to hadm_id with admission/discharge timestamps and outcomes.",
        primary_key=("hadm_id",),
        timestamp_pairs=(
            TimestampPairRule("admittime", "dischtime", "quarantine", "Discharge time must not precede admission time."),
            TimestampPairRule("edregtime", "edouttime", "flag", "ED departure should not precede ED registration."),
        ),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier linking encounter to patient.", nullable=False),
            _col("hadm_id", "int64", "Primary hospital admission identifier.", nullable=False),
            _col("admittime", "datetime", "Hospital admission timestamp.", nullable=False),
            _col("dischtime", "datetime", "Hospital discharge timestamp.", nullable=False),
            _col("deathtime", "datetime", "In-hospital death timestamp when applicable (94.55% NULL represents survivors).", nullable=True),
            _col("admission_type", "string", "Admission urgency/category (e.g., emergency, elective, observation).", nullable=False),
            _drop("admit_provider_id", "De-identified provider code lacks clinician name/role metadata and is not needed for patient handoff summaries."),
            _col("admission_location", "string", "Origin location prior to admission (e.g., ED, transfer).", nullable=False),
            _col("discharge_location", "string", "Discharge disposition (e.g., home, rehab, hospice); preserves missingness.", nullable=True),
            _col("insurance", "string", "Payer/coverage category for social/care-transition context.", nullable=False),
            _col("language", "string", "Recorded patient language relevant to care transitions.", nullable=False),
            _col("marital_status", "string", "Social support context for discharge planning; preserves missingness.", nullable=True),
            _col("race", "string", "Recorded race/ethnicity demographic context.", nullable=False),
            _col("edregtime", "datetime", "Emergency department registration timestamp when admitted via ED.", nullable=True),
            _col("edouttime", "datetime", "Emergency department departure timestamp when admitted via ED.", nullable=True),
            _col("hospital_expire_flag", "int64", "Binary indicator (0/1) of in-hospital mortality.", nullable=False),
        ),
    ),
    # --------------------------------------------------------------------------
    # 3. Diagnoses & Diagnosis Descriptions (+ DRG Codes)
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="hosp/diagnoses_icd.csv",
        module="hosp",
        selected=True,
        target_name="diagnoses_icd",
        clinical_domain="Diagnoses and diagnosis descriptions",
        reason="Longitudinal ICD-9/ICD-10 diagnosis history per admission.",
        primary_key=("subject_id", "hadm_id", "seq_num"),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
            ForeignKeySpec(("icd_code", "icd_version"), "d_icd_diagnoses", ("icd_code", "icd_version"), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("seq_num", "int64", "Diagnosis priority rank within admission (1 = primary diagnosis).", nullable=False),
            _col("icd_code", "code_string", "ICD diagnosis code preserved as string to retain leading zeros and alphanumeric formatting.", nullable=False, is_clinical_code=True),
            _col("icd_version", "int64", "ICD version (9 or 10) required for unambiguous dictionary join.", nullable=False),
        ),
    ),
    TableSpec(
        source_rel_path="hosp/d_icd_diagnoses.csv",
        module="hosp",
        selected=True,
        target_name="d_icd_diagnoses",
        clinical_domain="Diagnoses and diagnosis descriptions",
        reason="Reference dictionary mapping (icd_code, icd_version) to human-readable diagnosis descriptions.",
        primary_key=("icd_code", "icd_version"),
        columns=(
            _col("icd_code", "code_string", "ICD diagnosis code preserved as string.", nullable=False, is_clinical_code=True),
            _col("icd_version", "int64", "ICD version (9 or 10).", nullable=False),
            _col("long_title", "string", "Human-readable clinical diagnosis title.", nullable=False),
        ),
    ),
    TableSpec(
        source_rel_path="hosp/drgcodes.csv",
        module="hosp",
        selected=True,
        target_name="drgcodes",
        clinical_domain="Diagnoses and diagnosis descriptions",
        reason="Admission-level Diagnosis Related Group (DRG) descriptions, severity, and mortality ratings for case complexity.",
        primary_key=("subject_id", "hadm_id", "drg_type", "drg_code"),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("drg_type", "string", "DRG classification system (e.g., HCFA, APR).", nullable=False),
            _col("drg_code", "code_string", "DRG code preserved as string (never float) to keep leading zeros intact.", nullable=False, is_clinical_code=True),
            _col("description", "string", "Human-readable DRG clinical summary description.", nullable=False),
            _col("drg_severity", "nullable_int64", "APR-DRG clinical severity score (nullable for non-APR DRGs).", nullable=True),
            _col("drg_mortality", "nullable_int64", "APR-DRG mortality risk score (nullable for non-APR DRGs).", nullable=True),
        ),
    ),
    # --------------------------------------------------------------------------
    # 4. Laboratory Events & Lab Item Descriptions
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="hosp/labevents.csv",
        module="hosp",
        selected=True,
        target_name="labevents",
        clinical_domain="Laboratory events and lab item descriptions",
        reason="Longitudinal inpatient and outpatient laboratory results, reference ranges, abnormal flags, and lab comments.",
        primary_key=("labevent_id",),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(
                ("hadm_id",),
                "admissions",
                ("hadm_id",),
                allow_null=True,
                null_explanation="Outpatient, clinic, or pre-admission labs legitimately occur without an inpatient hadm_id (26.38% in demo cohort).",
            ),
            ForeignKeySpec(("itemid",), "d_labitems", ("itemid",), allow_null=False),
        ),
        columns=(
            _col("labevent_id", "int64", "Unique laboratory event identifier for citation provenance.", nullable=False),
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "nullable_int64", "Hospital admission identifier; preserved as nullable integer for outpatient/ED labs.", nullable=True),
            _col("specimen_id", "int64", "Groups lab measurements drawn from the same biological specimen.", nullable=False),
            _col("itemid", "int64", "Foreign key to d_labitems defining the lab test.", nullable=False),
            _drop("order_provider_id", "De-identified provider ID is 84.38% missing and lacks clinician metadata."),
            _col("charttime", "datetime", "Time specimen was acquired/charted; primary timeline timestamp.", nullable=False),
            _col("storetime", "datetime", "Time result was verified/stored; nullable when unrecorded.", nullable=True),
            _col("value", "string", "Raw lab result value (preserves qualitative/text results such as NEG or comments).", nullable=True),
            _col("valuenum", "float64", "Numeric lab measurement; NULL preserved strictly (never zero-filled).", nullable=True, is_measurement=True),
            _col("valueuom", "string", "Unit of measurement as reported; preserved without unsafe conversion.", nullable=True, is_unit_column=True),
            _col("ref_range_lower", "float64", "Lower normal reference bound when defined.", nullable=True, is_measurement=True),
            _col("ref_range_upper", "float64", "Upper normal reference bound when defined.", nullable=True, is_measurement=True),
            _col("flag", "string", "Abnormal flag (e.g., abnormal); NULL indicates normal/unflagged.", nullable=True),
            _col("priority", "string", "Lab order urgency (e.g., ROUTINE, STAT).", nullable=True),
            _col("comments", "string", "Structured/semi-structured laboratory result comments when present.", nullable=True),
        ),
    ),
    TableSpec(
        source_rel_path="hosp/d_labitems.csv",
        module="hosp",
        selected=True,
        target_name="d_labitems",
        clinical_domain="Laboratory events and lab item descriptions",
        reason="Reference dictionary mapping lab itemid to test label, fluid, and category.",
        primary_key=("itemid",),
        columns=(
            _col("itemid", "int64", "Primary laboratory item identifier.", nullable=False),
            _col("label", "string", "Human-readable lab test name (4 missing labels preserved as NULL).", nullable=True),
            _col("fluid", "string", "Specimen fluid type (e.g., Blood, Urine).", nullable=False),
            _col("category", "string", "Lab test category (e.g., Chemistry, Hematology).", nullable=False),
        ),
    ),
    # --------------------------------------------------------------------------
    # 5. Prescriptions & Medication Information
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="hosp/prescriptions.csv",
        module="hosp",
        selected=True,
        target_name="prescriptions",
        clinical_domain="Prescriptions and medication information",
        reason="Inpatient medication orders with drug names, NDC/GSN codes, doses, routes, and active intervals.",
        timestamp_pairs=(
            TimestampPairRule("starttime", "stoptime", "flag", "Cancelled EHR orders may have stoptime earlier than scheduled starttime; flagged rather than silently discarded."),
        ),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("pharmacy_id", "int64", "Links prescription order to pharmacy dispensing and eMAR records.", nullable=False),
            _col("poe_id", "code_string", "Links to provider order entry identifier when present.", nullable=True, is_clinical_code=True),
            _drop("poe_seq", "Internal POE sequence number not needed when poe.csv is excluded."),
            _drop("order_provider_id", "De-identified ordering provider ID lacks clinician metadata."),
            _col("starttime", "datetime", "Medication start timestamp.", nullable=False),
            _col("stoptime", "datetime", "Medication stop timestamp (nullable if active/unrecorded).", nullable=True),
            _col("drug_type", "string", "Medication component role (MAIN, BASE, ADDITIVE).", nullable=False),
            _col("drug", "string", "Medication name.", nullable=False),
            _col("formulary_drug_cd", "code_string", "Hospital formulary drug code preserved as string.", nullable=True, is_clinical_code=True),
            _col("gsn", "code_string", "Generic Sequence Number preserved as string to retain leading zeros.", nullable=True, is_clinical_code=True),
            _col("ndc", "code_string", "National Drug Code preserved strictly as string (never float) to keep leading zeros.", nullable=True, is_clinical_code=True),
            _col("prod_strength", "string", "Medication product strength description.", nullable=True),
            _drop("form_rx", "99.93% missing in demo cohort (only 12 non-null rows); redundant with prod_strength and form_unit_disp."),
            _col("dose_val_rx", "string", "Prescribed dose value (kept as string because EHR doses include ranges such as 5-10).", nullable=True),
            _col("dose_unit_rx", "string", "Prescribed dose unit.", nullable=True, is_unit_column=True),
            _col("form_val_disp", "string", "Dispensed formulation quantity (string to preserve ranges/fractions).", nullable=True),
            _col("form_unit_disp", "string", "Dispensed formulation unit.", nullable=True, is_unit_column=True),
            _col("doses_per_24_hrs", "nullable_int64", "Scheduled doses per 24 hours; NULL preserved for PRN/one-time orders.", nullable=True),
            _col("route", "string", "Administration route (e.g., PO, IV).", nullable=True),
        ),
    ),
    TableSpec(
        source_rel_path="hosp/emar.csv",
        module="hosp",
        selected=True,
        target_name="emar",
        clinical_domain="Prescriptions and medication information",
        reason="Electronic Medication Administration Record verifying medications actually administered vs merely ordered.",
        primary_key=("emar_id",),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(
                ("hadm_id",),
                "admissions",
                ("hadm_id",),
                allow_null=True,
                null_explanation="ED or pre-admission medication administrations may lack an inpatient hadm_id (2.81% in demo cohort).",
            ),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "nullable_int64", "Hospital admission identifier; preserved as nullable integer.", nullable=True),
            _col("emar_id", "code_string", "Unique eMAR event identifier for provenance.", nullable=False, is_clinical_code=True),
            _col("emar_seq", "int64", "Chronological sequence number per patient.", nullable=False),
            _drop("poe_id", "Internal order-entry linkage; pharmacy_id already links eMAR to prescriptions/pharmacy."),
            _col("pharmacy_id", "nullable_int64", "Links administration back to prescription/pharmacy order when recorded.", nullable=True),
            _drop("enter_provider_id", "91.80% missing and de-identified without clinician role metadata."),
            _col("charttime", "datetime", "Timestamp of medication administration event.", nullable=False),
            _col("medication", "string", "Administered medication name (4.40% missing preserved).", nullable=True),
            _col("event_txt", "string", "Administration status text (e.g., Administered, Not Given, Held).", nullable=True),
            _col("scheduletime", "datetime", "Scheduled administration time when applicable.", nullable=True),
            _col("storetime", "datetime", "Record storage timestamp.", nullable=False),
        ),
    ),
    TableSpec(
        source_rel_path="hosp/pharmacy.csv",
        module="hosp",
        selected=True,
        target_name="pharmacy",
        clinical_domain="Prescriptions and medication information",
        reason="Pharmacy dispensing status, dosing schedules, and frequencies complementing prescriptions and eMAR; explicitly excludes 100%-empty columns.",
        primary_key=("pharmacy_id",),
        timestamp_pairs=(
            TimestampPairRule("starttime", "stoptime", "flag", "Discontinued/cancelled pharmacy orders may have stoptime < starttime; flagged for transparency."),
        ),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("pharmacy_id", "int64", "Primary pharmacy order identifier.", nullable=False),
            _drop("poe_id", "Internal order-entry ID; poe.csv is excluded."),
            _col("starttime", "datetime", "Order start timestamp.", nullable=False),
            _col("stoptime", "datetime", "Order stop timestamp.", nullable=True),
            _col("medication", "string", "Medication name.", nullable=True),
            _col("proc_type", "string", "Order processing category (e.g., Unit Dose, IV).", nullable=False),
            _col("status", "string", "Pharmacy order status (e.g., Discontinued, Active).", nullable=False),
            _col("entertime", "datetime", "Timestamp order entered pharmacy workflow.", nullable=False),
            _col("verifiedtime", "datetime", "Timestamp pharmacist verified order.", nullable=True),
            _col("route", "string", "Medication administration route.", nullable=True),
            _col("frequency", "string", "Dosing frequency (e.g., DAILY, Q6H, PRN).", nullable=True),
            _col("disp_sched", "string", "Dispensing schedule hours when scheduled.", nullable=True),
            _col("infusion_type", "string", "Infusion classification when applicable.", nullable=True),
            _col("sliding_scale", "string", "Sliding-scale insulin/dosing flag when applicable.", nullable=True),
            _drop("lockout_interval", "98.35% missing PCA pump-specific operational setting."),
            _drop("basal_rate", "98.35% missing PCA pump-specific operational setting."),
            _drop("one_hr_max", "99.61% missing PCA pump-specific operational setting."),
            _col("doses_per_24_hrs", "nullable_int64", "Doses per 24 hours.", nullable=True),
            _col("duration", "nullable_int64", "Prescribed course duration when finite.", nullable=True),
            _col("duration_interval", "string", "Duration unit/interval.", nullable=True, is_unit_column=True),
            _drop("expiration_value", "Operational pharmacy shelf-life/expiration metadata not relevant to clinical handoff."),
            _drop("expiration_unit", "Operational pharmacy shelf-life unit paired with expiration_value."),
            _drop("expirationdate", "100.00% empty column in MIMIC-IV Demo 2.2 audit; excluded per schema hygiene rules."),
            _col("dispensation", "string", "Dispensing cabinet/mechanism context.", nullable=True),
            _drop("fill_quantity", "100.00% empty column in MIMIC-IV Demo 2.2 audit; excluded per schema hygiene rules."),
        ),
    ),
    # --------------------------------------------------------------------------
    # 6. Procedures & Procedure Descriptions
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="hosp/procedures_icd.csv",
        module="hosp",
        selected=True,
        target_name="procedures_icd",
        clinical_domain="Procedures and procedure descriptions",
        reason="Longitudinal ICD-9/ICD-10 coded hospital procedures per admission.",
        primary_key=("subject_id", "hadm_id", "seq_num", "chartdate", "icd_code", "icd_version"),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
            ForeignKeySpec(("icd_code", "icd_version"), "d_icd_procedures", ("icd_code", "icd_version"), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("seq_num", "int64", "Procedure sequence order within admission.", nullable=False),
            _col("chartdate", "date", "Date procedure was performed.", nullable=False),
            _col("icd_code", "code_string", "ICD procedure code preserved strictly as string to retain leading zeros.", nullable=False, is_clinical_code=True),
            _col("icd_version", "int64", "ICD version (9 or 10).", nullable=False),
        ),
    ),
    TableSpec(
        source_rel_path="hosp/d_icd_procedures.csv",
        module="hosp",
        selected=True,
        target_name="d_icd_procedures",
        clinical_domain="Procedures and procedure descriptions",
        reason="Reference dictionary mapping (icd_code, icd_version) to human-readable procedure titles.",
        primary_key=("icd_code", "icd_version"),
        columns=(
            _col("icd_code", "code_string", "ICD procedure code preserved as string.", nullable=False, is_clinical_code=True),
            _col("icd_version", "int64", "ICD version (9 or 10).", nullable=False),
            _col("long_title", "string", "Human-readable clinical procedure description.", nullable=False),
        ),
    ),
    # --------------------------------------------------------------------------
    # 7. ICU Stays & ICU Clinical Events
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="icu/icustays.csv",
        module="icu",
        selected=True,
        target_name="icustays",
        clinical_domain="ICU stays and ICU clinical events",
        reason="Core ICU stay spine linking subject_id and hadm_id to stay_id with care unit and length of stay.",
        primary_key=("stay_id",),
        non_negative_columns=("los",),
        timestamp_pairs=(
            TimestampPairRule("intime", "outtime", "quarantine", "ICU outtime must not precede intime."),
        ),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("stay_id", "int64", "Primary ICU stay identifier.", nullable=False),
            _col("first_careunit", "string", "Initial ICU care unit.", nullable=False),
            _col("last_careunit", "string", "Final ICU care unit prior to ICU discharge/transfer.", nullable=False),
            _col("intime", "datetime", "ICU admission timestamp.", nullable=False),
            _col("outtime", "datetime", "ICU discharge timestamp.", nullable=False),
            _col("los", "float64", "ICU length of stay in fractional days.", nullable=False, is_measurement=True),
        ),
    ),
    TableSpec(
        source_rel_path="icu/d_items.csv",
        module="icu",
        selected=True,
        target_name="d_items",
        clinical_domain="ICU stays and ICU clinical events",
        reason="Reference dictionary mapping ICU itemid to vital, input, output, and procedure labels.",
        primary_key=("itemid",),
        columns=(
            _col("itemid", "int64", "Primary ICU item identifier.", nullable=False),
            _col("label", "string", "Human-readable ICU clinical parameter name.", nullable=False),
            _col("abbreviation", "string", "Clinical abbreviation displayed in ICU charting.", nullable=False),
            _col("linksto", "string", "Target ICU event table (chartevents, inputevents, outputevents, procedureevents, datetimeevents).", nullable=False),
            _col("category", "string", "Clinical domain category (e.g., Routine Vital Signs, Respiratory).", nullable=False),
            _col("unitname", "string", "Default measurement unit when defined.", nullable=True, is_unit_column=True),
            _col("param_type", "string", "Measurement type (Numeric, Text, Checkbox, Solution, etc.).", nullable=False),
            _col("lownormalvalue", "float64", "Lower normal reference bound when defined (99.53% NULL preserved).", nullable=True, is_measurement=True),
            _col("highnormalvalue", "float64", "Upper normal reference bound when defined (99.45% NULL preserved).", nullable=True, is_measurement=True),
        ),
    ),
    TableSpec(
        source_rel_path="icu/chartevents.csv",
        module="icu",
        selected=True,
        target_name="icu_chartevents",
        clinical_domain="ICU stays and ICU clinical events",
        reason="Primary ICU vitals, ventilator settings, neurological assessments, and bedside clinical observations.",
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
            ForeignKeySpec(("stay_id",), "icustays", ("stay_id",), allow_null=False),
            ForeignKeySpec(("itemid",), "d_items", ("itemid",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("stay_id", "int64", "ICU stay identifier.", nullable=False),
            _drop("caregiver_id", "De-identified caregiver ID lacks role/specialty metadata and caregiver.csv is excluded."),
            _col("charttime", "datetime", "Clinical observation timestamp.", nullable=False),
            _col("storetime", "datetime", "Chart entry storage timestamp.", nullable=True),
            _col("itemid", "int64", "Foreign key to d_items defining the charted observation.", nullable=False),
            _col("value", "string", "Recorded observation value (numeric or categorical text).", nullable=False),
            _col("valuenum", "float64", "Numeric observation measurement; NULL preserved strictly for non-numeric entries.", nullable=True, is_measurement=True),
            _col("valueuom", "string", "Unit of measurement as charted.", nullable=True, is_unit_column=True),
            _col("warning", "nullable_int64", "Charting warning indicator (0/1) when recorded.", nullable=True),
        ),
    ),
    TableSpec(
        source_rel_path="icu/inputevents.csv",
        module="icu",
        selected=True,
        target_name="icu_inputevents",
        clinical_domain="ICU stays and ICU clinical events",
        reason="ICU continuous infusions, vasopressors, IV fluids, and enteral/parenteral inputs critical for ICU handoffs.",
        timestamp_pairs=(
            TimestampPairRule("starttime", "endtime", "flag", "Infusion endtime should not precede starttime; flagged if inverted."),
        ),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
            ForeignKeySpec(("stay_id",), "icustays", ("stay_id",), allow_null=False),
            ForeignKeySpec(("itemid",), "d_items", ("itemid",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("stay_id", "int64", "ICU stay identifier.", nullable=False),
            _drop("caregiver_id", "De-identified caregiver ID lacks role metadata."),
            _col("starttime", "datetime", "Infusion/input start timestamp.", nullable=False),
            _col("endtime", "datetime", "Infusion/input end timestamp.", nullable=False),
            _col("storetime", "datetime", "Record storage timestamp.", nullable=False),
            _col("itemid", "int64", "Foreign key to d_items identifying the administered fluid/medication.", nullable=False),
            _col("amount", "float64", "Administered amount over [starttime, endtime].", nullable=False, is_measurement=True),
            _col("amountuom", "string", "Unit of administered amount.", nullable=False, is_unit_column=True),
            _col("rate", "float64", "Infusion rate when continuous (NULL for boluses).", nullable=True, is_measurement=True),
            _col("rateuom", "string", "Infusion rate unit.", nullable=True, is_unit_column=True),
            _col("orderid", "int64", "Groups co-administered components of a single infusion order.", nullable=False),
            _col("linkorderid", "int64", "Links rate adjustments across a continuous infusion episode.", nullable=False),
            _col("ordercategoryname", "string", "High-level input category (e.g., Continuous Med, Fluids/Intake).", nullable=False),
            _drop("secondaryordercategoryname", "Secondary administrative grouping; primary ordercategoryname and itemid suffice."),
            _drop("ordercomponenttypedescription", "Low-level MetaVision UI component descriptor."),
            _col("ordercategorydescription", "string", "Delivery mode description (e.g., Continuous IV, Bolus).", nullable=False),
            _col("patientweight", "float64", "Patient weight (kg) used for weight-based dosing calculations.", nullable=False, is_measurement=True),
            _col("totalamount", "float64", "Total volume of fluid bag when applicable.", nullable=True, is_measurement=True),
            _col("totalamountuom", "string", "Unit of totalamount.", nullable=True, is_unit_column=True),
            _drop("isopenbag", "MetaVision bag-tracking operational flag not needed for clinical retrieval."),
            _drop("continueinnextdept", "Transfer workflow UI flag; transfers.csv tracks unit transitions directly."),
            _col("statusdescription", "string", "Infusion completion status (e.g., FinishedRunning, ChangeDose/Rate, Stopped).", nullable=False),
            _col("originalamount", "float64", "Originally ordered amount before adjustments.", nullable=False, is_measurement=True),
            _col("originalrate", "float64", "Originally ordered rate before adjustments.", nullable=False, is_measurement=True),
        ),
    ),
    TableSpec(
        source_rel_path="icu/outputevents.csv",
        module="icu",
        selected=True,
        target_name="icu_outputevents",
        clinical_domain="ICU stays and ICU clinical events",
        reason="ICU urine, drain, and fluid output measurements essential for fluid-balance handoff review.",
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
            ForeignKeySpec(("stay_id",), "icustays", ("stay_id",), allow_null=False),
            ForeignKeySpec(("itemid",), "d_items", ("itemid",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("stay_id", "int64", "ICU stay identifier.", nullable=False),
            _drop("caregiver_id", "De-identified caregiver ID lacks role metadata."),
            _col("charttime", "datetime", "Output measurement timestamp.", nullable=False),
            _col("storetime", "datetime", "Record storage timestamp.", nullable=False),
            _col("itemid", "int64", "Foreign key to d_items identifying output source (e.g., Foley, chest tube).", nullable=False),
            _col("value", "float64", "Measured output volume.", nullable=False, is_measurement=True),
            _col("valueuom", "string", "Output unit (e.g., mL).", nullable=False, is_unit_column=True),
        ),
    ),
    TableSpec(
        source_rel_path="icu/procedureevents.csv",
        module="icu",
        selected=True,
        target_name="icu_procedureevents",
        clinical_domain="Procedures and procedure descriptions",
        reason="Bedside ICU procedures (intubation, central lines, ventilation, dialysis) with start/end durations; normalizes uppercase ORIGINALAMOUNT and ORIGINALRATE.",
        timestamp_pairs=(
            TimestampPairRule("starttime", "endtime", "flag", "Procedure endtime should not precede starttime; flagged if inverted."),
        ),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
            ForeignKeySpec(("stay_id",), "icustays", ("stay_id",), allow_null=False),
            ForeignKeySpec(("itemid",), "d_items", ("itemid",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("stay_id", "int64", "ICU stay identifier.", nullable=False),
            _drop("caregiver_id", "De-identified caregiver ID is 16.49% missing and lacks clinician metadata."),
            _col("starttime", "datetime", "Procedure start timestamp.", nullable=False),
            _col("endtime", "datetime", "Procedure end timestamp.", nullable=False),
            _col("storetime", "datetime", "Record storage timestamp.", nullable=False),
            _col("itemid", "int64", "Foreign key to d_items identifying the ICU procedure.", nullable=False),
            _col("value", "float64", "Procedure duration/quantity value.", nullable=False, is_measurement=True),
            _col("valueuom", "string", "Unit for procedure value (e.g., min, hour, None).", nullable=False, is_unit_column=True),
            _col("location", "string", "Anatomical insertion/procedure site when applicable (75.95% NULL preserved).", nullable=True),
            _col("locationcategory", "string", "Anatomical site category when applicable.", nullable=True),
            _col("orderid", "int64", "Unique procedure order identifier.", nullable=False),
            _col("linkorderid", "int64", "Linked order identifier for related procedure updates.", nullable=False),
            _col("ordercategoryname", "string", "Clinical procedure category (e.g., Ventilation, Invasive Lines).", nullable=False),
            _col("ordercategorydescription", "string", "Procedure documentation type.", nullable=False),
            _col("patientweight", "float64", "Recorded patient weight at procedure time.", nullable=False, is_measurement=True),
            _drop("isopenbag", "MetaVision operational flag irrelevant to procedure review."),
            _drop("continueinnextdept", "Transfer workflow UI flag; transfers.csv tracks care-unit transitions directly."),
            _col("statusdescription", "string", "Procedure completion status.", nullable=False),
            _col(
                "ORIGINALAMOUNT",
                "float64",
                "Normalized from uppercase ORIGINALAMOUNT to lowercase originalamount for schema consistency with icu/inputevents.csv.",
                target_name="originalamount",
                nullable=False,
                is_measurement=True,
            ),
            _col(
                "ORIGINALRATE",
                "float64",
                "Normalized from uppercase ORIGINALRATE to lowercase originalrate and stored as float64 for consistency with icu/inputevents.csv.",
                target_name="originalrate",
                nullable=False,
                is_measurement=True,
            ),
        ),
    ),
    # --------------------------------------------------------------------------
    # 8. Transfers & Care-Unit History
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="hosp/transfers.csv",
        module="hosp",
        selected=True,
        target_name="transfers",
        clinical_domain="Transfers and care-unit history",
        reason="Complete chronological ward, ED, ICU, and discharge transitions supporting physician handoffs across care units.",
        primary_key=("transfer_id",),
        timestamp_pairs=(
            TimestampPairRule("intime", "outtime", "quarantine", "Transfer outtime must not precede intime when present."),
        ),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(
                ("hadm_id",),
                "admissions",
                ("hadm_id",),
                allow_null=True,
                null_explanation="ED-only visits without inpatient admission legitimately have NULL hadm_id (4.54% in demo cohort).",
            ),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "nullable_int64", "Hospital admission identifier; preserved as nullable integer for ED-only visits.", nullable=True),
            _col("transfer_id", "int64", "Primary transfer event identifier.", nullable=False),
            _col("eventtype", "string", "Transfer event type (ED, admit, transfer, discharge).", nullable=False),
            _col("careunit", "string", "Hospital ward or ICU care unit (NULL on discharge events).", nullable=True),
            _col("intime", "datetime", "Care-unit entry timestamp.", nullable=False),
            _col("outtime", "datetime", "Care-unit exit timestamp (NULL on discharge events).", nullable=True),
        ),
    ),
    # --------------------------------------------------------------------------
    # 9. Services & Longitudinal Outpatient Measurements (OMR)
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="hosp/services.csv",
        module="hosp",
        selected=True,
        target_name="services",
        clinical_domain="Services and relevant hospital history",
        reason="Tracks clinical service transitions (e.g., MED -> SURG -> CMED) directly reflecting physician team handoffs.",
        primary_key=("subject_id", "hadm_id", "transfertime", "curr_service"),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(("hadm_id",), "admissions", ("hadm_id",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "int64", "Hospital admission identifier.", nullable=False),
            _col("transfertime", "datetime", "Timestamp of clinical service assignment or handoff.", nullable=False),
            _col("prev_service", "string", "Prior clinical service (NULL on initial admission service; 86.21% NULL is clinically meaningful).", nullable=True),
            _col("curr_service", "string", "Current responsible clinical service.", nullable=False),
        ),
    ),
    TableSpec(
        source_rel_path="hosp/omr.csv",
        module="hosp",
        selected=True,
        target_name="omr",
        clinical_domain="Services and relevant hospital history",
        reason="Online Medical Record outpatient measurements (blood pressure, BMI, weight, height, eGFR) providing longitudinal baseline context between hospitalizations.",
        primary_key=("subject_id", "chartdate", "seq_num", "result_name"),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
        ),
        columns=(
            _col("subject_id", "int64", "Patient identifier (no hadm_id exists because OMR captures outpatient longitudinal visits).", nullable=False),
            _col("chartdate", "date", "Date of outpatient clinical measurement.", nullable=False),
            _col("seq_num", "int64", "Sequence index for multiple same-day measurements.", nullable=False),
            _col("result_name", "string", "Outpatient measurement name (e.g., Blood Pressure, BMI, Weight).", nullable=False),
            _col("result_value", "string", "Recorded value (kept as string because values include formatted strings such as systolic/diastolic BP).", nullable=False),
        ),
    ),
    # --------------------------------------------------------------------------
    # 10. Microbiology Information
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="hosp/microbiologyevents.csv",
        module="hosp",
        selected=True,
        target_name="microbiologyevents",
        clinical_domain="Microbiology information",
        reason="Culture specimens, identified organisms, antibiotic susceptibilities, and clinical comments; preserves nullable hadm_id and excludes 100%-empty quantity column.",
        primary_key=("microevent_id",),
        foreign_keys=(
            ForeignKeySpec(("subject_id",), "patients", ("subject_id",), allow_null=False),
            ForeignKeySpec(
                ("hadm_id",),
                "admissions",
                ("hadm_id",),
                allow_null=True,
                null_explanation="Outpatient, clinic, or ED cultures legitimately occur without an inpatient hadm_id (33.49% in demo cohort).",
            ),
        ),
        columns=(
            _col("microevent_id", "int64", "Primary microbiology event identifier.", nullable=False),
            _col("subject_id", "int64", "Patient identifier.", nullable=False),
            _col("hadm_id", "nullable_int64", "Hospital admission identifier; preserved as nullable integer.", nullable=True),
            _col("micro_specimen_id", "int64", "Groups tests/isolates from the same culture specimen.", nullable=False),
            _drop("order_provider_id", "89.55% missing and de-identified without clinician metadata."),
            _col("chartdate", "date", "Culture collection date.", nullable=False),
            _col("charttime", "datetime", "Culture collection timestamp (nullable when only date recorded).", nullable=True),
            _col("spec_itemid", "int64", "Specimen type item code.", nullable=False),
            _col("spec_type_desc", "string", "Specimen description (e.g., BLOOD CULTURE, URINE).", nullable=False),
            _col("test_seq", "int64", "Test sequence within specimen.", nullable=False),
            _col("storedate", "date", "Result storage date.", nullable=True),
            _col("storetime", "datetime", "Result storage timestamp.", nullable=True),
            _col("test_itemid", "int64", "Microbiology test code.", nullable=False),
            _col("test_name", "string", "Microbiology test name.", nullable=False),
            _col("org_itemid", "nullable_int64", "Identified organism code (NULL when no growth/negative culture).", nullable=True),
            _col("org_name", "string", "Identified organism name (56.61% NULL represents negative/no-growth cultures).", nullable=True),
            _col("isolate_num", "nullable_int64", "Isolate number when organism grown.", nullable=True),
            _drop("quantity", "100.00% empty column in MIMIC-IV Demo 2.2 audit; excluded per schema hygiene rules."),
            _col("ab_itemid", "nullable_int64", "Antibiotic susceptibility item code.", nullable=True),
            _col("ab_name", "string", "Tested antibiotic name.", nullable=True),
            _col("dilution_text", "string", "MIC dilution text (e.g., <=0.5).", nullable=True),
            _col("dilution_comparison", "string", "MIC comparison operator.", nullable=True),
            _col("dilution_value", "float64", "Numeric MIC dilution threshold when reported.", nullable=True, is_measurement=True),
            _col("interpretation", "string", "Susceptibility interpretation (S/I/R).", nullable=True),
            _col("comments", "string", "Microbiology clinical notes/comments (e.g., NO GROWTH).", nullable=True),
        ),
    ),
    # --------------------------------------------------------------------------
    # Excluded Tables (10 of 32 audited CSV tables)
    # --------------------------------------------------------------------------
    TableSpec(
        source_rel_path="demo_subject_id.csv",
        module="root",
        selected=False,
        reason="Cohort ID list (100 subject_ids) is fully redundant with hosp/patients.csv; used only as a read-only cohort verification reference.",
    ),
    TableSpec(
        source_rel_path="hosp/d_hcpcs.csv",
        module="hosp",
        selected=False,
        reason="HCPCS billing code dictionary (89,200 rows) is excluded because hosp/hcpcsevents.csv is excluded in Phase 1.",
    ),
    TableSpec(
        source_rel_path="hosp/hcpcsevents.csv",
        module="hosp",
        selected=False,
        reason="Only 61 outpatient/billing HCPCS rows exist in the demo cohort; clinical procedures are already captured in hosp/procedures_icd.csv and icu/procedureevents.csv.",
    ),
    TableSpec(
        source_rel_path="hosp/emar_detail.csv",
        module="hosp",
        selected=False,
        reason="Granular barcode-scan and IV-bag administration metadata (33 columns, >70% missing across most fields) is not needed for longitudinal physician handoffs; hosp/emar.csv and hosp/prescriptions.csv provide core medication records.",
    ),
    TableSpec(
        source_rel_path="hosp/poe.csv",
        module="hosp",
        selected=False,
        reason="Low-level computerized provider order-entry (CPOE) transaction logs duplicate higher-level clinical events captured in prescriptions, emar, labevents, microbiologyevents, and procedures_icd.",
    ),
    TableSpec(
        source_rel_path="hosp/poe_detail.csv",
        module="hosp",
        selected=False,
        reason="Auxiliary key-value detail table for hosp/poe.csv; excluded alongside hosp/poe.csv.",
    ),
    TableSpec(
        source_rel_path="hosp/provider.csv",
        module="hosp",
        selected=False,
        reason="Single-column de-identified provider_id list (40,508 rows) contains no clinician names, roles, or specialties.",
    ),
    TableSpec(
        source_rel_path="icu/caregiver.csv",
        module="icu",
        selected=False,
        reason="Single-column de-identified caregiver_id list (15,468 rows) contains no clinician role or specialty metadata.",
    ),
    TableSpec(
        source_rel_path="icu/datetimeevents.csv",
        module="icu",
        selected=False,
        reason="Date-valued ICU nursing documentation fields are secondary to primary ICU physiologic vitals (chartevents), infusions (inputevents), outputs (outputevents), and procedures (procedureevents).",
    ),
    TableSpec(
        source_rel_path="icu/ingredientevents.csv",
        module="icu",
        selected=False,
        reason="Component-level nutritional/fluid ingredient breakdowns of icu/inputevents.csv duplicate order-level infusion data already captured in icu/inputevents.csv.",
    ),
)

SELECTED_TABLE_SPECS: tuple[TableSpec, ...] = tuple(t for t in TABLE_SPECS if t.selected)
EXCLUDED_TABLE_SPECS: tuple[TableSpec, ...] = tuple(t for t in TABLE_SPECS if not t.selected)
TABLE_SPEC_BY_TARGET: dict[str, TableSpec] = {
    t.target_name: t for t in SELECTED_TABLE_SPECS if t.target_name is not None
}
