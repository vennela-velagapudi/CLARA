"""Invalid-record detection and privacy-preserving quarantine accounting.

Never silently discards invalid records and never prints or stores raw clinical
values in terminal logs or public reports. Quarantined row counts and reason
breakdowns are recorded cleanly as aggregate statistics.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from scripts.data_cleaning.schema_spec import TableSpec
from scripts.data_cleaning.timestamp_validator import TimestampValidationResult
from scripts.data_cleaning.type_converter import TypeConversionReport


@dataclass
class QuarantineResult:
    """Filtered DataFrame and aggregate-only quarantine summary."""

    df_valid: pd.DataFrame
    valid_index: pd.Index
    quarantined_count: int
    reason_counts: dict[str, int]
    soft_anomaly_counts: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "quarantined_row_count": self.quarantined_count,
            "quarantine_reason_counts": self.reason_counts,
            "soft_anomaly_counts_retained": self.soft_anomaly_counts,
        }


def detect_and_quarantine_invalid_records(
    df_typed: pd.DataFrame,
    spec: TableSpec,
    type_report: TypeConversionReport,
    ts_result: TimestampValidationResult,
) -> QuarantineResult:
    """Identify hard invalid records (quarantined) and soft EHR anomalies (retained & flagged)."""
    quarantine_mask = pd.Series(False, index=df_typed.index, dtype=bool)
    reason_counts: dict[str, int] = {}

    # 1. Non-nullable columns containing NULL after conversion.
    for col_spec in spec.selected_columns:
        if col_spec.nullable:
            continue
        col_name = col_spec.resolved_target_name
        null_mask = df_typed[col_name].isna()
        null_count = int(null_mask.sum())
        if null_count > 0:
            quarantine_mask |= null_mask
            reason_counts[f"missing_required_{col_name}"] = null_count

    # 2. Type parsing failures (non-empty raw text failed numeric/date conversion).
    parse_fail_count = int(type_report.parse_failure_mask.sum())
    if parse_fail_count > 0:
        quarantine_mask |= type_report.parse_failure_mask
        reason_counts["type_parse_failure"] = parse_fail_count

    # 3. Non-negative clinical constraint checks (e.g., anchor_age >= 0, los >= 0).
    for col_name in spec.non_negative_columns:
        if col_name not in df_typed.columns:
            continue
        series = df_typed[col_name]
        neg_mask = series.notna() & (series < 0)
        neg_count = int(neg_mask.sum())
        if neg_count > 0:
            quarantine_mask |= neg_mask
            reason_counts[f"negative_{col_name}"] = neg_count

    # 4. Hard chronological timestamp inversions (e.g., dischtime < admittime, outtime < intime).
    ts_quarantine_count = int(ts_result.quarantine_mask.sum())
    if ts_quarantine_count > 0:
        quarantine_mask |= ts_result.quarantine_mask
        for key, count in ts_result.quarantine_reasons.items():
            reason_counts[key] = count

    # 5. Soft timestamp anomalies (e.g., cancelled prescription stoptime < starttime):
    # Retain real EHR records and add an explicit boolean quality flag column if any rule exists.
    df_valid = df_typed.loc[~quarantine_mask].copy()
    soft_anomalies: dict[str, int] = dict(ts_result.flagged_anomalies)

    for rule in spec.timestamp_pairs:
        if rule.severity != "flag":
            continue
        start_s = df_valid[rule.start_col]
        end_s = df_valid[rule.end_col]
        inv_mask = start_s.notna() & end_s.notna() & (end_s < start_s)
        flag_col = f"is_{rule.end_col}_before_{rule.start_col}"
        df_valid[flag_col] = inv_mask.astype(bool)
        soft_anomalies[f"{rule.end_col}_before_{rule.start_col}"] = int(inv_mask.sum())

    return QuarantineResult(
        df_valid=df_valid,
        valid_index=df_valid.index,
        quarantined_count=int(quarantine_mask.sum()),
        reason_counts=reason_counts,
        soft_anomaly_counts=soft_anomalies,
    )
