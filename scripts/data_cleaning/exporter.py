"""Parquet exporter with read-back verification for cleaned local tables."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd


def format_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{int(size)} B" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def export_and_verify_parquet(
    df: pd.DataFrame,
    target_name: str,
    output_dir: Path,
) -> dict[str, Any]:
    """Write cleaned DataFrame to Parquet and verify read-back row/column/null parity."""
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"{target_name}.parquet"

    df.to_parquet(out_path, engine="pyarrow", index=False, compression="snappy")

    # Read-back verification (aggregate metadata only).
    read_back = pd.read_parquet(out_path, engine="pyarrow")
    row_match = len(read_back) == len(df)
    col_match = list(read_back.columns) == list(df.columns)
    null_match = all(
        int(read_back[c].isna().sum()) == int(df[c].isna().sum()) for c in df.columns
    )
    verified = row_match and col_match and null_match

    size_bytes = out_path.stat().st_size
    return {
        "target_name": target_name,
        "filename": out_path.name,
        "relative_path": f"data/processed/{out_path.name}",
        "size_bytes": size_bytes,
        "size_human": format_size(size_bytes),
        "row_count": len(df),
        "column_count": len(df.columns),
        "columns": list(df.columns),
        "parquet_dtypes": {col: str(read_back[col].dtype) for col in read_back.columns},
        "readback_verified": verified,
        "readback_checks": {
            "row_count_match": row_match,
            "column_names_match": col_match,
            "null_counts_match": null_match,
        },
    }
