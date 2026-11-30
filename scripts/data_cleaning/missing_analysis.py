"""Missing-value analysis and zero-imputation safeguard verification."""

from __future__ import annotations

from typing import Any

import pandas as pd

from scripts.data_cleaning.schema_spec import TableSpec


def compute_raw_missing_stats(df_raw: pd.DataFrame, spec: TableSpec) -> dict[str, dict[str, Any]]:
    """Compute missing counts/percentages for selected raw string columns (empty or whitespace)."""
    total_rows = len(df_raw)
    stats: dict[str, dict[str, Any]] = {}
    for col_spec in spec.selected_columns:
        raw_series = df_raw[col_spec.source_name]
        missing_count = int((raw_series.str.strip() == "").sum())
        missing_pct = round((missing_count / total_rows) * 100.0, 2) if total_rows > 0 else 0.0
        stats[col_spec.resolved_target_name] = {
            "source_column": col_spec.source_name,
            "missing_count": missing_count,
            "missing_pct": missing_pct,
        }
    return stats


def compute_cleaned_missing_stats(df_clean: pd.DataFrame, spec: TableSpec) -> dict[str, dict[str, Any]]:
    """Compute missing counts/percentages after cleaning and check for accidental zero-fill."""
    total_rows = len(df_clean)
    stats: dict[str, dict[str, Any]] = {}
    for col_spec in spec.selected_columns:
        col_name = col_spec.resolved_target_name
        series = df_clean[col_name]
        missing_count = int(series.isna().sum())
        missing_pct = round((missing_count / total_rows) * 100.0, 2) if total_rows > 0 else 0.0
        zero_count: int | None = None
        if col_spec.is_measurement and pd.api.types.is_numeric_dtype(series):
            zero_count = int((series.dropna() == 0).sum())
        stats[col_name] = {
            "missing_count": missing_count,
            "missing_pct": missing_pct,
            "zero_value_count": zero_count,
        }
    return stats


def verify_no_zero_imputation(
    df_raw_retained: pd.DataFrame,
    df_clean: pd.DataFrame,
    spec: TableSpec,
) -> dict[str, Any]:
    """Verify that every raw missing measurement remained NULL (never replaced with 0)."""
    checked_columns: list[str] = []
    violations: list[dict[str, Any]] = []

    for col_spec in spec.selected_columns:
        if not col_spec.is_measurement:
            continue
        target_col = col_spec.resolved_target_name
        checked_columns.append(target_col)
        raw_missing_mask = df_raw_retained[col_spec.source_name].str.strip() == ""
        clean_series = df_clean[target_col]
        # Any row that was missing in raw MUST still be NA in clean!
        improperly_filled = int((raw_missing_mask & clean_series.notna()).sum())
        if improperly_filled > 0:
            violations.append(
                {
                    "column": target_col,
                    "improperly_filled_count": improperly_filled,
                }
            )

    return {
        "checked_measurement_columns": checked_columns,
        "violations": violations,
        "passed": len(violations) == 0,
    }
