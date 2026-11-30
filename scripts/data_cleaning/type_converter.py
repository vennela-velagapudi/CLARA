"""Explicit typed conversion preserving nullable integers, clinical codes, and missingness."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from scripts.data_cleaning.schema_spec import ColumnSpec, TableSpec


@dataclass
class TypeConversionReport:
    """Metadata-only conversion stats per table."""

    conversions: list[dict[str, Any]]
    parse_failure_mask: pd.Series
    parse_failure_counts_by_column: dict[str, int]


def _normalize_raw_string(series: pd.Series) -> pd.Series:
    """Strip surrounding whitespace and convert empty strings to pd.NA (never '0')."""
    stripped = series.str.strip()
    return stripped.mask(stripped == "", pd.NA).astype("string")


def convert_column(
    raw_series: pd.Series,
    col_spec: ColumnSpec,
) -> tuple[pd.Series, int, dict[str, Any]]:
    """Convert one raw string column to its target logical dtype safely.

    Returns:
        converted_series: Typed pandas Series with NULLs preserved.
        parse_failures: Count of rows where raw value was non-empty but failed conversion.
        conversion_meta: Metadata-only summary dictionary.
    """
    cleaned_str = _normalize_raw_string(raw_series)
    non_null_raw_mask = cleaned_str.notna()
    target_dtype = col_spec.dtype or "string"

    if target_dtype in ("string", "code_string"):
        return (
            cleaned_str,
            0,
            {
                "source_column": col_spec.source_name,
                "target_column": col_spec.resolved_target_name,
                "target_logical_dtype": target_dtype,
                "pandas_dtype": str(cleaned_str.dtype),
                "parse_failures": 0,
            },
        )

    if target_dtype in ("int64", "nullable_int64"):
        numeric = pd.to_numeric(cleaned_str, errors="coerce")
        # Reject fractional numbers for integer columns.
        is_non_integer = numeric.notna() & (numeric % 1 != 0)
        numeric = numeric.mask(is_non_integer, pd.NA)
        parse_failures = int((non_null_raw_mask & numeric.isna()).sum())
        converted = numeric.astype("Int64")
        return (
            converted,
            parse_failures,
            {
                "source_column": col_spec.source_name,
                "target_column": col_spec.resolved_target_name,
                "target_logical_dtype": target_dtype,
                "pandas_dtype": str(converted.dtype),
                "parse_failures": parse_failures,
            },
        )

    if target_dtype == "float64":
        numeric = pd.to_numeric(cleaned_str, errors="coerce")
        parse_failures = int((non_null_raw_mask & numeric.isna()).sum())
        converted = numeric.astype("float64")
        return (
            converted,
            parse_failures,
            {
                "source_column": col_spec.source_name,
                "target_column": col_spec.resolved_target_name,
                "target_logical_dtype": target_dtype,
                "pandas_dtype": str(converted.dtype),
                "parse_failures": parse_failures,
            },
        )

    if target_dtype in ("datetime", "date"):
        parsed = pd.to_datetime(cleaned_str, errors="coerce", format="mixed")
        parse_failures = int((non_null_raw_mask & parsed.isna()).sum())
        return (
            parsed,
            parse_failures,
            {
                "source_column": col_spec.source_name,
                "target_column": col_spec.resolved_target_name,
                "target_logical_dtype": target_dtype,
                "pandas_dtype": str(parsed.dtype),
                "parse_failures": parse_failures,
            },
        )

    raise ValueError(f"Unsupported target logical dtype: {target_dtype}")


def convert_table_types(
    df_raw: pd.DataFrame,
    spec: TableSpec,
) -> tuple[pd.DataFrame, TypeConversionReport]:
    """Select required columns, apply column renames, and convert all dtypes safely."""
    out_data: dict[str, pd.Series] = {}
    conversions: list[dict[str, Any]] = []
    parse_failure_counts: dict[str, int] = {}
    combined_failure_mask = pd.Series(False, index=df_raw.index, dtype=bool)

    for col_spec in spec.selected_columns:
        raw_series = df_raw[col_spec.source_name]
        converted, failures, meta = convert_column(raw_series, col_spec)
        target_col = col_spec.resolved_target_name
        out_data[target_col] = converted
        conversions.append(meta)
        parse_failure_counts[target_col] = failures

        if failures > 0:
            non_null_raw = raw_series.str.strip() != ""
            combined_failure_mask |= non_null_raw & converted.isna()

    df_typed = pd.DataFrame(out_data, index=df_raw.index)
    return df_typed, TypeConversionReport(
        conversions=conversions,
        parse_failure_mask=combined_failure_mask,
        parse_failure_counts_by_column=parse_failure_counts,
    )
