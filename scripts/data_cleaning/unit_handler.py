"""Safe clinical unit hygiene without unsafe unit conversion.

Rule (AGENTS.md & Phase 1 specification):
- Do NOT normalize or convert clinical units unless the conversion is clinically
  valid and documented.
- Perform only non-destructive whitespace hygiene (trim leading/trailing spaces,
  collapse internal repeated whitespace, treat empty strings as NULL).
- Report only aggregate counts (present/missing/distinct unit count), never raw
  clinical records.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from scripts.data_cleaning.schema_spec import TableSpec


def handle_units(df: pd.DataFrame, spec: TableSpec) -> dict[str, Any]:
    """Apply safe whitespace hygiene to clinical unit columns and summarize coverage."""
    unit_reports: list[dict[str, Any]] = []

    for col_spec in spec.selected_columns:
        if not col_spec.is_unit_column:
            continue

        col_name = col_spec.resolved_target_name
        series = df[col_name].astype("string")

        # Non-destructive whitespace normalization only (no unit conversion).
        normalized = series.str.replace(r"\s+", " ", regex=True).str.strip()
        normalized = normalized.mask(normalized == "", pd.NA).astype("string")

        whitespace_cleaned = int(
            ((series.notna()) & (normalized.notna()) & (series != normalized)).sum()
        )
        df[col_name] = normalized

        total = len(normalized)
        non_null = int(normalized.notna().sum())
        missing = int(normalized.isna().sum())
        distinct_count = int(normalized.dropna().nunique())

        unit_reports.append(
            {
                "column": col_name,
                "non_null_count": non_null,
                "missing_count": missing,
                "missing_pct": round((missing / total) * 100.0, 2) if total > 0 else 0.0,
                "distinct_unit_count": distinct_count,
                "whitespace_hygiene_edits": whitespace_cleaned,
                "unit_conversion_applied": False,
                "policy": "Preserved original reported clinical units; only whitespace hygiene applied.",
            }
        )

    return {
        "unit_columns": unit_reports,
    }
