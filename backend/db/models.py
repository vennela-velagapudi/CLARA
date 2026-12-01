"""Normalized SQLAlchemy 2.0 ORM schema for CLARA (MIMIC-IV Demo 2.2).

Covers all 22 cleaned clinical and dictionary tables from Phase 1 plus the
future-ready `clinical_embeddings` vector storage table (23 tables total).

Design principles:
- Preserves original MIMIC-IV identifiers (`subject_id`, `hadm_id`, `stay_id`, `itemid`).
- Preserves nullable relationships (`hadm_id` nullable on `labevents`, `emar`,
  `transfers`, `microbiologyevents`; absent on outpatient `omr`).
- Preserves clinical codes (`icd_code`, `drg_code`, `ndc`, `gsn`, `formulary_drug_cd`,
  `emar_id`, `poe_id`) strictly as text (`String` / `Text`) so leading zeros never drop.
- Avoids duplicating dictionary descriptions in fact tables (joins via FK to
  `d_icd_diagnoses`, `d_icd_procedures`, `d_labitems`, `d_items`).
- Adds justified single and composite indexes for patient-scoped longitudinal queries.
- Keeps `clinical_embeddings` compatible with both pgvector-enabled PostgreSQL
  (`vector(384)`) and native PostgreSQL installations where pgvector is added later.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Double,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

NAMING_CONVENTION: dict[str, str] = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base with deterministic PostgreSQL constraint naming."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


# ==============================================================================
# 1. Patient Demographics
# ==============================================================================


class Patient(Base):
    __tablename__ = "patients"

    subject_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    gender: Mapped[str] = mapped_column(String(16), nullable=False)
    anchor_age: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    anchor_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    anchor_year_group: Mapped[str] = mapped_column(String(32), nullable=False)
    dod: Mapped[date | None] = mapped_column(Date, nullable=True)


# ==============================================================================
# 2. Hospital Admissions & Encounter History
# ==============================================================================


class Admission(Base):
    __tablename__ = "admissions"
    __table_args__ = (
        Index("ix_admissions_subject_admittime", "subject_id", "admittime"),
    )

    hadm_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    admittime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    dischtime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    deathtime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    admission_type: Mapped[str] = mapped_column(String(64), nullable=False)
    admission_location: Mapped[str] = mapped_column(String(128), nullable=False)
    discharge_location: Mapped[str | None] = mapped_column(String(128), nullable=True)
    insurance: Mapped[str] = mapped_column(String(64), nullable=False)
    language: Mapped[str] = mapped_column(String(64), nullable=False)
    marital_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    race: Mapped[str] = mapped_column(String(128), nullable=False)
    edregtime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    edouttime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    hospital_expire_flag: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_edouttime_before_edregtime: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )


# ==============================================================================
# 3. Diagnoses, Diagnosis Dictionary & DRG Codes
# ==============================================================================


class DIcdDiagnosis(Base):
    __tablename__ = "d_icd_diagnoses"

    icd_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    icd_version: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    long_title: Mapped[str] = mapped_column(Text, nullable=False)


class DiagnosisIcd(Base):
    __tablename__ = "diagnoses_icd"
    __table_args__ = (
        ForeignKeyConstraint(
            ["icd_code", "icd_version"],
            ["d_icd_diagnoses.icd_code", "d_icd_diagnoses.icd_version"],
            name="fk_diagnoses_icd_code_version_d_icd_diagnoses",
        ),
        Index("ix_diagnoses_icd_subject_hadm", "subject_id", "hadm_id"),
        Index("ix_diagnoses_icd_code_ver", "icd_code", "icd_version"),
    )

    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), primary_key=True
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), primary_key=True
    )
    seq_num: Mapped[int] = mapped_column(Integer, primary_key=True)
    icd_code: Mapped[str] = mapped_column(String(32), nullable=False)
    icd_version: Mapped[int] = mapped_column(SmallInteger, nullable=False)


class DrgCode(Base):
    __tablename__ = "drgcodes"
    __table_args__ = (
        Index("ix_drgcodes_subject_hadm", "subject_id", "hadm_id"),
    )

    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), primary_key=True
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), primary_key=True
    )
    drg_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    drg_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    drg_severity: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    drg_mortality: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)


# ==============================================================================
# 4. Laboratory Events & Lab Item Dictionary
# ==============================================================================


class DLabItem(Base):
    __tablename__ = "d_labitems"

    itemid: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str | None] = mapped_column(Text, nullable=True)
    fluid: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False)


class LabEvent(Base):
    __tablename__ = "labevents"
    __table_args__ = (
        Index("ix_labevents_subject_charttime", "subject_id", "charttime"),
        Index("ix_labevents_hadm_charttime", "hadm_id", "charttime"),
        Index("ix_labevents_subject_itemid_charttime", "subject_id", "itemid", "charttime"),
        Index("ix_labevents_storetime", "storetime"),
    )

    labevent_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=True
    )
    specimen_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    itemid: Mapped[int] = mapped_column(
        Integer, ForeignKey("d_labitems.itemid"), nullable=False
    )
    charttime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    storetime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    valuenum: Mapped[float | None] = mapped_column(Double, nullable=True)
    valueuom: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ref_range_lower: Mapped[float | None] = mapped_column(Double, nullable=True)
    ref_range_upper: Mapped[float | None] = mapped_column(Double, nullable=True)
    flag: Mapped[str | None] = mapped_column(String(32), nullable=True)
    priority: Mapped[str | None] = mapped_column(String(32), nullable=True)
    comments: Mapped[str | None] = mapped_column(Text, nullable=True)


# ==============================================================================
# 5, 6, 7. Pharmacy, Prescriptions & eMAR
# ==============================================================================


class Pharmacy(Base):
    __tablename__ = "pharmacy"
    __table_args__ = (
        Index("ix_pharmacy_subject_starttime", "subject_id", "starttime"),
        Index("ix_pharmacy_hadm_starttime", "hadm_id", "starttime"),
    )

    pharmacy_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=False
    )
    starttime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    stoptime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    medication: Mapped[str | None] = mapped_column(Text, nullable=True)
    proc_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    entertime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    verifiedtime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    route: Mapped[str | None] = mapped_column(String(64), nullable=True)
    frequency: Mapped[str | None] = mapped_column(String(64), nullable=True)
    disp_sched: Mapped[str | None] = mapped_column(String(128), nullable=True)
    infusion_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sliding_scale: Mapped[str | None] = mapped_column(String(32), nullable=True)
    doses_per_24_hrs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_interval: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dispensation: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_stoptime_before_starttime: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )


class Prescription(Base):
    __tablename__ = "prescriptions"
    __table_args__ = (
        Index("ix_prescriptions_subject_starttime", "subject_id", "starttime"),
        Index("ix_prescriptions_hadm_starttime", "hadm_id", "starttime"),
        Index("ix_prescriptions_pharmacy_id", "pharmacy_id"),
    )

    # Deterministic 1-based surrogate key from cleaned Parquet order for provenance & safe reruns.
    prescription_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=False
    )
    pharmacy_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    poe_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    starttime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    stoptime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    drug_type: Mapped[str] = mapped_column(String(32), nullable=False)
    drug: Mapped[str] = mapped_column(Text, nullable=False)
    formulary_drug_cd: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gsn: Mapped[str | None] = mapped_column(Text, nullable=True)
    ndc: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prod_strength: Mapped[str | None] = mapped_column(Text, nullable=True)
    dose_val_rx: Mapped[str | None] = mapped_column(String(128), nullable=True)
    dose_unit_rx: Mapped[str | None] = mapped_column(String(64), nullable=True)
    form_val_disp: Mapped[str | None] = mapped_column(String(128), nullable=True)
    form_unit_disp: Mapped[str | None] = mapped_column(String(64), nullable=True)
    doses_per_24_hrs: Mapped[int | None] = mapped_column(Integer, nullable=True)
    route: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_stoptime_before_starttime: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )


class Emar(Base):
    __tablename__ = "emar"
    __table_args__ = (
        Index("ix_emar_subject_charttime", "subject_id", "charttime"),
        Index("ix_emar_hadm_charttime", "hadm_id", "charttime"),
        Index("ix_emar_storetime", "storetime"),
    )

    emar_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=True
    )
    emar_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    pharmacy_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    charttime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    medication: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_txt: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scheduletime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    storetime: Mapped[datetime] = mapped_column(DateTime, nullable=False)


# ==============================================================================
# 8. Procedures & Procedure Dictionary
# ==============================================================================


class DIcdProcedure(Base):
    __tablename__ = "d_icd_procedures"

    icd_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    icd_version: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    long_title: Mapped[str] = mapped_column(Text, nullable=False)


class ProcedureIcd(Base):
    __tablename__ = "procedures_icd"
    __table_args__ = (
        ForeignKeyConstraint(
            ["icd_code", "icd_version"],
            ["d_icd_procedures.icd_code", "d_icd_procedures.icd_version"],
            name="fk_procedures_icd_code_version_d_icd_procedures",
        ),
        Index("ix_procedures_icd_subject_hadm", "subject_id", "hadm_id"),
        Index("ix_procedures_icd_code_ver", "icd_code", "icd_version"),
    )

    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), primary_key=True
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), primary_key=True
    )
    seq_num: Mapped[int] = mapped_column(Integer, primary_key=True)
    chartdate: Mapped[date] = mapped_column(Date, primary_key=True)
    icd_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    icd_version: Mapped[int] = mapped_column(SmallInteger, primary_key=True)


# ==============================================================================
# 9, 10, 11, 12, 13. ICU Stays, Item Dictionary & ICU Clinical Events
# ==============================================================================


class IcuStay(Base):
    __tablename__ = "icustays"
    __table_args__ = (
        Index("ix_icustays_subject_intime", "subject_id", "intime"),
        Index("ix_icustays_hadm_id", "hadm_id"),
    )

    stay_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=False
    )
    first_careunit: Mapped[str] = mapped_column(String(128), nullable=False)
    last_careunit: Mapped[str] = mapped_column(String(128), nullable=False)
    intime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    outtime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    los: Mapped[float] = mapped_column(Double, nullable=False)


class DItem(Base):
    __tablename__ = "d_items"

    itemid: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)
    abbreviation: Mapped[str] = mapped_column(String(128), nullable=False)
    linksto: Mapped[str] = mapped_column(String(64), nullable=False)
    category: Mapped[str] = mapped_column(String(128), nullable=False)
    unitname: Mapped[str | None] = mapped_column(String(64), nullable=True)
    param_type: Mapped[str] = mapped_column(String(64), nullable=False)
    lownormalvalue: Mapped[float | None] = mapped_column(Double, nullable=True)
    highnormalvalue: Mapped[float | None] = mapped_column(Double, nullable=True)


class IcuChartEvent(Base):
    __tablename__ = "icu_chartevents"
    __table_args__ = (
        Index("ix_icu_chartevents_subject_charttime", "subject_id", "charttime"),
        Index("ix_icu_chartevents_stay_itemid_charttime", "stay_id", "itemid", "charttime"),
        Index("ix_icu_chartevents_hadm_id", "hadm_id"),
    )

    chartevent_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=False
    )
    stay_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("icustays.stay_id"), nullable=False
    )
    charttime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    storetime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    itemid: Mapped[int] = mapped_column(
        Integer, ForeignKey("d_items.itemid"), nullable=False
    )
    value: Mapped[str] = mapped_column(Text, nullable=False)
    valuenum: Mapped[float | None] = mapped_column(Double, nullable=True)
    valueuom: Mapped[str | None] = mapped_column(String(64), nullable=True)
    warning: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)


class IcuInputEvent(Base):
    __tablename__ = "icu_inputevents"
    __table_args__ = (
        Index("ix_icu_inputevents_subject_starttime", "subject_id", "starttime"),
        Index("ix_icu_inputevents_stay_starttime_endtime", "stay_id", "starttime", "endtime"),
        Index("ix_icu_inputevents_itemid", "itemid"),
    )

    inputevent_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=False
    )
    stay_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("icustays.stay_id"), nullable=False
    )
    starttime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    endtime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    storetime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    itemid: Mapped[int] = mapped_column(
        Integer, ForeignKey("d_items.itemid"), nullable=False
    )
    amount: Mapped[float] = mapped_column(Double, nullable=False)
    amountuom: Mapped[str] = mapped_column(String(64), nullable=False)
    rate: Mapped[float | None] = mapped_column(Double, nullable=True)
    rateuom: Mapped[str | None] = mapped_column(String(64), nullable=True)
    orderid: Mapped[int] = mapped_column(BigInteger, nullable=False)
    linkorderid: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ordercategoryname: Mapped[str] = mapped_column(String(128), nullable=False)
    ordercategorydescription: Mapped[str] = mapped_column(String(128), nullable=False)
    patientweight: Mapped[float] = mapped_column(Double, nullable=False)
    totalamount: Mapped[float | None] = mapped_column(Double, nullable=True)
    totalamountuom: Mapped[str | None] = mapped_column(String(64), nullable=True)
    statusdescription: Mapped[str] = mapped_column(String(64), nullable=False)
    originalamount: Mapped[float] = mapped_column(Double, nullable=False)
    originalrate: Mapped[float] = mapped_column(Double, nullable=False)
    is_endtime_before_starttime: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )


class IcuOutputEvent(Base):
    __tablename__ = "icu_outputevents"
    __table_args__ = (
        Index("ix_icu_outputevents_subject_charttime", "subject_id", "charttime"),
        Index("ix_icu_outputevents_stay_itemid_charttime", "stay_id", "itemid", "charttime"),
    )

    outputevent_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=False
    )
    stay_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("icustays.stay_id"), nullable=False
    )
    charttime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    storetime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    itemid: Mapped[int] = mapped_column(
        Integer, ForeignKey("d_items.itemid"), nullable=False
    )
    value: Mapped[float] = mapped_column(Double, nullable=False)
    valueuom: Mapped[str] = mapped_column(String(64), nullable=False)


class IcuProcedureEvent(Base):
    __tablename__ = "icu_procedureevents"
    __table_args__ = (
        Index("ix_icu_procedureevents_subject_starttime", "subject_id", "starttime"),
        Index("ix_icu_procedureevents_stay_starttime_endtime", "stay_id", "starttime", "endtime"),
        Index("ix_icu_procedureevents_itemid", "itemid"),
    )

    procedureevent_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=False
    )
    stay_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("icustays.stay_id"), nullable=False
    )
    starttime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    endtime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    storetime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    itemid: Mapped[int] = mapped_column(
        Integer, ForeignKey("d_items.itemid"), nullable=False
    )
    value: Mapped[float] = mapped_column(Double, nullable=False)
    valueuom: Mapped[str] = mapped_column(String(64), nullable=False)
    location: Mapped[str | None] = mapped_column(String(128), nullable=True)
    locationcategory: Mapped[str | None] = mapped_column(String(128), nullable=True)
    orderid: Mapped[int] = mapped_column(BigInteger, nullable=False)
    linkorderid: Mapped[int] = mapped_column(BigInteger, nullable=False)
    ordercategoryname: Mapped[str] = mapped_column(String(128), nullable=False)
    ordercategorydescription: Mapped[str] = mapped_column(String(128), nullable=False)
    patientweight: Mapped[float] = mapped_column(Double, nullable=False)
    statusdescription: Mapped[str] = mapped_column(String(64), nullable=False)
    originalamount: Mapped[float] = mapped_column(Double, nullable=False)
    originalrate: Mapped[float] = mapped_column(Double, nullable=False)
    is_endtime_before_starttime: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )


# ==============================================================================
# 14. Hospital Transfers
# ==============================================================================


class Transfer(Base):
    __tablename__ = "transfers"
    __table_args__ = (
        Index("ix_transfers_subject_intime", "subject_id", "intime"),
        Index("ix_transfers_hadm_id", "hadm_id"),
    )

    transfer_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=True
    )
    eventtype: Mapped[str] = mapped_column(String(32), nullable=False)
    careunit: Mapped[str | None] = mapped_column(String(128), nullable=True)
    intime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    outtime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


# ==============================================================================
# 15. Clinical Services
# ==============================================================================


class Service(Base):
    __tablename__ = "services"
    __table_args__ = (
        Index("ix_services_hadm_transfertime", "hadm_id", "transfertime"),
    )

    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), primary_key=True
    )
    hadm_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), primary_key=True
    )
    transfertime: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    prev_service: Mapped[str | None] = mapped_column(String(32), nullable=True)
    curr_service: Mapped[str] = mapped_column(String(32), primary_key=True)


# ==============================================================================
# 16. Outpatient Medical Records (OMR)
# ==============================================================================


class Omr(Base):
    __tablename__ = "omr"
    __table_args__ = (
        Index("ix_omr_subject_chartdate", "subject_id", "chartdate"),
    )

    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), primary_key=True
    )
    chartdate: Mapped[date] = mapped_column(Date, primary_key=True)
    seq_num: Mapped[int] = mapped_column(Integer, primary_key=True)
    result_name: Mapped[str] = mapped_column(String(128), primary_key=True)
    result_value: Mapped[str] = mapped_column(String(128), nullable=False)


# ==============================================================================
# 17. Microbiology Events
# ==============================================================================


class MicrobiologyEvent(Base):
    __tablename__ = "microbiologyevents"
    __table_args__ = (
        Index("ix_microbiology_subject_chartdate", "subject_id", "chartdate"),
        Index("ix_microbiology_hadm_id", "hadm_id"),
        Index("ix_microbiology_storetime", "storetime"),
    )

    microevent_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    hadm_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=True
    )
    micro_specimen_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chartdate: Mapped[date] = mapped_column(Date, nullable=False)
    charttime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    spec_itemid: Mapped[int] = mapped_column(Integer, nullable=False)
    spec_type_desc: Mapped[str] = mapped_column(String(128), nullable=False)
    test_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    storedate: Mapped[date | None] = mapped_column(Date, nullable=True)
    storetime: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    test_itemid: Mapped[int] = mapped_column(Integer, nullable=False)
    test_name: Mapped[str] = mapped_column(String(128), nullable=False)
    org_itemid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    org_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    isolate_num: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    ab_itemid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ab_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    dilution_text: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dilution_comparison: Mapped[str | None] = mapped_column(String(32), nullable=True)
    dilution_value: Mapped[float | None] = mapped_column(Double, nullable=True)
    interpretation: Mapped[str | None] = mapped_column(String(32), nullable=True)
    comments: Mapped[str | None] = mapped_column(Text, nullable=True)


# ==============================================================================
# Future-Ready Vector Storage (pgvector-compatible; 0 rows generated in Phase 2)
# ==============================================================================


class ClinicalEmbedding(Base):
    """Patient-scoped pgvector(768) storage table for local clinical embeddings.

    Notes:
    - Uses native PostgreSQL `vector(768)` (pgvector 0.8.7+, aligned with local
      Ollama `nomic-embed-text`) with an HNSW cosine index (`vector_cosine_ops`)
      provisioned by Alembic migration `0003_enable_pgvector_768`.
    - Falls back to `JSON` only on SQLite for lightweight in-memory unit tests.
    """

    __tablename__ = "clinical_embeddings"
    __table_args__ = (
        UniqueConstraint(
            "source_table",
            "source_record_id",
            "embedding_model",
            name="uq_clinical_embeddings_source_model",
        ),
        Index("ix_clinical_embeddings_subject_id", "subject_id"),
        Index("ix_clinical_embeddings_hadm_id", "hadm_id"),
        Index("ix_clinical_embeddings_source", "source_table", "source_record_id"),
    )

    embedding_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    subject_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=True
    )
    hadm_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("admissions.hadm_id"), nullable=True
    )
    stay_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("icustays.stay_id"), nullable=True
    )
    source_table: Mapped[str] = mapped_column(String(64), nullable=False)
    source_record_id: Mapped[str] = mapped_column(String(128), nullable=False)
    content_reference: Mapped[str] = mapped_column(String(256), nullable=False)
    content_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)
    embedding_dimension: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(768).with_variant(JSON(), "sqlite"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, server_default="{}"
    )


# ==============================================================================
# Phase 3D — Patient-Specific Persistent Chatbot Sessions & Messages
# ==============================================================================


class PatientChatSession(Base):
    """Dedicated per-clinician, per-patient persistent chatbot session.

    Phase 6C ownership rules:
    - Authenticated clinicians own independent sessions scoped to `(owner_user_id, subject_id)`.
    - Pre-Phase-6C legacy sessions are preserved with `owner_user_id=None, is_legacy=True`
      and are never exposed to or claimable by normal clinician endpoints.
    """

    __tablename__ = "patient_chat_sessions"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "subject_id",
            name="uq_patient_chat_sessions_session_subject",
        ),
        UniqueConstraint(
            "session_id",
            "subject_id",
            "owner_user_id",
            name="uq_patient_chat_sessions_session_subject_owner",
        ),
        Index(
            "uq_patient_chat_sessions_owner_subject",
            "owner_user_id",
            "subject_id",
            unique=True,
            postgresql_where=text("owner_user_id IS NOT NULL"),
            sqlite_where=text("owner_user_id IS NOT NULL"),
        ),
        Index(
            "uq_patient_chat_sessions_dev_subject",
            "subject_id",
            unique=True,
            postgresql_where=text("owner_user_id IS NULL AND is_legacy IS FALSE"),
            sqlite_where=text("owner_user_id IS NULL AND is_legacy = 0"),
        ),
        Index("ix_patient_chat_sessions_subject_id", "subject_id"),
        Index("ix_patient_chat_sessions_owner_subject", "owner_user_id", "subject_id"),
    )

    session_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    owner_user_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=True,
    )
    is_legacy: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class PatientChatMessage(Base):
    """Individual user or assistant message locked to `(session_id, subject_id, owner_user_id)`."""

    __tablename__ = "patient_chat_messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "subject_id"],
            ["patient_chat_sessions.session_id", "patient_chat_sessions.subject_id"],
            ondelete="CASCADE",
            name="fk_patient_chat_messages_session_subject",
        ),
        ForeignKeyConstraint(
            ["session_id", "subject_id", "owner_user_id"],
            [
                "patient_chat_sessions.session_id",
                "patient_chat_sessions.subject_id",
                "patient_chat_sessions.owner_user_id",
            ],
            ondelete="CASCADE",
            name="fk_patient_chat_messages_session_subject_owner",
        ),
        Index("ix_patient_chat_messages_subject_created", "subject_id", "created_at", "message_id"),
        Index("ix_patient_chat_messages_session_created", "session_id", "created_at", "message_id"),
        Index("ix_patient_chat_messages_owner_subject", "owner_user_id", "subject_id"),
    )

    message_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    session_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), nullable=False
    )
    subject_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("patients.subject_id"), nullable=False
    )
    owner_user_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=True,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    answer_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    generation_mode: Mapped[str | None] = mapped_column(String(40), nullable=True)
    model_used: Mapped[str | None] = mapped_column(String(128), nullable=True)
    fallback_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    routed_domains_json: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=list
    )
    direct_facts_json: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=list
    )
    derived_observations_json: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=list
    )
    missing_info_json: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=list
    )
    cited_references_json: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=list
    )
    evidence_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"), nullable=False, default=list
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# ==============================================================================
# Phase 6A — Clinician Authentication Accounts & Refresh-Token Sessions
# ==============================================================================


class User(Base):
    """Individual clinician or authorized staff account for CLARA authentication."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("email", name="uq_users_email"),
        CheckConstraint(
            "role IN ('doctor', 'admin', 'auditor')",
            name="ck_users_role_valid",
        ),
        Index("ix_users_email", "email"),
        Index("ix_users_role_active", "role", "is_active"),
    )

    user_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, server_default="doctor")
    department: Mapped[str | None] = mapped_column(String(120), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    failed_login_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class AuthSession(Base):
    """Server-side refresh-token session tracking rotation, replay detection, and revocation."""

    __tablename__ = "auth_sessions"
    __table_args__ = (
        UniqueConstraint("refresh_token_hash", name="uq_auth_sessions_refresh_token_hash"),
        Index("ix_auth_sessions_user_id", "user_id"),
        Index("ix_auth_sessions_token_family_id", "token_family_id"),
        Index("ix_auth_sessions_refresh_token_hash", "refresh_token_hash"),
        Index("ix_auth_sessions_expires_at", "expires_at"),
        Index("ix_auth_sessions_user_active", "user_id", "revoked_at", "expires_at"),
    )

    session_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    token_family_id: Mapped[str] = mapped_column(String(36), nullable=False)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    replaced_by_session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revocation_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


# ==============================================================================
# Phase 6C — Clinician-to-Patient Assignment Authorization
# ==============================================================================


class DoctorPatientAssignment(Base):
    """Auditable assignment linking a clinician (`doctor` or `auditor`) to a patient.

    - Enforces at most one active assignment per `(doctor_user_id, subject_id)` via a
      partial unique index (`WHERE is_active IS TRUE`).
    - Revoking an assignment sets `is_active=False` and `revoked_at=now()`, preserving
      full historical assignment records without deleting rows.
    """

    __tablename__ = "doctor_patient_assignments"
    __table_args__ = (
        Index(
            "uq_doctor_patient_assignments_active",
            "doctor_user_id",
            "subject_id",
            unique=True,
            postgresql_where=text("is_active IS TRUE"),
            sqlite_where=text("is_active = 1"),
        ),
        Index("ix_doctor_patient_assignments_doctor_active", "doctor_user_id", "is_active"),
        Index("ix_doctor_patient_assignments_subject_active", "subject_id", "is_active"),
        Index("ix_doctor_patient_assignments_assigned_by", "assigned_by_user_id"),
    )

    assignment_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    doctor_user_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("patients.subject_id"),
        nullable=False,
    )
    assigned_by_user_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ==============================================================================
# Phase 6E — Tamper-Evident Security Audit Logs & Shared Rate-Limit Buckets
# ==============================================================================


class AuditLog(Base):
    """Append-only, SHA-256 hash-chained security and clinical-access audit log.

    Security guarantees:
    - Never stores passwords, tokens, headers, clinical free-text, prompts, or LLM outputs.
    - PostgreSQL trigger prevents ordinary UPDATE/DELETE mutations on existing rows.
    - `previous_hash` + `event_hash` form a deterministic SHA-256 hash chain for tamper detection.
    """

    __tablename__ = "audit_logs"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_audit_logs_event_id"),
        UniqueConstraint("event_hash", name="uq_audit_logs_event_hash"),
        Index("ix_audit_logs_occurred_at", "occurred_at"),
        Index("ix_audit_logs_actor_occurred", "actor_user_id", "occurred_at"),
        Index("ix_audit_logs_action_outcome", "action", "outcome"),
        Index("ix_audit_logs_subject_occurred", "subject_id", "occurred_at"),
        Index("ix_audit_logs_request_id", "request_id"),
        Index("ix_audit_logs_resource", "resource_type", "resource_id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    event_id: Mapped[str] = mapped_column(String(36), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    actor_user_id: Mapped[int | None] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        ForeignKey("users.user_id", ondelete="SET NULL"),
        nullable=True,
    )
    actor_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    subject_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(256), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=dict,
        server_default="{}",
    )
    previous_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    event_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class RateLimitBucket(Base):
    """Shared PostgreSQL-backed fixed-window rate-limit counter for multi-worker deployments."""

    __tablename__ = "rate_limit_buckets"
    __table_args__ = (Index("ix_rate_limit_buckets_updated_at", "updated_at"),)

    bucket_key: Mapped[str] = mapped_column(String(160), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class DoctorRecentPatient(Base):
    """Per-clinician persistent record of recently opened patient profiles.

    - Enforces uniqueness on `(doctor_user_id, subject_id)` so repeated visits update
      `last_opened_at` in place without creating duplicate entries.
    - Strictly scoped to the authenticated clinician (`doctor_user_id`).
    """

    __tablename__ = "doctor_recent_patients"
    __table_args__ = (
        UniqueConstraint(
            "doctor_user_id",
            "subject_id",
            name="uq_doctor_recent_patients_doctor_subject",
        ),
        Index(
            "ix_doctor_recent_patients_doctor_opened",
            "doctor_user_id",
            "last_opened_at",
        ),
        Index("ix_doctor_recent_patients_subject_id", "subject_id"),
    )

    activity_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
    )
    doctor_user_id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        ForeignKey("users.user_id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("patients.subject_id", ondelete="CASCADE"),
        nullable=False,
    )
    last_opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
