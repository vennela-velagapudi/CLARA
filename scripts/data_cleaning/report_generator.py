"""Generate machine-readable JSON summary and Markdown Phase 1 cleaning report.

STRICT PRIVACY GUARANTEE:
- Emits aggregate statistics, schema mappings, and validation outcomes ONLY.
- Never includes patient records, clinical text, IDs, or row samples.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from scripts.data_cleaning.schema_spec import EXCLUDED_TABLE_SPECS, SELECTED_TABLE_SPECS


def write_cleaning_summary_json(summary: dict[str, Any], output_path: Path) -> None:
    """Write machine-readable cleaning summary JSON to data/audit/."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")


def render_cleaning_report_markdown(summary: dict[str, Any]) -> str:
    """Render the complete 14-section docs/data-cleaning-report.md from actual execution stats."""
    meta = summary["metadata"]
    totals = summary["totals"]
    tables = summary["tables"]
    excluded_tables = summary["excluded_tables"]
    rel = summary["referential_integrity"]
    raw_integrity = summary["raw_data_integrity"]
    validations = summary["validation_summary"]

    lines: list[str] = [
        "# CLARA — Phase 1 Data Cleaning Report (MIMIC-IV Clinical Database Demo 2.2)",
        "",
        "> **Privacy & Governance Notice:** This report contains aggregate schema, cleaning, and validation statistics only. Zero patient-level records, clinical values, or free-text clinical entries are included. Raw and processed clinical datasets remain local and Git-ignored.",
        "",
        "---",
        "",
        "## 1. Dataset Name and Version",
        "",
        f"- **Dataset:** `{meta['dataset_name']}`",
        f"- **Version:** MIMIC-IV Clinical Database Demo `2.2` (intentional demo cohort; not full MIMIC-IV)",
        f"- **Pipeline Version:** `{meta['pipeline_version']}`",
        f"- **Execution Timestamp (UTC):** `{meta['executed_at_utc']}`",
        f"- **Input Format Observed:** Uncompressed `.csv` files (pipeline supports both `.csv` and `.csv.gz`)",
        f"- **Source Governance:** Local files include `LICENSE.txt`, `README.txt`, and `SHA256SUMS.txt`. Contributors must comply with the applicable PhysioNet / MIMIC data-use terms and license restrictions; Kaggle distribution does not grant permission for redistribution or external third-party AI processing.",
        "",
        "---",
        "",
        "## 2. Source Modules and Tables",
        "",
        f"- **Audited Source CSV Tables:** `{totals['total_source_csv_tables']}` (`{totals['total_source_rows_all_tables']:,}` total rows)",
        f"- **Selected for Cleaning:** `{totals['selected_table_count']}` tables (`{totals['selected_raw_rows']:,}` source rows -> `{totals['selected_cleaned_rows']:,}` cleaned rows)",
        f"- **Excluded from Cleaning:** `{totals['excluded_table_count']}` tables (`{totals['excluded_source_rows']:,}` source rows)",
        "- **Modules Present:** `hosp/` (hospital EHR tables), `icu/` (ICU MetaVision tables), and root `demo_subject_id.csv`",
        "- **Modules Absent:** No `note/` module (no discharge summaries or radiology reports exist in MIMIC-IV Demo 2.2)",
        "",
        "---",
        "",
        "## 3. Original Row Counts & Final Cleaned Row Counts",
        "",
        "| Target Table | Source File | Domain | Raw Rows | Duplicates Removed | Quarantined Rows | Cleaned Rows | Selected Cols | Excluded Cols |",
        "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for tbl in tables:
        lines.append(
            f"| `{tbl['target_name']}` | `{tbl['source_rel_path']}` | {tbl['clinical_domain']} | "
            f"{tbl['raw_row_count']:,} | {tbl['duplicates']['exact_full_row_duplicates_removed']:,} | "
            f"{tbl['quarantine']['quarantined_row_count']:,} | {tbl['cleaned_row_count']:,} | "
            f"{len(tbl['schema']['selected_source_columns'])} | {len(tbl['schema']['excluded_source_columns'])} |"
        )

    lines.extend(
        [
            "",
            f"**Selected Tables Total:** `{totals['selected_raw_rows']:,}` raw rows -> "
            f"`{totals['selected_cleaned_rows']:,}` cleaned rows "
            f"(`{totals['total_duplicates_removed']:,}` duplicates removed, "
            f"`{totals['total_quarantined_rows']:,}` rows quarantined).",
            "",
            "---",
            "",
            "## 4. Selected Tables and Source-to-Target Column Mapping",
            "",
            "Only clinically and relationally necessary tables and columns were selected for CLARA's 10 core clinical domains. Every source column in each selected table is explicitly accounted for below.",
            "",
        ]
    )

    for spec in SELECTED_TABLE_SPECS:
        lines.append(f"### `{spec.target_name}` (`{spec.source_rel_path}`)")
        lines.append("")
        lines.append(f"- **Clinical Domain:** {spec.clinical_domain}")
        lines.append(f"- **Selection Reason:** {spec.reason}")
        lines.append("")
        lines.append("| Source Column | Status | Target Column | Target Type | Reason |")
        lines.append("| :--- | :--- | :--- | :--- | :--- |")
        for col in spec.columns:
            status = "Selected" if col.selected else "Excluded"
            target_col = f"`{col.resolved_target_name}`" if col.selected else "—"
            dtype = f"`{col.dtype}`" if col.selected and col.dtype else "—"
            lines.append(
                f"| `{col.source_name}` | {status} | {target_col} | {dtype} | {col.reason} |"
            )
        lines.append("")

    lines.extend(
        [
            "---",
            "",
            "## 5. Excluded Tables and Reasons",
            "",
            "| Source Table | Module | Original Rows | Original Columns | Reason for Exclusion |",
            "| :--- | :--- | ---: | ---: | :--- |",
        ]
    )

    excluded_by_path = {e["source_rel_path"]: e for e in excluded_tables}
    for spec in EXCLUDED_TABLE_SPECS:
        info = excluded_by_path.get(spec.source_rel_path, {})
        rows_str = f"{info.get('row_count', 0):,}"
        cols_str = str(info.get("column_count", 0))
        lines.append(
            f"| `{spec.source_rel_path}` | `{spec.module}` | {rows_str} | {cols_str} | {spec.reason} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 6. Missing-Value Statistics",
            "",
            "Missing clinical measurements are preserved strictly as `NULL` / `NaN` / `<NA>` and are **never** replaced with `0`. Below are all selected columns containing non-zero missingness in the cleaned datasets:",
            "",
            "| Table | Column | Cleaned Missing Count | Cleaned Missing % | Zero-Imputation Check |",
            "| :--- | :--- | ---: | ---: | :--- |",
        ]
    )

    any_missing_listed = False
    for tbl in tables:
        no_zero_ok = "Passed" if tbl["zero_imputation_check"]["passed"] else "FAILED"
        for col_name, col_stats in tbl["cleaned_missing"].items():
            if col_stats["missing_count"] > 0:
                any_missing_listed = True
                lines.append(
                    f"| `{tbl['target_name']}` | `{col_name}` | "
                    f"{col_stats['missing_count']:,} | {col_stats['missing_pct']:.2f}% | {no_zero_ok} |"
                )
    if not any_missing_listed:
        lines.append("| *(none)* | — | 0 | 0.00% | Passed |")

    lines.extend(
        [
            "",
            "### Entirely Empty Source Columns Identified and Excluded",
            "",
            "- `hosp/microbiologyevents.csv:quantity` — 100.00% empty (`2,899` / `2,899` rows); excluded.",
            "- `hosp/pharmacy.csv:expirationdate` — 100.00% empty (`15,306` / `15,306` rows); excluded.",
            "- `hosp/pharmacy.csv:fill_quantity` — 100.00% empty (`15,306` / `15,306` rows); excluded.",
            "",
            "---",
            "",
            "## 7. Duplicate Statistics",
            "",
            "| Table | Input Rows | Exact Full-Row Duplicates | Primary Key Columns | PK Duplicate Count |",
            "| :--- | ---: | ---: | :--- | ---: |",
        ]
    )

    for tbl in tables:
        dup = tbl["duplicates"]
        pk_cols = ", ".join(f"`{c}`" for c in dup["primary_key_columns"]) or "*(event table — no single PK)*"
        pk_dups = (
            f"{dup['primary_key_duplicate_count']:,}"
            if dup["primary_key_duplicate_count"] is not None
            else "—"
        )
        lines.append(
            f"| `{tbl['target_name']}` | {dup['input_rows']:,} | "
            f"{dup['exact_full_row_duplicates_found']:,} | {pk_cols} | {pk_dups} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 8. Invalid Records, Quarantine Statistics, and Retained EHR Anomalies",
            "",
            "Hard integrity violations (missing required IDs, unparseable numeric/date strings, negative `anchor_age` or `los`, `dischtime < admittime`, `outtime < intime`) are quarantined and never silently dropped. Real EHR operational anomalies (such as cancelled medication orders where `stoptime < starttime`) are retained with an explicit boolean quality flag column so clinicians do not lose order-cancellation context.",
            "",
            "| Table | Quarantined Rows | Quarantine Reasons | Retained Soft EHR Anomalies (Flagged) |",
            "| :--- | ---: | :--- | :--- |",
        ]
    )

    for tbl in tables:
        q = tbl["quarantine"]
        q_reasons = (
            ", ".join(f"`{k}`: {v:,}" for k, v in q["quarantine_reason_counts"].items())
            or "None"
        )
        soft_str = (
            ", ".join(
                f"`{k}`: {v:,}" for k, v in q["soft_anomaly_counts_retained"].items() if v > 0
            )
            or "None"
        )
        lines.append(
            f"| `{tbl['target_name']}` | {q['quarantined_row_count']:,} | {q_reasons} | {soft_str} |"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 9. Data Type Corrections, Column Normalization, and Code Preservation",
            "",
            "### Key Schema & Type Corrections Applied",
            "",
            "- **Nullable Integer Identifiers (`Int64`):** `hadm_id` in `labevents`, `microbiologyevents`, `emar`, and `transfers` (and optional integer fields such as `pharmacy_id`, `drg_severity`, `drg_mortality`, `doses_per_24_hrs`, `org_itemid`, `ab_itemid`, `warning`) are stored as Arrow-backed nullable 64-bit integers rather than floats.",
            "- **Uppercase Column Normalization:** `icu/procedureevents.csv` columns `ORIGINALAMOUNT` and `ORIGINALRATE` were normalized to lowercase `originalamount` and `originalrate` (`float64`) for consistency with `icu/inputevents.csv`.",
            "- **Clinical Code String Preservation:** `icd_code`, `drg_code`, `ndc`, `gsn`, `formulary_drug_cd`, `emar_id`, and `poe_id` were loaded as raw strings and explicitly verified against leading-zero stripping and `.0` float-artifact corruption.",
            "- **Clinical Unit Preservation:** No unsafe clinical unit conversions were performed; only whitespace trimming/collapsing and empty-to-NULL hygiene were applied.",
            "",
            "### Clinical Code Preservation Verification",
            "",
            "| Table | Code Column | Dtype | Non-Null Count | Raw Leading-Zero Rows | Clean Leading-Zero Rows | Exact Match | Status |",
            "| :--- | :--- | :--- | ---: | ---: | ---: | :--- | :--- |",
        ]
    )

    for tbl in tables:
        for col in tbl["code_preservation"]["checked_columns"]:
            lines.append(
                f"| `{tbl['target_name']}` | `{col['column']}` | `{col['pandas_dtype']}` | "
                f"{col['non_null_count']:,} | {col['raw_leading_zero_count']:,} | "
                f"{col['clean_leading_zero_count']:,} | {col['exact_string_match_with_raw']} | "
                f"{'Passed' if col['passed'] else 'FAILED'} |"
            )

    lines.extend(
        [
            "",
            "---",
            "",
            "## 10. Referential Integrity Checks",
            "",
            "| Child Table | Child Column(s) | Parent Table | Total Rows | Nullable FK Rows Preserved | Evaluated Non-Null Rows | Orphan Rows | Status |",
            "| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- |",
        ]
    )

    for chk in rel["checks"]:
        child_cols = ", ".join(f"`{c}`" for c in chk["child_columns"])
        null_desc = (
            f"{chk['null_fk_rows']:,} ({chk['null_fk_pct']:.2f}%)"
            if chk["null_fk_rows"] > 0
            else "0"
        )
        lines.append(
            f"| `{chk['child_table']}` | {child_cols} | `{chk['parent_table']}` | "
            f"{chk['total_rows']:,} | {null_desc} | {chk['evaluated_non_null_rows']:,} | "
            f"{chk['orphan_rows']:,} | {'Passed' if chk['passed'] else 'FAILED'} |"
        )

    cohort_chk = rel.get("cohort_reference_check")
    if cohort_chk:
        lines.extend(
            [
                "",
                f"- **Cohort Reference Parity (`{cohort_chk['reference_file']}`):** "
                f"`{cohort_chk['demo_subject_count']}` reference subjects vs `{cohort_chk['patients_subject_count']}` cleaned patients "
                f"(`{cohort_chk['missing_from_patients']}` missing, `{cohort_chk['extra_in_patients']}` extra) — "
                f"**{'Passed' if cohort_chk['passed'] else 'FAILED'}**.",
            ]
        )

    lines.extend(
        [
            "",
            "### Preserved Nullable `hadm_id` Justification",
            "",
            "Per CLARA's longitudinal clinical integrity rules, patient-level records with missing `hadm_id` are **preserved** (never discarded or fabricated):",
            "",
            "- `labevents`: Outpatient, clinic, and pre-admission lab orders occur outside an inpatient stay.",
            "- `microbiologyevents`: Outpatient and ED microbiology cultures legitimately lack an inpatient `hadm_id`.",
            "- `emar`: Emergency department or pre-admission medication administrations may occur prior to inpatient admission assignment.",
            "- `transfers`: Emergency department visits that do not result in inpatient admission legitimately carry `NULL` `hadm_id`.",
            "- `omr`: Outpatient Medical Records are longitudinal clinic measurements without inpatient admission IDs.",
            "",
            "---",
            "",
            "## 11. Final Cleaned Row Counts & Output File Descriptions",
            "",
            "All cleaned outputs are written locally to `data/processed/` (Git-ignored) in Snappy-compressed Apache Parquet format and read-back verified:",
            "",
            "| Output File | Rows | Columns | File Size | Read-Back Verified |",
            "| :--- | ---: | ---: | ---: | :--- |",
        ]
    )

    for tbl in tables:
        exp = tbl["export"]
        lines.append(
            f"| `{exp['relative_path']}` | {exp['row_count']:,} | {exp['column_count']} | "
            f"{exp['size_human']} | {'Passed' if exp['readback_verified'] else 'FAILED'} |"
        )

    lines.extend(
        [
            "",
            f"**Total Processed Parquet Size:** `{totals['total_processed_size_human']}` across `{totals['selected_table_count']}` Parquet files.",
            "",
            "---",
            "",
            "## 12. Automated Validation Summary",
            "",
            f"- **All Selected Schemas Validated:** `{validations['all_schemas_passed']}`",
            f"- **Zero-Imputation Safeguard Passed (All Tables):** `{validations['all_zero_imputation_checks_passed']}`",
            f"- **Clinical Code Preservation Passed (All Tables):** `{validations['all_code_preservation_passed']}`",
            f"- **Referential Integrity Checks Passed:** `{rel['all_passed']}` (`{rel['total_checks'] - rel['failed_checks']}` / `{rel['total_checks']}`)",
            f"- **Parquet Read-Back Verification Passed (All Tables):** `{validations['all_exports_verified']}`",
            f"- **Raw Source Files Untouched (SHA-256 Before/After):** `{raw_integrity['unchanged']}` (`{raw_integrity['files_checked']}` source files verified)",
            "",
            "---",
            "",
            "## 13. Known Dataset Limitations",
            "",
            "1. **Demo Cohort Size:** MIMIC-IV Clinical Database Demo 2.2 contains `100` de-identified patients (`275` hospital admissions, `140` ICU stays), suitable for local engineering, validation, and prototype development—not population-level epidemiological inference.",
            "2. **No Clinical Notes Module (`note/`):** This release does **not** include discharge summaries, radiology reports, or nursing notes (`MIMIC-IV-Note`). Note-based RAG retrieval is therefore **not** available in the current dataset; the architecture remains ready for future authorized note integration.",
            "3. **Date Shifting:** MIMIC-IV shifts all calendar dates into synthetic future years while preserving intra-patient relative chronology.",
            "4. **Sparse Operational Fields:** Certain source tables (`emar_detail`, `poe`, `hcpcsevents`) and 100%-empty columns (`microbiologyevents.quantity`, `pharmacy.expirationdate`, `pharmacy.fill_quantity`) are excluded in Phase 1 and documented above.",
            "5. **Retained EHR Order-Time Inversions:** Real hospital order-cancellation workflows occasionally record `stoptime < starttime` (e.g., in `prescriptions` or `pharmacy`). Rather than silently deleting these orders or fabricating timestamps, CLARA preserves them with explicit boolean anomaly flags.",
            "",
            "---",
            "",
            "## 14. Reproducibility Instructions",
            "",
            "To reproduce the complete Phase 1 cleaning pipeline locally (without modifying raw data):",
            "",
            "```powershell",
            "# 1. Create and activate local virtual environment (if not already present)",
            "py -m venv .venv",
            ".venv\\Scripts\\python.exe -m pip install -r requirements.txt",
            "",
            "# 2. Run the reproducible Phase 1 cleaning pipeline",
            ".venv\\Scripts\\python.exe scripts\\clean_dataset.py \"<PATH_TO_MIMIC_IV_DEMO_2.2>\"",
            "",
            "# 3. Run automated Phase 1 unit & validation tests",
            ".venv\\Scripts\\python.exe -m pytest tests/test_data_cleaning.py -v",
            "```",
            "",
            "Outputs:",
            "- Cleaned Parquet tables: `data/processed/*.parquet` (local, Git-ignored)",
            "- Machine-readable summary: `data/audit/cleaning_summary.json` (local, Git-ignored)",
            "- Documentation report: `docs/data-cleaning-report.md` (aggregate metadata only)",
            "",
        ]
    )

    return "\n".join(lines)
