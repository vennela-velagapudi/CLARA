"""Cross-table referential integrity and clinical relationship validation.

Verifies `subject_id`, `hadm_id`, `stay_id`, `itemid`, and ICD dictionary
foreign-key relationships across cleaned tables while explicitly documenting
preserved nullable `hadm_id` records (outpatient, ED, and pre-admission events).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd

from scripts.data_cleaning.loader import resolve_table_path
from scripts.data_cleaning.schema_spec import SELECTED_TABLE_SPECS


def validate_relationships(
    cleaned_tables: dict[str, pd.DataFrame],
    dataset_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate all declarative foreign keys and optional demo_subject_id cohort parity."""
    checks: list[dict[str, Any]] = []
    all_passed = True

    for spec in SELECTED_TABLE_SPECS:
        target_name = spec.target_name
        if not target_name or target_name not in cleaned_tables:
            continue
        child_df = cleaned_tables[target_name]

        for fk in spec.foreign_keys:
            if fk.ref_table not in cleaned_tables:
                all_passed = False
                checks.append(
                    {
                        "child_table": target_name,
                        "child_columns": list(fk.columns),
                        "parent_table": fk.ref_table,
                        "parent_columns": list(fk.ref_columns),
                        "status": "missing_parent_table",
                        "passed": False,
                    }
                )
                continue

            parent_df = cleaned_tables[fk.ref_table]
            total_rows = len(child_df)
            null_mask = child_df[list(fk.columns)].isna().any(axis=1)
            null_rows = int(null_mask.sum())
            non_null_child = child_df.loc[~null_mask, list(fk.columns)]
            evaluated_rows = len(non_null_child)

            if len(fk.columns) == 1:
                child_col = fk.columns[0]
                parent_col = fk.ref_columns[0]
                parent_vals = set(parent_df[parent_col].dropna().tolist())
                matched_mask = non_null_child[child_col].isin(parent_vals)
                orphan_rows = int((~matched_mask).sum())
            else:
                parent_keys = parent_df[list(fk.ref_columns)].dropna().drop_duplicates()
                parent_index = pd.MultiIndex.from_frame(parent_keys)
                child_index = pd.MultiIndex.from_frame(non_null_child)
                orphan_rows = int((~child_index.isin(parent_index)).sum())

            null_violation = (not fk.allow_null) and (null_rows > 0)
            passed = (orphan_rows == 0) and (not null_violation)
            if not passed:
                all_passed = False

            checks.append(
                {
                    "child_table": target_name,
                    "child_columns": list(fk.columns),
                    "parent_table": fk.ref_table,
                    "parent_columns": list(fk.ref_columns),
                    "total_rows": total_rows,
                    "null_fk_rows": null_rows,
                    "null_fk_pct": round((null_rows / total_rows) * 100.0, 2) if total_rows > 0 else 0.0,
                    "allow_null": fk.allow_null,
                    "null_explanation": fk.null_explanation,
                    "evaluated_non_null_rows": evaluated_rows,
                    "orphan_rows": orphan_rows,
                    "passed": passed,
                }
            )

    # Optional read-only parity check against demo_subject_id.csv if present in dataset_dir.
    cohort_check: dict[str, Any] | None = None
    if dataset_dir is not None and "patients" in cleaned_tables:
        try:
            demo_path = resolve_table_path(dataset_dir, "demo_subject_id.csv")
            demo_df = pd.read_csv(demo_path, dtype=str, keep_default_na=False)
            demo_ids = set(pd.to_numeric(demo_df["subject_id"].str.strip(), errors="coerce").dropna().astype("int64"))
            patient_ids = set(cleaned_tables["patients"]["subject_id"].dropna().astype("int64"))
            missing_from_patients = len(demo_ids - patient_ids)
            extra_in_patients = len(patient_ids - demo_ids)
            cohort_passed = (missing_from_patients == 0) and (extra_in_patients == 0)
            if not cohort_passed:
                all_passed = False
            cohort_check = {
                "reference_file": "demo_subject_id.csv",
                "demo_subject_count": len(demo_ids),
                "patients_subject_count": len(patient_ids),
                "missing_from_patients": missing_from_patients,
                "extra_in_patients": extra_in_patients,
                "passed": cohort_passed,
            }
        except FileNotFoundError:
            cohort_check = None

    return {
        "checks": checks,
        "cohort_reference_check": cohort_check,
        "total_checks": len(checks),
        "failed_checks": sum(1 for c in checks if not c["passed"]),
        "all_passed": all_passed,
    }
