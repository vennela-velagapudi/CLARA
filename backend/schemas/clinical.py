"""Patient-scoped clinical Pydantic schemas preserving nullable fields and text codes."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class PatientSummaryItem(BaseModel):
    """Summary demographics and encounter counts for patient directory listing."""

    model_config = ConfigDict(from_attributes=True)

    subject_id: int
    gender: str
    anchor_age: int
    anchor_year: int
    anchor_year_group: str
    dod: date | None = None
    admission_count: int = 0
    icu_stay_count: int = 0


class RecentPatientItem(BaseModel):
    """Recently opened patient summary scoped strictly to the authenticated clinician."""

    model_config = ConfigDict(from_attributes=True)

    activity_id: int
    subject_id: int
    gender: str
    anchor_age: int
    anchor_year: int
    anchor_year_group: str
    dod: date | None = None
    admission_count: int = 0
    icu_stay_count: int = 0
    last_opened_at: datetime


class RecentPatientsResponse(BaseModel):
    """Ordered list of the authenticated clinician's most recently opened unique patients."""

    items: list[RecentPatientItem] = Field(default_factory=list)
    total: int = 0


class PatientDomainCounts(BaseModel):
    admissions: int = 0
    icustays: int = 0
    diagnoses_icd: int = 0
    drgcodes: int = 0
    labevents: int = 0
    prescriptions: int = 0
    emar: int = 0
    pharmacy: int = 0
    procedures_icd: int = 0
    icu_procedureevents: int = 0
    transfers: int = 0
    services: int = 0
    microbiologyevents: int = 0
    omr: int = 0


class PatientDetailResponse(BaseModel):
    """Patient demographics, domain coverage counts, and explicit dataset-scope notices."""

    subject_id: int
    gender: str
    anchor_age: int
    anchor_year: int
    anchor_year_group: str
    dod: date | None = None
    domain_counts: PatientDomainCounts
    notes_module_available: bool = False
    missing_data_notices: list[str] = Field(default_factory=list)


class AdmissionItem(BaseModel):
    hadm_id: int
    subject_id: int
    admittime: datetime
    dischtime: datetime
    deathtime: datetime | None = None
    admission_type: str
    admission_location: str
    discharge_location: str | None = None
    insurance: str
    language: str
    marital_status: str | None = None
    race: str
    edregtime: datetime | None = None
    edouttime: datetime | None = None
    hospital_expire_flag: int
    is_edouttime_before_edregtime: bool
    source_reference: str


class DiagnosisItem(BaseModel):
    subject_id: int
    hadm_id: int
    seq_num: int
    icd_code: str
    icd_version: int
    long_title: str
    admittime: datetime | None = None
    source_reference: str


class LabEventItem(BaseModel):
    labevent_id: int
    subject_id: int
    hadm_id: int | None = None
    specimen_id: int
    itemid: int
    label: str | None = None
    fluid: str
    category: str
    charttime: datetime
    storetime: datetime | None = None
    value: str | None = None
    valuenum: float | None = None
    valueuom: str | None = None
    ref_range_lower: float | None = None
    ref_range_upper: float | None = None
    flag: str | None = None
    priority: str | None = None
    comments: str | None = None
    source_reference: str


class MedicationItem(BaseModel):
    prescription_id: int
    subject_id: int
    hadm_id: int
    pharmacy_id: int
    poe_id: str | None = None
    starttime: datetime
    stoptime: datetime | None = None
    drug_type: str
    drug: str
    formulary_drug_cd: str | None = None
    gsn: str | None = None
    ndc: str | None = None
    prod_strength: str | None = None
    dose_val_rx: str | None = None
    dose_unit_rx: str | None = None
    form_val_disp: str | None = None
    form_unit_disp: str | None = None
    doses_per_24_hrs: int | None = None
    route: str | None = None
    is_stoptime_before_starttime: bool
    source_reference: str


class ProcedureItem(BaseModel):
    procedure_source: str  # "procedures_icd" or "icu_procedureevents"
    subject_id: int
    hadm_id: int
    stay_id: int | None = None
    event_date_or_time: datetime
    code_or_itemid: str
    code_system: str
    description: str
    seq_num: int | None = None
    value: float | None = None
    valueuom: str | None = None
    location: str | None = None
    statusdescription: str | None = None
    source_reference: str


class IcuStayItem(BaseModel):
    stay_id: int
    subject_id: int
    hadm_id: int
    first_careunit: str
    last_careunit: str
    intime: datetime
    outtime: datetime
    los: float
    source_reference: str


class TransferItem(BaseModel):
    transfer_id: int
    subject_id: int
    hadm_id: int | None = None
    eventtype: str
    careunit: str | None = None
    intime: datetime
    outtime: datetime | None = None
    source_reference: str


class ServiceItem(BaseModel):
    subject_id: int
    hadm_id: int
    transfertime: datetime
    prev_service: str | None = None
    curr_service: str
    source_reference: str


class MicrobiologyItem(BaseModel):
    microevent_id: int
    subject_id: int
    hadm_id: int | None = None
    chartdate: date
    charttime: datetime | None = None
    spec_type_desc: str
    test_name: str
    org_name: str | None = None
    ab_name: str | None = None
    interpretation: str | None = None
    comments: str | None = None
    source_reference: str


class TimelineEventItem(BaseModel):
    event_type: str
    event_time: datetime
    subject_id: int
    hadm_id: int | None = None
    stay_id: int | None = None
    title: str
    details: dict[str, object | None] = Field(default_factory=dict)
    source_reference: str
