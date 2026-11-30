"""End-to-end reproducible MIMIC-IV Demo 2.2 Phase 1 cleaning pipeline."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from scripts.data_cleaning import __version__
from scripts.data_cleaning.code_preservation import preserve_and_verify_clinical_codes
from scripts.data_cleaning.duplicates import analyze_and_deduplicate
from scripts.data_cleaning.exporter import export_and_verify_parquet, format_size
from scripts.data_cleaning.invalid_records import detect_and_quarantine_invalid_records
from scripts.data_cleaning.loader import (
    load_csv_headers_and_count,
    load_raw_table,
    snapshot_raw_directory,
    verify_raw_unchanged,
)
from scripts.data_cleaning.missing_analysis import (
    compute_cleaned_missing_stats,
    compute_raw_missing_stats,
    verify_no_zero_imputation,
)
from scripts.data_cleaning.relationship_validator import validate_relationships
from scripts.data_cleaning.report_generator import (
    render_cleaning_report_markdown,
    write_cleaning_summary_json,
)
from scripts.data_cleaning.schema_spec import EXCLUDED_TABLE_SPECS, SELECTED_TABLE_SPECS
from scripts.data_cleaning.schema_validator import validate_table_schema
from scripts.data_cleaning.timestamp_validator import validate_timestamps
from scripts.data_cleaning.type_converter import convert_table_types
from scripts.data_cleaning.unit_handler import handle_units


def run_cleaning_pipeline(
    dataset_dir: Path,
    processed_dir: Path,
    audit_dir: Path,
    report_md_path: Path | None = None,
    verify_raw_hashes: bool = True,
) -> dict[str, Any]:
    """Execute the full Phase 1 cleaning, validation, export, and reporting workflow."""
    dataset_dir = dataset_dir.expanduser().resolve()
    processed_dir = processed_dir.expanduser().resolve()
    audit_dir = audit_dir.expanduser().resolve()

    if not dataset_dir.exists() or not dataset_dir.is_dir():
        raise FileNotFoundError(f"External dataset directory does not exist: {dataset_dir}")

    raw_before = snapshot_raw_directory(dataset_dir) if verify_raw_hashes else {}

    cleaned_tables: dict[str, pd.DataFrame] = {}
    table_reports: list[dict[str, Any]] = []

    total_selected_raw_rows = 0
    total_selected_cleaned_rows = 0
    total_duplicates_removed = 0
    total_quarantined_rows = 0
    total_processed_bytes = 0

    for spec in SELECTED_TABLE_SPECS:
        target_name = spec.target_name
        assert target_name is not None

        df_raw, resolved_path = load_raw_table(dataset_dir, spec)
        raw_row_count = len(df_raw)
        total_selected_raw_rows += raw_row_count

        schema_res = validate_table_schema(df_raw, spec)
        if not schema_res.passed:
            raise ValueError(
                f"Schema validation failed for {spec.source_rel_path}: "
                f"missing={schema_res.missing_expected_columns}"
            )

        raw_missing = compute_raw_missing_stats(df_raw, spec)
        df_typed, type_report = convert_table_types(df_raw, spec)
        ts_result = validate_timestamps(df_typed, spec)
        quarantine_res = detect_and_quarantine_invalid_records(
            df_typed=df_typed,
            spec=spec,
            type_report=type_report,
            ts_result=ts_result,
        )

        df_deduped, dup_stats = analyze_and_deduplicate(quarantine_res.df_valid, spec)

        # Align retained raw rows with the final cleaned index for exact verification.
        df_raw_retained = df_raw.loc[df_deduped.index]

        unit_report = handle_units(df_deduped, spec)
        code_report = preserve_and_verify_clinical_codes(df_raw_retained, df_deduped, spec)
        zero_imp_check = verify_no_zero_imputation(df_raw_retained, df_deduped, spec)
        cleaned_missing = compute_cleaned_missing_stats(df_deduped, spec)

        # Reset index cleanly before Parquet export.
        df_final = df_deduped.reset_index(drop=True)
        export_report = export_and_verify_parquet(df_final, target_name, processed_dir)

        cleaned_tables[target_name] = df_final
        total_selected_cleaned_rows += len(df_final)
        total_duplicates_removed += dup_stats["exact_full_row_duplicates_removed"]
        total_quarantined_rows += quarantine_res.quarantined_count
        total_processed_bytes += export_report["size_bytes"]

        table_reports.append(
            {
                "target_name": target_name,
                "source_rel_path": spec.source_rel_path,
                "resolved_filename": resolved_path.name,
                "module": spec.module,
                "clinical_domain": spec.clinical_domain,
                "raw_row_count": raw_row_count,
                "cleaned_row_count": len(df_final),
                "schema": schema_res.to_dict(),
                "raw_missing": raw_missing,
                "cleaned_missing": cleaned_missing,
                "zero_imputation_check": zero_imp_check,
                "duplicates": dup_stats,
                "type_conversions": type_report.conversions,
                "parse_failure_counts_by_column": type_report.parse_failure_counts_by_column,
                "timestamp_validation": {
                    "pair_checks": ts_result.pair_checks,
                    "datetime_column_stats": ts_result.datetime_column_stats,
                },
                "quarantine": quarantine_res.to_dict(),
                "code_preservation": code_report,
                "unit_handling": unit_report,
                "export": export_report,
            }
        )

    # Collect metadata-only stats for excluded tables.
    excluded_reports: list[dict[str, Any]] = []
    total_excluded_rows = 0
    for spec in EXCLUDED_TABLE_SPECS:
        try:
            headers, row_count, _ = load_csv_headers_and_count(dataset_dir, spec.source_rel_path)
            total_excluded_rows += row_count
            excluded_reports.append(
                {
                    "source_rel_path": spec.source_rel_path,
                    "module": spec.module,
                    "present_in_dataset": True,
                    "row_count": row_count,
                    "column_count": len(headers),
                    "reason": spec.reason,
                }
            )
        except FileNotFoundError:
            excluded_reports.append(
                {
                    "source_rel_path": spec.source_rel_path,
                    "module": spec.module,
                    "present_in_dataset": False,
                    "row_count": 0,
                    "column_count": 0,
                    "reason": spec.reason,
                }
            )

    rel_report = validate_relationships(cleaned_tables, dataset_dir=dataset_dir)

    if verify_raw_hashes:
        raw_after = snapshot_raw_directory(dataset_dir)
        unchanged, raw_issues = verify_raw_unchanged(raw_before, raw_after)
        raw_integrity = {
            "verified": True,
            "unchanged": unchanged,
            "files_checked": len(raw_before),
            "issues": raw_issues,
        }
    else:
        raw_integrity = {
            "verified": False,
            "unchanged": True,
            "files_checked": 0,
            "issues": [],
        }

    validation_summary = {
        "all_schemas_passed": all(t["schema"]["passed"] for t in table_reports),
        "all_zero_imputation_checks_passed": all(
            t["zero_imputation_check"]["passed"] for t in table_reports
        ),
        "all_code_preservation_passed": all(
            t["code_preservation"]["passed"] for t in table_reports
        ),
        "all_referential_integrity_passed": rel_report["all_passed"],
        "all_exports_verified": all(t["export"]["readback_verified"] for t in table_reports),
        "raw_files_unchanged": raw_integrity["unchanged"],
    }
    validation_summary["overall_passed"] = all(validation_summary.values())

    summary: dict[str, Any] = {
        "schema_version": "1.0",
        "privacy_notice": (
            "Aggregate cleaning summary only. Zero patient records, clinical values, "
            "or free-text notes are contained in this file."
        ),
        "metadata": {
            "dataset_name": dataset_dir.name,
            "pipeline_version": __version__,
            "executed_at_utc": datetime.now(timezone.utc).isoformat(),
        },
        "totals": {
            "total_source_csv_tables": len(SELECTED_TABLE_SPECS) + len(EXCLUDED_TABLE_SPECS),
            "selected_table_count": len(SELECTED_TABLE_SPECS),
            "excluded_table_count": len(EXCLUDED_TABLE_SPECS),
            "total_source_rows_all_tables": total_selected_raw_rows + total_excluded_rows,
            "selected_raw_rows": total_selected_raw_rows,
            "excluded_source_rows": total_excluded_rows,
            "selected_cleaned_rows": total_selected_cleaned_rows,
            "total_duplicates_removed": total_duplicates_removed,
            "total_quarantined_rows": total_quarantined_rows,
            "total_processed_size_bytes": total_processed_bytes,
            "total_processed_size_human": format_size(total_processed_bytes),
        },
        "validation_summary": validation_summary,
        "raw_data_integrity": raw_integrity,
        "referential_integrity": rel_report,
        "tables": table_reports,
        "excluded_tables": excluded_reports,
    }

    summary_json_path = audit_dir / "cleaning_summary.json"
    write_cleaning_summary_json(summary, summary_json_path)

    if report_md_path is not None:
        report_md_path.parent.mkdir(parents=True, exist_ok=True)
        report_md_path.write_text(render_cleaning_report_markdown(summary), encoding="utf-8")

    return summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parent.parent.parent
    parser = argparse.ArgumentParser(
        description=(
            "CLARA Phase 1 reproducible MIMIC-IV Demo 2.2 data cleaning pipeline. "
            "Outputs cleaned Parquet tables to data/processed/, machine-readable "
            "summary to data/audit/cleaning_summary.json, and Markdown report to "
            "docs/data-cleaning-report.md. Prints aggregate statistics only."
        )
    )
    parser.add_argument(
        "dataset_dir",
        type=Path,
        help="Path to the external local MIMIC-IV dataset directory.",
    )
    parser.add_argument(
        "--processed-dir",
        type=Path,
        default=repo_root / "data" / "processed",
        help="Output directory for cleaned Parquet files (default: data/processed).",
    )
    parser.add_argument(
        "--audit-dir",
        type=Path,
        default=repo_root / "data" / "audit",
        help="Output directory for cleaning_summary.json (default: data/audit).",
    )
    parser.add_argument(
        "--report-path",
        type=Path,
        default=repo_root / "docs" / "data-cleaning-report.md",
        help="Path to write Markdown cleaning report (default: docs/data-cleaning-report.md).",
    )
    parser.add_argument(
        "--skip-report-md",
        action="store_true",
        help="Skip writing the Markdown report (still writes Parquet and JSON summary).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report_path = None if args.skip_report_md else args.report_path
    summary = run_cleaning_pipeline(
        dataset_dir=args.dataset_dir,
        processed_dir=args.processed_dir,
        audit_dir=args.audit_dir,
        report_md_path=report_path,
        verify_raw_hashes=True,
    )

    totals = summary["totals"]
    val = summary["validation_summary"]
    rel = summary["referential_integrity"]

    print("CLARA Phase 1 — MIMIC-IV Data Cleaning Complete")
    print(f"Dataset              : {summary['metadata']['dataset_name']}")
    print(f"Selected tables      : {totals['selected_table_count']} (excluded: {totals['excluded_table_count']})")
    print(f"Selected raw rows    : {totals['selected_raw_rows']:,}")
    print(f"Cleaned rows         : {totals['selected_cleaned_rows']:,}")
    print(f"Duplicates removed   : {totals['total_duplicates_removed']:,}")
    print(f"Quarantined rows     : {totals['total_quarantined_rows']:,}")
    print(f"Processed Parquet    : {totals['total_processed_size_human']} ({args.processed_dir})")
    print(f"Referential checks   : {rel['total_checks'] - rel['failed_checks']}/{rel['total_checks']} passed")
    print(f"Overall validation   : {'PASSED' if val['overall_passed'] else 'FAILED'}")

    return 0 if val["overall_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
