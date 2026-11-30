"""Date and timestamp validation and chronological ordering checks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from scripts.data_cleaning.schema_spec import TableSpec


@dataclass
class TimestampValidationResult:
    """Chronological check masks and metadata-only summary."""

    quarantine_mask: pd.Series
    quarantine_reasons: dict[str, int]
    flagged_anomalies: dict[str, int]
    pair_checks: list[dict[str, Any]]
    datetime_column_stats: list[dict[str, Any]]


def validate_timestamps(
    df: pd.DataFrame,
    spec: TableSpec,
) -> TimestampValidationResult:
    """Validate datetime/date columns and paired chronological ordering rules."""
    quarantine_mask = pd.Series(False, index=df.index, dtype=bool)
    quarantine_reasons: dict[str, int] = {}
    flagged_anomalies: dict[str, int] = {}
    pair_checks: list[dict[str, Any]] = []
    dt_stats: list[dict[str, Any]] = []

    for col_spec in spec.selected_columns:
        if col_spec.dtype not in ("datetime", "date"):
            continue
        col_name = col_spec.resolved_target_name
        series = df[col_name]
        dt_stats.append(
            {
                "column": col_name,
                "logical_type": col_spec.dtype,
                "non_null_count": int(series.notna().sum()),
                "null_count": int(series.isna().sum()),
            }
        )

    for rule in spec.timestamp_pairs:
        start_s = df[rule.start_col]
        end_s = df[rule.end_col]
        both_present = start_s.notna() & end_s.notna()
        inverted_mask = both_present & (end_s < start_s)
        inverted_count = int(inverted_mask.sum())
        both_present_count = int(both_present.sum())

        rule_key = f"{rule.end_col}_before_{rule.start_col}"
        if rule.severity == "quarantine":
            if inverted_count > 0:
                quarantine_mask |= inverted_mask
                quarantine_reasons[rule_key] = inverted_count
        else:
            flagged_anomalies[rule_key] = inverted_count

        pair_checks.append(
            {
                "rule": rule_key,
                "start_column": rule.start_col,
                "end_column": rule.end_col,
                "severity": rule.severity,
                "rows_evaluated": both_present_count,
                "inverted_count": inverted_count,
                "description": rule.description,
            }
        )

    return TimestampValidationResult(
        quarantine_mask=quarantine_mask,
        quarantine_reasons=quarantine_reasons,
        flagged_anomalies=flagged_anomalies,
        pair_checks=pair_checks,
        datetime_column_stats=dt_stats,
    )
