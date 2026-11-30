"""Schema validation against the audited source-to-target specification."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from scripts.data_cleaning.schema_spec import TableSpec


@dataclass
class SchemaValidationResult:
    """Metadata-only schema validation result for one table."""

    source_rel_path: str
    target_name: str
    expected_columns: list[str]
    actual_columns: list[str]
    missing_expected_columns: list[str] = field(default_factory=list)
    unexpected_source_columns: list[str] = field(default_factory=list)
    completely_empty_source_columns: list[str] = field(default_factory=list)
    renamed_columns: dict[str, str] = field(default_factory=dict)
    selected_source_columns: list[str] = field(default_factory=list)
    excluded_source_columns: list[str] = field(default_factory=list)
    passed: bool = True

    def to_dict(self) -> dict:
        return {
            "source_rel_path": self.source_rel_path,
            "target_name": self.target_name,
            "expected_column_count": len(self.expected_columns),
            "actual_column_count": len(self.actual_columns),
            "missing_expected_columns": self.missing_expected_columns,
            "unexpected_source_columns": self.unexpected_source_columns,
            "completely_empty_source_columns": self.completely_empty_source_columns,
            "renamed_columns": self.renamed_columns,
            "selected_source_columns": self.selected_source_columns,
            "excluded_source_columns": self.excluded_source_columns,
            "passed": self.passed,
        }


def validate_table_schema(df_raw: pd.DataFrame, spec: TableSpec) -> SchemaValidationResult:
    """Validate raw CSV headers against TableSpec without exposing any cell values."""
    actual_cols = [str(c).strip() for c in df_raw.columns]
    expected_cols = [c.source_name for c in spec.columns]

    actual_set = set(actual_cols)
    expected_set = set(expected_cols)

    missing_expected = [c for c in expected_cols if c not in actual_set]
    unexpected = [c for c in actual_cols if c not in expected_set]

    empty_cols: list[str] = []
    for col in df_raw.columns:
        series = df_raw[col]
        if len(series) == 0 or (series.str.strip() == "").all():
            empty_cols.append(str(col))

    renamed = {
        c.source_name: c.resolved_target_name
        for c in spec.selected_columns
        if c.target_name and c.target_name != c.source_name
    }

    selected_cols = [c.source_name for c in spec.selected_columns]
    excluded_cols = [c.source_name for c in spec.excluded_columns]

    # Required selected columns must all exist in the raw CSV.
    missing_selected = [c for c in selected_cols if c not in actual_set]
    passed = len(missing_selected) == 0 and len(missing_expected) == 0

    return SchemaValidationResult(
        source_rel_path=spec.source_rel_path,
        target_name=spec.target_name or spec.source_rel_path,
        expected_columns=expected_cols,
        actual_columns=actual_cols,
        missing_expected_columns=missing_expected,
        unexpected_source_columns=unexpected,
        completely_empty_source_columns=empty_cols,
        renamed_columns=renamed,
        selected_source_columns=selected_cols,
        excluded_source_columns=excluded_cols,
        passed=passed,
    )
