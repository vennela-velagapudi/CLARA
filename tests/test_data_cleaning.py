"""Automated Pytest suite for CLARA Phase 1 MIMIC-IV Data Cleaning Pipeline.

All unit tests use minimal synthetic structural fixtures inside pytest `tmp_path`
(never real patient records). If local Phase 1 processed outputs exist under
`data/processed/` and `data/audit/cleaning_summary.json`, additional metadata-only
output integrity checks verify the generated Parquet files without printing any
clinical values.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pandas as pd
import pytest

from scripts.data_cleaning.code_preservation import preserve_and_verify_clinical_codes
from scripts.data_cleaning.duplicates import analyze_and_deduplicate
from scripts.data_cleaning.exporter import export_and_verify_parquet
from scripts.data_cleaning.invalid_records import detect_and_quarantine_invalid_records
from scripts.data_cleaning.loader import (
    load_raw_table,
    resolve_table_path,
    snapshot_raw_directory,
    verify_raw_unchanged,
)
from scripts.data_cleaning.missing_analysis import verify_no_zero_imputation
from scripts.data_cleaning.relationship_validator import validate_relationships
from scripts.data_cleaning.schema_spec import (
    EXCLUDED_TABLE_SPECS,
    SELECTED_TABLE_SPECS,
    TABLE_SPEC_BY_TARGET,
    TABLE_SPECS,
)
from scripts.data_cleaning.schema_validator import validate_table_schema
from scripts.data_cleaning.timestamp_validator import validate_timestamps
from scripts.data_cleaning.type_converter import convert_table_types
from scripts.data_cleaning.unit_handler import handle_units

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_schema_spec_covers_all_32_audited_tables() -> None:
    assert len(TABLE_SPECS) == 32
    assert len(SELECTED_TABLE_SPECS) == 22
    assert len(EXCLUDED_TABLE_SPECS) == 10

    target_names = [s.target_name for s in SELECTED_TABLE_SPECS]
    assert len(target_names) == len(set(target_names))

    # Verify all FK parent tables are selected target tables.
    for spec in SELECTED_TABLE_SPECS:
        for fk in spec.foreign_keys:
            assert fk.ref_table in TABLE_SPEC_BY_TARGET


def test_loader_supports_csv_and_csv_gz(tmp_path: Path) -> None:
    hosp = tmp_path / "hosp"
    hosp.mkdir()
    csv_text = "subject_id,gender,anchor_age,anchor_year,anchor_year_group,dod\n1,F,40,2150,2011 - 2013,\n"

    # Uncompressed .csv
    plain_file = hosp / "patients.csv"
    plain_file.write_text(csv_text, encoding="utf-8")
    spec = TABLE_SPEC_BY_TARGET["patients"]
    df_plain, path_plain = load_raw_table(tmp_path, spec)
    assert path_plain == plain_file
    assert len(df_plain) == 1
    assert df_plain.loc[0, "dod"] == ""

    # Compressed .csv.gz
    plain_file.unlink()
    gz_file = hosp / "patients.csv.gz"
    with gzip.open(gz_file, "wt", encoding="utf-8") as fh:
        fh.write(csv_text)
    resolved = resolve_table_path(tmp_path, "hosp/patients.csv")
    assert resolved == gz_file
    df_gz, _ = load_raw_table(tmp_path, spec)
    assert len(df_gz) == 1


def test_clinical_codes_preserve_leading_zeros_and_no_float_artifacts(tmp_path: Path) -> None:
    hosp = tmp_path / "hosp"
    hosp.mkdir()

    # drgcodes with leading-zero drg_code
    (hosp / "drgcodes.csv").write_text(
        "subject_id,hadm_id,drg_type,drg_code,description,drg_severity,drg_mortality\n"
        "10,100,HCFA,004,SAMPLE DRG,,\n"
        "10,100,APR,042,SAMPLE APR,3,2\n",
        encoding="utf-8",
    )
    drg_spec = TABLE_SPEC_BY_TARGET["drgcodes"]
    df_raw, _ = load_raw_table(tmp_path, drg_spec)
    df_typed, _ = convert_table_types(df_raw, drg_spec)
    code_res = preserve_and_verify_clinical_codes(df_raw, df_typed, drg_spec)
    assert code_res["passed"] is True
    assert list(df_typed["drg_code"]) == ["004", "042"]
    assert pd.isna(df_typed.loc[0, "drg_severity"])
    assert df_typed.loc[1, "drg_severity"] == 3

    # prescriptions with leading-zero ndc and gsn
    (hosp / "prescriptions.csv").write_text(
        "subject_id,hadm_id,pharmacy_id,poe_id,poe_seq,order_provider_id,starttime,stoptime,"
        "drug_type,drug,formulary_drug_cd,gsn,ndc,prod_strength,form_rx,dose_val_rx,"
        "dose_unit_rx,form_val_disp,form_unit_disp,doses_per_24_hrs,route\n"
        "10,100,500,10-1,1,P1,2150-01-01 08:00:00,2150-01-02 08:00:00,"
        "MAIN,DrugA,DRUGA,001234,00009001301,5mg,,5,mg,1,TAB,2,PO\n",
        encoding="utf-8",
    )
    rx_spec = TABLE_SPEC_BY_TARGET["prescriptions"]
    rx_raw, _ = load_raw_table(tmp_path, rx_spec)
    rx_typed, _ = convert_table_types(rx_raw, rx_spec)
    rx_code_res = preserve_and_verify_clinical_codes(rx_raw, rx_typed, rx_spec)
    assert rx_code_res["passed"] is True
    assert rx_typed.loc[0, "ndc"] == "00009001301"
    assert rx_typed.loc[0, "gsn"] == "001234"
    assert "form_rx" not in rx_typed.columns


def test_missing_measurements_never_zero_filled_and_nullable_hadm_preserved(tmp_path: Path) -> None:
    hosp = tmp_path / "hosp"
    hosp.mkdir()
    (hosp / "labevents.csv").write_text(
        "labevent_id,subject_id,hadm_id,specimen_id,itemid,order_provider_id,"
        "charttime,storetime,value,valuenum,valueuom,ref_range_lower,ref_range_upper,flag,priority,comments\n"
        "1,10,,900,50800,,2150-01-01 10:00:00,2150-01-01 11:00:00,NEG,,  mg/dL ,,,,ROUTINE,\n"
        "2,10,100,901,50800,,2150-01-02 10:00:00,2150-01-02 11:00:00,0.0,0.0,mg/dL,0.5,1.2,abnormal,STAT,\n",
        encoding="utf-8",
    )
    spec = TABLE_SPEC_BY_TARGET["labevents"]
    df_raw, _ = load_raw_table(tmp_path, spec)
    df_typed, type_rep = convert_table_types(df_raw, spec)
    ts_res = validate_timestamps(df_typed, spec)
    q_res = detect_and_quarantine_invalid_records(df_typed, spec, type_rep, ts_res)
    df_clean = q_res.df_valid

    # Outpatient row with missing hadm_id MUST be preserved as <NA> Int64.
    assert len(df_clean) == 2
    assert str(df_clean["hadm_id"].dtype) == "Int64"
    assert pd.isna(df_clean.loc[0, "hadm_id"])
    assert df_clean.loc[1, "hadm_id"] == 100

    # Missing valuenum MUST remain NaN (not 0.0), while legitimate 0.0 stays 0.0.
    assert pd.isna(df_clean.loc[0, "valuenum"])
    assert df_clean.loc[1, "valuenum"] == 0.0
    zero_chk = verify_no_zero_imputation(df_raw.loc[df_clean.index], df_clean, spec)
    assert zero_chk["passed"] is True

    # Unit hygiene trims whitespace without altering clinical units.
    unit_rep = handle_units(df_clean, spec)
    assert df_clean.loc[0, "valueuom"] == "mg/dL"
    assert unit_rep["unit_columns"][0]["unit_conversion_applied"] is False


def test_uppercase_procedureevents_columns_normalized_and_empty_columns_excluded(tmp_path: Path) -> None:
    icu = tmp_path / "icu"
    icu.mkdir()
    (icu / "procedureevents.csv").write_text(
        "subject_id,hadm_id,stay_id,caregiver_id,starttime,endtime,storetime,itemid,"
        "value,valueuom,location,locationcategory,orderid,linkorderid,ordercategoryname,"
        "ordercategorydescription,patientweight,isopenbag,continueinnextdept,statusdescription,"
        "ORIGINALAMOUNT,ORIGINALRATE\n"
        "10,100,300,,2150-01-01 08:00:00,2150-01-01 09:00:00,2150-01-01 09:05:00,225402,"
        "60,min,,,1,1,Procedures,Task,70.5,0,0,FinishedRunning,1.0,0\n",
        encoding="utf-8",
    )
    spec = TABLE_SPEC_BY_TARGET["icu_procedureevents"]
    df_raw, _ = load_raw_table(tmp_path, spec)
    schema_res = validate_table_schema(df_raw, spec)
    assert schema_res.passed is True
    assert schema_res.renamed_columns == {
        "ORIGINALAMOUNT": "originalamount",
        "ORIGINALRATE": "originalrate",
    }
    df_typed, _ = convert_table_types(df_raw, spec)
    assert "originalamount" in df_typed.columns
    assert "originalrate" in df_typed.columns
    assert "ORIGINALAMOUNT" not in df_typed.columns
    assert str(df_typed["originalrate"].dtype) == "float64"


def test_quarantine_hard_invalids_and_flag_soft_timestamp_anomalies(tmp_path: Path) -> None:
    hosp = tmp_path / "hosp"
    hosp.mkdir()
    # admissions: row 0 valid, row 1 invalid (dischtime < admittime)
    (hosp / "admissions.csv").write_text(
        "subject_id,hadm_id,admittime,dischtime,deathtime,admission_type,admit_provider_id,"
        "admission_location,discharge_location,insurance,language,marital_status,race,"
        "edregtime,edouttime,hospital_expire_flag\n"
        "10,100,2150-01-01 08:00:00,2150-01-05 12:00:00,,EW EMER.,P1,ED,HOME,Medicaid,ENGLISH,SINGLE,WHITE,,,0\n"
        "10,101,2150-02-05 08:00:00,2150-02-01 12:00:00,,EW EMER.,P1,ED,HOME,Medicaid,ENGLISH,SINGLE,WHITE,,,0\n",
        encoding="utf-8",
    )
    adm_spec = TABLE_SPEC_BY_TARGET["admissions"]
    adm_raw, _ = load_raw_table(tmp_path, adm_spec)
    adm_typed, adm_type_rep = convert_table_types(adm_raw, adm_spec)
    adm_ts = validate_timestamps(adm_typed, adm_spec)
    adm_q = detect_and_quarantine_invalid_records(adm_typed, adm_spec, adm_type_rep, adm_ts)
    assert adm_q.quarantined_count == 1
    assert adm_q.reason_counts["dischtime_before_admittime"] == 1
    assert len(adm_q.df_valid) == 1

    # prescriptions: stoptime < starttime should be retained & flagged (not dropped)
    (hosp / "prescriptions.csv").write_text(
        "subject_id,hadm_id,pharmacy_id,poe_id,poe_seq,order_provider_id,starttime,stoptime,"
        "drug_type,drug,formulary_drug_cd,gsn,ndc,prod_strength,form_rx,dose_val_rx,"
        "dose_unit_rx,form_val_disp,form_unit_disp,doses_per_24_hrs,route\n"
        "10,100,500,10-1,1,P1,2150-01-02 08:00:00,2150-01-01 08:00:00,"
        "MAIN,DrugA,DRUGA,001234,00009001301,5mg,,5,mg,1,TAB,2,PO\n",
        encoding="utf-8",
    )
    rx_spec = TABLE_SPEC_BY_TARGET["prescriptions"]
    rx_raw, _ = load_raw_table(tmp_path, rx_spec)
    rx_typed, rx_type_rep = convert_table_types(rx_raw, rx_spec)
    rx_ts = validate_timestamps(rx_typed, rx_spec)
    rx_q = detect_and_quarantine_invalid_records(rx_typed, rx_spec, rx_type_rep, rx_ts)
    assert rx_q.quarantined_count == 0
    assert len(rx_q.df_valid) == 1
    assert bool(rx_q.df_valid.loc[0, "is_stoptime_before_starttime"]) is True


def test_deduplication_referential_integrity_parquet_and_raw_immutability(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    (raw_dir / "hosp").mkdir(parents=True)
    (raw_dir / "hosp" / "patients.csv").write_text(
        "subject_id,gender,anchor_age,anchor_year,anchor_year_group,dod\n"
        "10,F,55,2150,2011 - 2013,\n"
        "10,F,55,2150,2011 - 2013,\n",
        encoding="utf-8",
    )
    before = snapshot_raw_directory(raw_dir)
    spec = TABLE_SPEC_BY_TARGET["patients"]
    df_raw, _ = load_raw_table(raw_dir, spec)
    df_typed, _ = convert_table_types(df_raw, spec)
    df_dedup, dup_stats = analyze_and_deduplicate(df_typed, spec)
    assert dup_stats["exact_full_row_duplicates_removed"] == 1
    assert len(df_dedup) == 1

    # Export and read-back verify Parquet
    out_dir = tmp_path / "processed"
    exp = export_and_verify_parquet(df_dedup.reset_index(drop=True), "patients", out_dir)
    assert exp["readback_verified"] is True

    # Verify raw snapshot unchanged
    after = snapshot_raw_directory(raw_dir)
    unchanged, issues = verify_raw_unchanged(before, after)
    assert unchanged is True
    assert issues == []

    # Referential integrity check catches orphan subject_id
    bad_admissions = pd.DataFrame({"subject_id": pd.array([10, 999], dtype="Int64")})
    rel = validate_relationships({"patients": df_dedup, "admissions": bad_admissions})
    assert rel["all_passed"] is False
    assert rel["failed_checks"] >= 1


def test_local_processed_outputs_if_present() -> None:
    """Validate actual local Phase 1 outputs when generated (metadata-only checks)."""
    summary_path = REPO_ROOT / "data" / "audit" / "cleaning_summary.json"
    processed_dir = REPO_ROOT / "data" / "processed"
    if not summary_path.exists():
        pytest.skip("Local data/audit/cleaning_summary.json not generated yet.")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["validation_summary"]["overall_passed"] is True
    assert summary["raw_data_integrity"]["unchanged"] is True
    assert summary["referential_integrity"]["all_passed"] is True

    for tbl in summary["tables"]:
        parquet_path = processed_dir / f"{tbl['target_name']}.parquet"
        assert parquet_path.exists(), f"Missing Parquet output: {parquet_path}"
        df = pd.read_parquet(parquet_path, engine="pyarrow")
        assert len(df) == tbl["cleaned_row_count"]
        assert list(df.columns) == tbl["export"]["columns"]
