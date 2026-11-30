"""Exact full-row and primary-key duplicate detection (aggregate counts only)."""

from __future__ import annotations

from typing import Any

import pandas as pd

from scripts.data_cleaning.schema_spec import TableSpec


def analyze_and_deduplicate(
    df: pd.DataFrame,
    spec: TableSpec,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Detect exact full-row duplicates and primary-key duplicates without logging row data."""
    input_rows = len(df)
    full_dup_mask = df.duplicated(keep="first")
    exact_full_duplicates = int(full_dup_mask.sum())

    if exact_full_duplicates > 0:
        df_deduped = df.loc[~full_dup_mask].copy()
    else:
        df_deduped = df

    pk_cols = list(spec.primary_key)
    pk_duplicate_count: int | None = None
    pk_null_key_rows: int | None = None
    if pk_cols and all(c in df_deduped.columns for c in pk_cols):
        pk_null_key_rows = int(df_deduped[pk_cols].isna().any(axis=1).sum())
        pk_duplicate_count = int(df_deduped.duplicated(subset=pk_cols, keep="first").sum())

    stats = {
        "input_rows": input_rows,
        "exact_full_row_duplicates_found": exact_full_duplicates,
        "exact_full_row_duplicates_removed": exact_full_duplicates,
        "rows_after_deduplication": len(df_deduped),
        "primary_key_columns": pk_cols,
        "primary_key_duplicate_count": pk_duplicate_count,
        "primary_key_null_rows": pk_null_key_rows,
    }
    return df_deduped, stats
