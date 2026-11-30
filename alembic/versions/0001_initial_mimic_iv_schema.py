"""Initial CLARA MIMIC-IV Demo 2.2 relational schema and pgvector-ready embeddings table.

Revision ID: 0001_initial_mimic_iv
Revises: None
Create Date: 2026-11-30
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_mimic_iv"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_pgvector_available() -> bool:
    """Return True if running online against PostgreSQL where pgvector extension is installed."""
    if op.get_context().as_sql:
        return False
    conn = op.get_bind()
    row = conn.execute(
        sa.text("SELECT 1 FROM pg_available_extensions WHERE name = 'vector';")
    ).first()
    return row is not None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Patients
    # ------------------------------------------------------------------
    op.create_table(
        "patients",
        sa.Column("subject_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("gender", sa.String(length=16), nullable=False),
        sa.Column("anchor_age", sa.SmallInteger(), nullable=False),
        sa.Column("anchor_year", sa.SmallInteger(), nullable=False),
        sa.Column("anchor_year_group", sa.String(length=32), nullable=False),
        sa.Column("dod", sa.Date(), nullable=True),
        sa.PrimaryKeyConstraint("subject_id", name="pk_patients"),
    )

    # ------------------------------------------------------------------
    # 2. Admissions
    # ------------------------------------------------------------------
    op.create_table(
        "admissions",
        sa.Column("hadm_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("admittime", sa.DateTime(), nullable=False),
        sa.Column("dischtime", sa.DateTime(), nullable=False),
        sa.Column("deathtime", sa.DateTime(), nullable=True),
        sa.Column("admission_type", sa.String(length=64), nullable=False),
        sa.Column("admission_location", sa.String(length=128), nullable=False),
        sa.Column("discharge_location", sa.String(length=128), nullable=True),
        sa.Column("insurance", sa.String(length=64), nullable=False),
        sa.Column("language", sa.String(length=64), nullable=False),
        sa.Column("marital_status", sa.String(length=64), nullable=True),
        sa.Column("race", sa.String(length=128), nullable=False),
        sa.Column("edregtime", sa.DateTime(), nullable=True),
        sa.Column("edouttime", sa.DateTime(), nullable=True),
        sa.Column("hospital_expire_flag", sa.SmallInteger(), nullable=False),
        sa.Column(
            "is_edouttime_before_edregtime",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_admissions_subject_id_patients"),
        sa.PrimaryKeyConstraint("hadm_id", name="pk_admissions"),
    )
    op.create_index("ix_admissions_subject_admittime", "admissions", ["subject_id", "admittime"])

    # ------------------------------------------------------------------
    # 3. Dictionaries (d_icd_diagnoses, d_icd_procedures, d_labitems, d_items)
    # ------------------------------------------------------------------
    op.create_table(
        "d_icd_diagnoses",
        sa.Column("icd_code", sa.String(length=32), nullable=False),
        sa.Column("icd_version", sa.SmallInteger(), nullable=False),
        sa.Column("long_title", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("icd_code", "icd_version", name="pk_d_icd_diagnoses"),
    )

    op.create_table(
        "d_icd_procedures",
        sa.Column("icd_code", sa.String(length=32), nullable=False),
        sa.Column("icd_version", sa.SmallInteger(), nullable=False),
        sa.Column("long_title", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("icd_code", "icd_version", name="pk_d_icd_procedures"),
    )

    op.create_table(
        "d_labitems",
        sa.Column("itemid", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column("fluid", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("itemid", name="pk_d_labitems"),
    )

    op.create_table(
        "d_items",
        sa.Column("itemid", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("abbreviation", sa.String(length=128), nullable=False),
        sa.Column("linksto", sa.String(length=64), nullable=False),
        sa.Column("category", sa.String(length=128), nullable=False),
        sa.Column("unitname", sa.String(length=64), nullable=True),
        sa.Column("param_type", sa.String(length=64), nullable=False),
        sa.Column("lownormalvalue", sa.Double(), nullable=True),
        sa.Column("highnormalvalue", sa.Double(), nullable=True),
        sa.PrimaryKeyConstraint("itemid", name="pk_d_items"),
    )

    # ------------------------------------------------------------------
    # 4. Diagnoses & DRG Codes
    # ------------------------------------------------------------------
    op.create_table(
        "diagnoses_icd",
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("seq_num", sa.Integer(), nullable=False),
        sa.Column("icd_code", sa.String(length=32), nullable=False),
        sa.Column("icd_version", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_diagnoses_icd_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_diagnoses_icd_hadm_id_admissions"),
        sa.ForeignKeyConstraint(
            ["icd_code", "icd_version"],
            ["d_icd_diagnoses.icd_code", "d_icd_diagnoses.icd_version"],
            name="fk_diagnoses_icd_code_version_d_icd_diagnoses",
        ),
        sa.PrimaryKeyConstraint("subject_id", "hadm_id", "seq_num", name="pk_diagnoses_icd"),
    )
    op.create_index("ix_diagnoses_icd_subject_hadm", "diagnoses_icd", ["subject_id", "hadm_id"])
    op.create_index("ix_diagnoses_icd_code_ver", "diagnoses_icd", ["icd_code", "icd_version"])

    op.create_table(
        "drgcodes",
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("drg_type", sa.String(length=32), nullable=False),
        sa.Column("drg_code", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("drg_severity", sa.SmallInteger(), nullable=True),
        sa.Column("drg_mortality", sa.SmallInteger(), nullable=True),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_drgcodes_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_drgcodes_hadm_id_admissions"),
        sa.PrimaryKeyConstraint("subject_id", "hadm_id", "drg_type", "drg_code", name="pk_drgcodes"),
    )
    op.create_index("ix_drgcodes_subject_hadm", "drgcodes", ["subject_id", "hadm_id"])

    # ------------------------------------------------------------------
    # 5. Laboratory Events (nullable hadm_id preserved)
    # ------------------------------------------------------------------
    op.create_table(
        "labevents",
        sa.Column("labevent_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=True),
        sa.Column("specimen_id", sa.BigInteger(), nullable=False),
        sa.Column("itemid", sa.Integer(), nullable=False),
        sa.Column("charttime", sa.DateTime(), nullable=False),
        sa.Column("storetime", sa.DateTime(), nullable=True),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("valuenum", sa.Double(), nullable=True),
        sa.Column("valueuom", sa.String(length=64), nullable=True),
        sa.Column("ref_range_lower", sa.Double(), nullable=True),
        sa.Column("ref_range_upper", sa.Double(), nullable=True),
        sa.Column("flag", sa.String(length=32), nullable=True),
        sa.Column("priority", sa.String(length=32), nullable=True),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_labevents_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_labevents_hadm_id_admissions"),
        sa.ForeignKeyConstraint(["itemid"], ["d_labitems.itemid"], name="fk_labevents_itemid_d_labitems"),
        sa.PrimaryKeyConstraint("labevent_id", name="pk_labevents"),
    )
    op.create_index("ix_labevents_subject_charttime", "labevents", ["subject_id", "charttime"])
    op.create_index("ix_labevents_hadm_charttime", "labevents", ["hadm_id", "charttime"])
    op.create_index("ix_labevents_subject_itemid_charttime", "labevents", ["subject_id", "itemid", "charttime"])
    op.create_index("ix_labevents_storetime", "labevents", ["storetime"])

    # ------------------------------------------------------------------
    # 6. Pharmacy, Prescriptions & eMAR
    # ------------------------------------------------------------------
    op.create_table(
        "pharmacy",
        sa.Column("pharmacy_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("starttime", sa.DateTime(), nullable=False),
        sa.Column("stoptime", sa.DateTime(), nullable=True),
        sa.Column("medication", sa.Text(), nullable=True),
        sa.Column("proc_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("entertime", sa.DateTime(), nullable=False),
        sa.Column("verifiedtime", sa.DateTime(), nullable=True),
        sa.Column("route", sa.String(length=64), nullable=True),
        sa.Column("frequency", sa.String(length=64), nullable=True),
        sa.Column("disp_sched", sa.String(length=128), nullable=True),
        sa.Column("infusion_type", sa.String(length=64), nullable=True),
        sa.Column("sliding_scale", sa.String(length=32), nullable=True),
        sa.Column("doses_per_24_hrs", sa.Integer(), nullable=True),
        sa.Column("duration", sa.Integer(), nullable=True),
        sa.Column("duration_interval", sa.String(length=64), nullable=True),
        sa.Column("dispensation", sa.String(length=64), nullable=True),
        sa.Column(
            "is_stoptime_before_starttime",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_pharmacy_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_pharmacy_hadm_id_admissions"),
        sa.PrimaryKeyConstraint("pharmacy_id", name="pk_pharmacy"),
    )
    op.create_index("ix_pharmacy_subject_starttime", "pharmacy", ["subject_id", "starttime"])
    op.create_index("ix_pharmacy_hadm_starttime", "pharmacy", ["hadm_id", "starttime"])

    op.create_table(
        "prescriptions",
        sa.Column("prescription_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("pharmacy_id", sa.BigInteger(), nullable=False),
        sa.Column("poe_id", sa.String(length=64), nullable=True),
        sa.Column("starttime", sa.DateTime(), nullable=False),
        sa.Column("stoptime", sa.DateTime(), nullable=True),
        sa.Column("drug_type", sa.String(length=32), nullable=False),
        sa.Column("drug", sa.Text(), nullable=False),
        sa.Column("formulary_drug_cd", sa.String(length=64), nullable=True),
        sa.Column("gsn", sa.Text(), nullable=True),
        sa.Column("ndc", sa.String(length=64), nullable=True),
        sa.Column("prod_strength", sa.Text(), nullable=True),
        sa.Column("dose_val_rx", sa.String(length=128), nullable=True),
        sa.Column("dose_unit_rx", sa.String(length=64), nullable=True),
        sa.Column("form_val_disp", sa.String(length=128), nullable=True),
        sa.Column("form_unit_disp", sa.String(length=64), nullable=True),
        sa.Column("doses_per_24_hrs", sa.Integer(), nullable=True),
        sa.Column("route", sa.String(length=64), nullable=True),
        sa.Column(
            "is_stoptime_before_starttime",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_prescriptions_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_prescriptions_hadm_id_admissions"),
        sa.PrimaryKeyConstraint("prescription_id", name="pk_prescriptions"),
    )
    op.create_index("ix_prescriptions_subject_starttime", "prescriptions", ["subject_id", "starttime"])
    op.create_index("ix_prescriptions_hadm_starttime", "prescriptions", ["hadm_id", "starttime"])
    op.create_index("ix_prescriptions_pharmacy_id", "prescriptions", ["pharmacy_id"])

    op.create_table(
        "emar",
        sa.Column("emar_id", sa.String(length=64), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=True),
        sa.Column("emar_seq", sa.Integer(), nullable=False),
        sa.Column("pharmacy_id", sa.BigInteger(), nullable=True),
        sa.Column("charttime", sa.DateTime(), nullable=False),
        sa.Column("medication", sa.Text(), nullable=True),
        sa.Column("event_txt", sa.String(length=128), nullable=True),
        sa.Column("scheduletime", sa.DateTime(), nullable=True),
        sa.Column("storetime", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_emar_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_emar_hadm_id_admissions"),
        sa.PrimaryKeyConstraint("emar_id", name="pk_emar"),
    )
    op.create_index("ix_emar_subject_charttime", "emar", ["subject_id", "charttime"])
    op.create_index("ix_emar_hadm_charttime", "emar", ["hadm_id", "charttime"])
    op.create_index("ix_emar_storetime", "emar", ["storetime"])

    # ------------------------------------------------------------------
    # 7. Procedures ICD
    # ------------------------------------------------------------------
    op.create_table(
        "procedures_icd",
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("seq_num", sa.Integer(), nullable=False),
        sa.Column("chartdate", sa.Date(), nullable=False),
        sa.Column("icd_code", sa.String(length=32), nullable=False),
        sa.Column("icd_version", sa.SmallInteger(), nullable=False),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_procedures_icd_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_procedures_icd_hadm_id_admissions"),
        sa.ForeignKeyConstraint(
            ["icd_code", "icd_version"],
            ["d_icd_procedures.icd_code", "d_icd_procedures.icd_version"],
            name="fk_procedures_icd_code_version_d_icd_procedures",
        ),
        sa.PrimaryKeyConstraint(
            "subject_id", "hadm_id", "seq_num", "chartdate", "icd_code", "icd_version",
            name="pk_procedures_icd",
        ),
    )
    op.create_index("ix_procedures_icd_subject_hadm", "procedures_icd", ["subject_id", "hadm_id"])
    op.create_index("ix_procedures_icd_code_ver", "procedures_icd", ["icd_code", "icd_version"])

    # ------------------------------------------------------------------
    # 8. ICU Stays & ICU Events
    # ------------------------------------------------------------------
    op.create_table(
        "icustays",
        sa.Column("stay_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("first_careunit", sa.String(length=128), nullable=False),
        sa.Column("last_careunit", sa.String(length=128), nullable=False),
        sa.Column("intime", sa.DateTime(), nullable=False),
        sa.Column("outtime", sa.DateTime(), nullable=False),
        sa.Column("los", sa.Double(), nullable=False),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_icustays_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_icustays_hadm_id_admissions"),
        sa.PrimaryKeyConstraint("stay_id", name="pk_icustays"),
    )
    op.create_index("ix_icustays_subject_intime", "icustays", ["subject_id", "intime"])
    op.create_index("ix_icustays_hadm_id", "icustays", ["hadm_id"])

    op.create_table(
        "icu_chartevents",
        sa.Column("chartevent_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("stay_id", sa.BigInteger(), nullable=False),
        sa.Column("charttime", sa.DateTime(), nullable=False),
        sa.Column("storetime", sa.DateTime(), nullable=True),
        sa.Column("itemid", sa.Integer(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("valuenum", sa.Double(), nullable=True),
        sa.Column("valueuom", sa.String(length=64), nullable=True),
        sa.Column("warning", sa.SmallInteger(), nullable=True),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_icu_chartevents_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_icu_chartevents_hadm_id_admissions"),
        sa.ForeignKeyConstraint(["stay_id"], ["icustays.stay_id"], name="fk_icu_chartevents_stay_id_icustays"),
        sa.ForeignKeyConstraint(["itemid"], ["d_items.itemid"], name="fk_icu_chartevents_itemid_d_items"),
        sa.PrimaryKeyConstraint("chartevent_id", name="pk_icu_chartevents"),
    )
    op.create_index("ix_icu_chartevents_subject_charttime", "icu_chartevents", ["subject_id", "charttime"])
    op.create_index("ix_icu_chartevents_stay_itemid_charttime", "icu_chartevents", ["stay_id", "itemid", "charttime"])
    op.create_index("ix_icu_chartevents_hadm_id", "icu_chartevents", ["hadm_id"])

    op.create_table(
        "icu_inputevents",
        sa.Column("inputevent_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("stay_id", sa.BigInteger(), nullable=False),
        sa.Column("starttime", sa.DateTime(), nullable=False),
        sa.Column("endtime", sa.DateTime(), nullable=False),
        sa.Column("storetime", sa.DateTime(), nullable=False),
        sa.Column("itemid", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Double(), nullable=False),
        sa.Column("amountuom", sa.String(length=64), nullable=False),
        sa.Column("rate", sa.Double(), nullable=True),
        sa.Column("rateuom", sa.String(length=64), nullable=True),
        sa.Column("orderid", sa.BigInteger(), nullable=False),
        sa.Column("linkorderid", sa.BigInteger(), nullable=False),
        sa.Column("ordercategoryname", sa.String(length=128), nullable=False),
        sa.Column("ordercategorydescription", sa.String(length=128), nullable=False),
        sa.Column("patientweight", sa.Double(), nullable=False),
        sa.Column("totalamount", sa.Double(), nullable=True),
        sa.Column("totalamountuom", sa.String(length=64), nullable=True),
        sa.Column("statusdescription", sa.String(length=64), nullable=False),
        sa.Column("originalamount", sa.Double(), nullable=False),
        sa.Column("originalrate", sa.Double(), nullable=False),
        sa.Column(
            "is_endtime_before_starttime",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_icu_inputevents_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_icu_inputevents_hadm_id_admissions"),
        sa.ForeignKeyConstraint(["stay_id"], ["icustays.stay_id"], name="fk_icu_inputevents_stay_id_icustays"),
        sa.ForeignKeyConstraint(["itemid"], ["d_items.itemid"], name="fk_icu_inputevents_itemid_d_items"),
        sa.PrimaryKeyConstraint("inputevent_id", name="pk_icu_inputevents"),
    )
    op.create_index("ix_icu_inputevents_subject_starttime", "icu_inputevents", ["subject_id", "starttime"])
    op.create_index("ix_icu_inputevents_stay_starttime_endtime", "icu_inputevents", ["stay_id", "starttime", "endtime"])
    op.create_index("ix_icu_inputevents_itemid", "icu_inputevents", ["itemid"])

    op.create_table(
        "icu_outputevents",
        sa.Column("outputevent_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("stay_id", sa.BigInteger(), nullable=False),
        sa.Column("charttime", sa.DateTime(), nullable=False),
        sa.Column("storetime", sa.DateTime(), nullable=False),
        sa.Column("itemid", sa.Integer(), nullable=False),
        sa.Column("value", sa.Double(), nullable=False),
        sa.Column("valueuom", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_icu_outputevents_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_icu_outputevents_hadm_id_admissions"),
        sa.ForeignKeyConstraint(["stay_id"], ["icustays.stay_id"], name="fk_icu_outputevents_stay_id_icustays"),
        sa.ForeignKeyConstraint(["itemid"], ["d_items.itemid"], name="fk_icu_outputevents_itemid_d_items"),
        sa.PrimaryKeyConstraint("outputevent_id", name="pk_icu_outputevents"),
    )
    op.create_index("ix_icu_outputevents_subject_charttime", "icu_outputevents", ["subject_id", "charttime"])
    op.create_index("ix_icu_outputevents_stay_itemid_charttime", "icu_outputevents", ["stay_id", "itemid", "charttime"])

    op.create_table(
        "icu_procedureevents",
        sa.Column("procedureevent_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("stay_id", sa.BigInteger(), nullable=False),
        sa.Column("starttime", sa.DateTime(), nullable=False),
        sa.Column("endtime", sa.DateTime(), nullable=False),
        sa.Column("storetime", sa.DateTime(), nullable=False),
        sa.Column("itemid", sa.Integer(), nullable=False),
        sa.Column("value", sa.Double(), nullable=False),
        sa.Column("valueuom", sa.String(length=64), nullable=False),
        sa.Column("location", sa.String(length=128), nullable=True),
        sa.Column("locationcategory", sa.String(length=128), nullable=True),
        sa.Column("orderid", sa.BigInteger(), nullable=False),
        sa.Column("linkorderid", sa.BigInteger(), nullable=False),
        sa.Column("ordercategoryname", sa.String(length=128), nullable=False),
        sa.Column("ordercategorydescription", sa.String(length=128), nullable=False),
        sa.Column("patientweight", sa.Double(), nullable=False),
        sa.Column("statusdescription", sa.String(length=64), nullable=False),
        sa.Column("originalamount", sa.Double(), nullable=False),
        sa.Column("originalrate", sa.Double(), nullable=False),
        sa.Column(
            "is_endtime_before_starttime",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_icu_procedureevents_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_icu_procedureevents_hadm_id_admissions"),
        sa.ForeignKeyConstraint(["stay_id"], ["icustays.stay_id"], name="fk_icu_procedureevents_stay_id_icustays"),
        sa.ForeignKeyConstraint(["itemid"], ["d_items.itemid"], name="fk_icu_procedureevents_itemid_d_items"),
        sa.PrimaryKeyConstraint("procedureevent_id", name="pk_icu_procedureevents"),
    )
    op.create_index("ix_icu_procedureevents_subject_starttime", "icu_procedureevents", ["subject_id", "starttime"])
    op.create_index("ix_icu_procedureevents_stay_starttime_endtime", "icu_procedureevents", ["stay_id", "starttime", "endtime"])
    op.create_index("ix_icu_procedureevents_itemid", "icu_procedureevents", ["itemid"])

    # ------------------------------------------------------------------
    # 9. Transfers, Services, OMR, Microbiology
    # ------------------------------------------------------------------
    op.create_table(
        "transfers",
        sa.Column("transfer_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=True),
        sa.Column("eventtype", sa.String(length=32), nullable=False),
        sa.Column("careunit", sa.String(length=128), nullable=True),
        sa.Column("intime", sa.DateTime(), nullable=False),
        sa.Column("outtime", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_transfers_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_transfers_hadm_id_admissions"),
        sa.PrimaryKeyConstraint("transfer_id", name="pk_transfers"),
    )
    op.create_index("ix_transfers_subject_intime", "transfers", ["subject_id", "intime"])
    op.create_index("ix_transfers_hadm_id", "transfers", ["hadm_id"])

    op.create_table(
        "services",
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=False),
        sa.Column("transfertime", sa.DateTime(), nullable=False),
        sa.Column("prev_service", sa.String(length=32), nullable=True),
        sa.Column("curr_service", sa.String(length=32), nullable=False),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_services_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_services_hadm_id_admissions"),
        sa.PrimaryKeyConstraint("subject_id", "hadm_id", "transfertime", "curr_service", name="pk_services"),
    )
    op.create_index("ix_services_hadm_transfertime", "services", ["hadm_id", "transfertime"])

    op.create_table(
        "omr",
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("chartdate", sa.Date(), nullable=False),
        sa.Column("seq_num", sa.Integer(), nullable=False),
        sa.Column("result_name", sa.String(length=128), nullable=False),
        sa.Column("result_value", sa.String(length=128), nullable=False),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_omr_subject_id_patients"),
        sa.PrimaryKeyConstraint("subject_id", "chartdate", "seq_num", "result_name", name="pk_omr"),
    )
    op.create_index("ix_omr_subject_chartdate", "omr", ["subject_id", "chartdate"])

    op.create_table(
        "microbiologyevents",
        sa.Column("microevent_id", sa.BigInteger(), autoincrement=False, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("hadm_id", sa.BigInteger(), nullable=True),
        sa.Column("micro_specimen_id", sa.BigInteger(), nullable=False),
        sa.Column("chartdate", sa.Date(), nullable=False),
        sa.Column("charttime", sa.DateTime(), nullable=True),
        sa.Column("spec_itemid", sa.Integer(), nullable=False),
        sa.Column("spec_type_desc", sa.String(length=128), nullable=False),
        sa.Column("test_seq", sa.Integer(), nullable=False),
        sa.Column("storedate", sa.Date(), nullable=True),
        sa.Column("storetime", sa.DateTime(), nullable=True),
        sa.Column("test_itemid", sa.Integer(), nullable=False),
        sa.Column("test_name", sa.String(length=128), nullable=False),
        sa.Column("org_itemid", sa.Integer(), nullable=True),
        sa.Column("org_name", sa.String(length=128), nullable=True),
        sa.Column("isolate_num", sa.SmallInteger(), nullable=True),
        sa.Column("ab_itemid", sa.Integer(), nullable=True),
        sa.Column("ab_name", sa.String(length=128), nullable=True),
        sa.Column("dilution_text", sa.String(length=64), nullable=True),
        sa.Column("dilution_comparison", sa.String(length=32), nullable=True),
        sa.Column("dilution_value", sa.Double(), nullable=True),
        sa.Column("interpretation", sa.String(length=32), nullable=True),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_microbiologyevents_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_microbiologyevents_hadm_id_admissions"),
        sa.PrimaryKeyConstraint("microevent_id", name="pk_microbiologyevents"),
    )
    op.create_index("ix_microbiology_subject_chartdate", "microbiologyevents", ["subject_id", "chartdate"])
    op.create_index("ix_microbiology_hadm_id", "microbiologyevents", ["hadm_id"])
    op.create_index("ix_microbiology_storetime", "microbiologyevents", ["storetime"])

    # ------------------------------------------------------------------
    # 10. Future-Ready Vector Storage (pgvector-compatible)
    # ------------------------------------------------------------------
    pgvector_avail = _is_pgvector_available()
    if pgvector_avail:
        op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector;"))

    op.create_table(
        "clinical_embeddings",
        sa.Column("embedding_id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=True),
        sa.Column("hadm_id", sa.BigInteger(), nullable=True),
        sa.Column("stay_id", sa.BigInteger(), nullable=True),
        sa.Column("source_table", sa.String(length=64), nullable=False),
        sa.Column("source_record_id", sa.String(length=128), nullable=False),
        sa.Column("content_reference", sa.String(length=256), nullable=False),
        sa.Column("content_text", sa.Text(), nullable=True),
        sa.Column("embedding_model", sa.String(length=128), nullable=False),
        sa.Column("embedding_dimension", sa.Integer(), nullable=False),
        sa.Column("embedding", postgresql.ARRAY(sa.Double()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.ForeignKeyConstraint(["subject_id"], ["patients.subject_id"], name="fk_clinical_embeddings_subject_id_patients"),
        sa.ForeignKeyConstraint(["hadm_id"], ["admissions.hadm_id"], name="fk_clinical_embeddings_hadm_id_admissions"),
        sa.ForeignKeyConstraint(["stay_id"], ["icustays.stay_id"], name="fk_clinical_embeddings_stay_id_icustays"),
        sa.PrimaryKeyConstraint("embedding_id", name="pk_clinical_embeddings"),
        sa.UniqueConstraint(
            "source_table",
            "source_record_id",
            "embedding_model",
            name="uq_clinical_embeddings_source_model",
        ),
    )
    op.create_index("ix_clinical_embeddings_subject_id", "clinical_embeddings", ["subject_id"])
    op.create_index("ix_clinical_embeddings_hadm_id", "clinical_embeddings", ["hadm_id"])
    op.create_index("ix_clinical_embeddings_source", "clinical_embeddings", ["source_table", "source_record_id"])

    if pgvector_avail:
        op.execute(
            sa.text(
                "ALTER TABLE clinical_embeddings "
                "ALTER COLUMN embedding TYPE vector(384) USING embedding::vector(384);"
            )
        )


def downgrade() -> None:
    op.drop_table("clinical_embeddings")
    op.drop_table("microbiologyevents")
    op.drop_table("omr")
    op.drop_table("services")
    op.drop_table("transfers")
    op.drop_table("icu_procedureevents")
    op.drop_table("icu_outputevents")
    op.drop_table("icu_inputevents")
    op.drop_table("icu_chartevents")
    op.drop_table("icustays")
    op.drop_table("procedures_icd")
    op.drop_table("emar")
    op.drop_table("prescriptions")
    op.drop_table("pharmacy")
    op.drop_table("labevents")
    op.drop_table("drgcodes")
    op.drop_table("diagnoses_icd")
    op.drop_table("d_items")
    op.drop_table("d_labitems")
    op.drop_table("d_icd_procedures")
    op.drop_table("d_icd_diagnoses")
    op.drop_table("admissions")
    op.drop_table("patients")
