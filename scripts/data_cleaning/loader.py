"""Dataset loader for MIMIC-IV CSV and CSV.GZ files.

Key guarantees:
- Supports both uncompressed `.csv` and compressed `.csv.gz` transparently.
- Reads all columns initially as raw string (`dtype=str`, `keep_default_na=False`)
  so Pandas never coerces clinical codes (`drg_code`, `ndc`, `icd_code`, `gsn`)
  into floats or strips leading zeros before explicit typed conversion.
- Never modifies raw source files; provides read-only fingerprint snapshots
  (size, mtime_ns, sha256) so the pipeline can verify raw files remained untouched.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from scripts.data_cleaning.schema_spec import TableSpec


@dataclass(frozen=True)
class FileFingerprint:
    """Read-only integrity fingerprint of a source file."""

    relative_path: str
    resolved_path: str
    size_bytes: int
    mtime_ns: int
    sha256: str


def resolve_table_path(dataset_dir: Path, source_rel_path: str) -> Path:
    """Resolve a table path supporting either `.csv` or `.csv.gz`."""
    direct = dataset_dir / source_rel_path
    if direct.exists():
        return direct

    if source_rel_path.endswith(".csv"):
        gz_candidate = dataset_dir / f"{source_rel_path}.gz"
        if gz_candidate.exists():
            return gz_candidate
    elif source_rel_path.endswith(".csv.gz"):
        plain_candidate = dataset_dir / source_rel_path[:-3]
        if plain_candidate.exists():
            return plain_candidate

    raise FileNotFoundError(
        f"Source table not found in dataset directory: {source_rel_path} (checked .csv and .csv.gz)"
    )


def compute_file_fingerprint(dataset_dir: Path, file_path: Path) -> FileFingerprint:
    """Compute SHA-256 and stat metadata without printing or altering file contents."""
    stat = file_path.stat()
    hasher = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return FileFingerprint(
        relative_path=file_path.relative_to(dataset_dir).as_posix(),
        resolved_path=str(file_path),
        size_bytes=stat.st_size,
        mtime_ns=stat.st_mtime_ns,
        sha256=hasher.hexdigest(),
    )


def snapshot_raw_directory(dataset_dir: Path) -> dict[str, FileFingerprint]:
    """Capture read-only SHA-256 fingerprints for every file in dataset_dir."""
    snapshots: dict[str, FileFingerprint] = {}
    for file_path in sorted(p for p in dataset_dir.rglob("*") if p.is_file()):
        fp = compute_file_fingerprint(dataset_dir, file_path)
        snapshots[fp.relative_path] = fp
    return snapshots


def verify_raw_unchanged(
    before: dict[str, FileFingerprint],
    after: dict[str, FileFingerprint],
) -> tuple[bool, list[str]]:
    """Verify that no raw source files were added, removed, or modified."""
    issues: list[str] = []
    before_keys = set(before.keys())
    after_keys = set(after.keys())

    for missing in sorted(before_keys - after_keys):
        issues.append(f"Raw file disappeared: {missing}")
    for added in sorted(after_keys - before_keys):
        issues.append(f"Unexpected file created in raw dataset directory: {added}")

    for key in sorted(before_keys & after_keys):
        b, a = before[key], after[key]
        if b.sha256 != a.sha256 or b.size_bytes != a.size_bytes:
            issues.append(f"Raw file content changed: {key}")

    return (len(issues) == 0), issues


def load_raw_table(dataset_dir: Path, spec: TableSpec) -> tuple[pd.DataFrame, Path]:
    """Load a raw CSV / CSV.GZ table strictly as strings with zero silent NA coercion."""
    file_path = resolve_table_path(dataset_dir, spec.source_rel_path)
    df = pd.read_csv(
        file_path,
        dtype=str,
        keep_default_na=False,
        na_filter=False,
        low_memory=False,
    )
    return df, file_path


def load_csv_headers_and_count(dataset_dir: Path, source_rel_path: str) -> tuple[list[str], int, Path]:
    """Load only headers and row count for an excluded table (metadata-only)."""
    file_path = resolve_table_path(dataset_dir, source_rel_path)
    header_df = pd.read_csv(file_path, nrows=0, dtype=str)
    headers = list(header_df.columns)
    row_count = 0
    for chunk in pd.read_csv(
        file_path,
        usecols=[0],
        dtype=str,
        keep_default_na=False,
        na_filter=False,
        chunksize=100_000,
    ):
        row_count += len(chunk)
    return headers, row_count, file_path
