"""Clinical code preservation checks (aggregate metadata only).

Ensures medical and drug identifiers (such as icd_code, drg_code, ndc, gsn,
formulary_drug_cd, emar_id, poe_id) remain strings with leading zeros intact
and zero floating-point '.0' formatting corruption.
"""

from __future__ import annotations

import re
from typing import Any

import pandas as pd

from scripts.data_cleaning.schema_spec import TableSpec

_LEADING_ZERO_RE = re.compile(r"^0[0-9A-Za-z]+$")
_FLOAT_ARTIFACT_RE = re.compile(r"^[0-9]+\.0+$")


def preserve_and_verify_clinical_codes(
    df_raw_retained: pd.DataFrame,
    df_clean: pd.DataFrame,
    spec: TableSpec,
) -> dict[str, Any]:
    """Verify clinical code columns are preserved verbatim as strings without float artifacts."""
    checked_columns: list[dict[str, Any]] = []
    all_passed = True

    for col_spec in spec.selected_columns:
        if not col_spec.is_clinical_code:
            continue

        target_col = col_spec.resolved_target_name
        raw_norm = df_raw_retained[col_spec.source_name].str.strip()
        raw_norm = raw_norm.mask(raw_norm == "", pd.NA).astype("string")

        # Explicitly enforce pandas string dtype on cleaned column.
        clean_series = df_clean[target_col].astype("string")
        df_clean[target_col] = clean_series

        non_null_clean = clean_series.dropna()
        non_null_raw = raw_norm.dropna()

        raw_leading_zero_count = int(non_null_raw.str.match(_LEADING_ZERO_RE).sum())
        clean_leading_zero_count = int(non_null_clean.str.match(_LEADING_ZERO_RE).sum())

        raw_float_artifact_count = int(non_null_raw.str.match(_FLOAT_ARTIFACT_RE).sum())
        clean_float_artifact_count = int(non_null_clean.str.match(_FLOAT_ARTIFACT_RE).sum())

        exact_match = bool(raw_norm.equals(clean_series))
        leading_zeros_preserved = raw_leading_zero_count == clean_leading_zero_count
        no_new_float_artifacts = clean_float_artifact_count <= raw_float_artifact_count

        col_passed = exact_match and leading_zeros_preserved and no_new_float_artifacts
        if not col_passed:
            all_passed = False

        checked_columns.append(
            {
                "column": target_col,
                "pandas_dtype": str(clean_series.dtype),
                "non_null_count": int(len(non_null_clean)),
                "raw_leading_zero_count": raw_leading_zero_count,
                "clean_leading_zero_count": clean_leading_zero_count,
                "leading_zeros_preserved": leading_zeros_preserved,
                "clean_float_artifact_count": clean_float_artifact_count,
                "exact_string_match_with_raw": exact_match,
                "passed": col_passed,
            }
        )

    return {
        "checked_columns": checked_columns,
        "passed": all_passed,
    }
