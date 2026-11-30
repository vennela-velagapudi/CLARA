#!/usr/bin/env python3
"""CLARA Phase 0 — Metadata-Only Dataset Inspection Script.

Inspects an external local clinical dataset directory (such as MIMIC-IV) and
produces a local, metadata-only inventory report in JSON and Markdown formats.

STRICT PRIVACY GUARANTEE:
- Never prints or writes actual patient records, clinical values, sample rows,
  free-text clinical notes, unique value lists, or patient identifiers.
- Only collects and reports structural metadata:
  * Available files and relative paths
  * File extensions (including compound extensions such as .csv.gz)
  * File sizes
  * CSV / CSV.GZ column headers
  * Inferred column data types
  * Exact row counts
  * Per-column missing-value counts and percentages
  * Exact duplicate-row counts where practical (bounded by a memory safety limit)
- Performs read-only inspection; never modifies, cleans, copies, or imports data.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, TextIO

# Increase CSV field size limit safely across platforms (including Windows 32-bit C long).
_FIELD_LIMIT = sys.maxsize
while True:
    try:
        csv.field_size_limit(_FIELD_LIMIT)
        break
    except OverflowError:
        _FIELD_LIMIT = int(_FIELD_LIMIT / 10)

TABULAR_EXTENSIONS: dict[str, tuple[str, bool]] = {
    ".csv": (",", False),
    ".csv.gz": (",", True),
    ".tsv": ("\t", False),
    ".tsv.gz": ("\t", True),
}

COMPOUND_ARCHIVE_SUFFIXES = {".gz", ".bz2", ".xz", ".zst", ".zip"}

# Standard MIMIC relational key column names (header-name check only; no values read/stored).
TRACKED_KEY_COLUMNS = ("subject_id", "hadm_id", "stay_id", "transfer_id", "caregiver_id")

# Compiled regexes for fast, streaming scalar type inference.
_INT_RE = re.compile(r"^[+-]?(?:0|[1-9][0-9]*)$")
_BOOL_VALUES = {"true", "false"}
_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)


@dataclass
class ColumnProfile:
    """Streaming metadata accumulator for a single column (stores no cell values)."""

    name: str
    non_null_count: int = 0
    missing_count: int = 0
    can_be_int: bool = True
    can_be_float: bool = True
    can_be_bool: bool = True
    can_be_datetime: bool = True

    def observe(self, raw_value: str) -> None:
        val = raw_value.strip()
        if not val:
            self.missing_count += 1
            return

        self.non_null_count += 1

        if self.can_be_int and not _INT_RE.match(val):
            self.can_be_int = False

        if self.can_be_float:
            if not self.can_be_int:
                try:
                    parsed = float(val)
                    if not math.isfinite(parsed):
                        self.can_be_float = False
                except ValueError:
                    self.can_be_float = False

        if self.can_be_bool and val.lower() not in _BOOL_VALUES:
            self.can_be_bool = False

        if self.can_be_datetime and not _DATETIME_RE.match(val):
            self.can_be_datetime = False

    def inferred_dtype(self) -> str:
        if self.non_null_count == 0:
            return "empty"
        if self.can_be_int:
            return "integer"
        if self.can_be_float:
            return "float"
        if self.can_be_bool:
            return "boolean"
        if self.can_be_datetime:
            return "datetime"
        return "string"

    def to_dict(self, total_rows: int) -> dict[str, Any]:
        missing_pct = round((self.missing_count / total_rows) * 100.0, 2) if total_rows > 0 else 0.0
        return {
            "name": self.name,
            "inferred_dtype": self.inferred_dtype(),
            "non_null_count": self.non_null_count,
            "missing_count": self.missing_count,
            "missing_pct": missing_pct,
        }


@dataclass
class TabularAudit:
    """Metadata-only summary of a single CSV/TSV (plain or gzipped) file."""

    headers: list[str] = field(default_factory=list)
    column_count: int = 0
    row_count: int = 0
    total_missing_cells: int = 0
    duplicate_row_count: int | None = None
    duplicate_check_status: str = "not_run"
    duplicate_check_note: str | None = None
    present_key_columns: list[str] = field(default_factory=list)
    malformed_row_count: int = 0
    columns: list[dict[str, Any]] = field(default_factory=list)
    error_type: str | None = None


def get_effective_extension(path: Path) -> str:
    """Return lowercase extension, preserving compound extensions like .csv.gz."""
    suffixes = [s.lower() for s in path.suffixes]
    if not suffixes:
        return "(no extension)"
    if len(suffixes) >= 2 and suffixes[-1] in COMPOUND_ARCHIVE_SUFFIXES:
        return "".join(suffixes[-2:])
    return suffixes[-1]


def format_size(num_bytes: int) -> str:
    """Format byte counts into human-readable units."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{int(size)} B" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


def hash_row(row: list[str]) -> bytes:
    """Compute a 16-byte cryptographic digest for a row without retaining row content."""
    hasher = hashlib.blake2b(digest_size=16)
    for cell in row:
        encoded = cell.encode("utf-8", errors="replace")
        hasher.update(len(encoded).to_bytes(4, "little", signed=False))
        hasher.update(encoded)
    return hasher.digest()


def open_text_stream(file_path: Path, is_gzipped: bool) -> TextIO:
    """Open plain or gzipped text file in UTF-8 with safe fallback decoding."""
    if is_gzipped:
        return gzip.open(file_path, mode="rt", encoding="utf-8-sig", errors="replace", newline="")
    return file_path.open(mode="r", encoding="utf-8-sig", errors="replace", newline="")


def inspect_tabular_file(
    file_path: Path,
    delimiter: str,
    is_gzipped: bool,
    max_duplicate_rows: int,
) -> TabularAudit:
    """Stream-inspect a CSV/TSV file and return structural metadata only."""
    audit = TabularAudit()

    try:
        with open_text_stream(file_path, is_gzipped=is_gzipped) as handle:
            reader = csv.reader(handle, delimiter=delimiter)
            try:
                raw_headers = next(reader)
            except StopIteration:
                audit.duplicate_row_count = 0
                audit.duplicate_check_status = "computed"
                return audit

            headers = [h.strip() for h in raw_headers]
            audit.headers = headers
            audit.column_count = len(headers)
            lower_headers = {h.lower() for h in headers}
            audit.present_key_columns = [k for k in TRACKED_KEY_COLUMNS if k in lower_headers]

            profiles = [ColumnProfile(name=h) for h in headers]
            col_count = len(profiles)

            check_duplicates = max_duplicate_rows > 0
            seen_hashes: set[bytes] = set()
            duplicate_count = 0
            duplicate_status = "computed" if check_duplicates else "disabled"
            duplicate_note: str | None = (
                None if check_duplicates else "Duplicate detection disabled via CLI flag."
            )

            row_count = 0
            malformed_rows = 0

            for row in reader:
                row_count += 1
                if len(row) != col_count:
                    malformed_rows += 1

                for idx in range(col_count):
                    cell = row[idx] if idx < len(row) else ""
                    profiles[idx].observe(cell)

                if check_duplicates:
                    if row_count > max_duplicate_rows:
                        # Free memory immediately for very large tables.
                        seen_hashes.clear()
                        check_duplicates = False
                        duplicate_status = "skipped_row_limit"
                        duplicate_note = (
                            f"Row count exceeded --max-duplicate-rows ({max_duplicate_rows:,}); "
                            "exact duplicate hashing skipped to bound memory."
                        )
                    else:
                        digest = hash_row(row)
                        if digest in seen_hashes:
                            duplicate_count += 1
                        else:
                            seen_hashes.add(digest)

            audit.row_count = row_count
            audit.malformed_row_count = malformed_rows
            audit.columns = [p.to_dict(row_count) for p in profiles]
            audit.total_missing_cells = sum(p.missing_count for p in profiles)
            audit.duplicate_check_status = duplicate_status
            audit.duplicate_check_note = duplicate_note
            audit.duplicate_row_count = duplicate_count if duplicate_status == "computed" else None

    except Exception as exc:  # noqa: BLE001 — intentionally record type name only, never raw content
        audit.error_type = type(exc).__name__
        audit.duplicate_check_status = "error"
        audit.duplicate_check_note = f"Inspection failed with {type(exc).__name__}."

    return audit


def iter_dataset_files(dataset_dir: Path) -> Iterator[Path]:
    """Yield all files beneath dataset_dir in deterministic relative-path order."""
    all_files: list[Path] = []
    for root, dirs, files in os.walk(dataset_dir):
        dirs.sort()
        files.sort()
        root_path = Path(root)
        for filename in files:
            all_files.append(root_path / filename)
    all_files.sort(key=lambda p: p.relative_to(dataset_dir).as_posix().lower())
    yield from all_files


def audit_dataset(dataset_dir: Path, max_duplicate_rows: int) -> dict[str, Any]:
    """Audit all files in dataset_dir and return a metadata-only report dictionary."""
    files_report: list[dict[str, Any]] = []
    extension_counts: Counter[str] = Counter()
    total_size_bytes = 0
    tabular_file_count = 0
    total_tabular_rows = 0

    for file_path in iter_dataset_files(dataset_dir):
        rel_path = file_path.relative_to(dataset_dir).as_posix()
        size_bytes = file_path.stat().st_size
        ext = get_effective_extension(file_path)

        total_size_bytes += size_bytes
        extension_counts[ext] += 1

        entry: dict[str, Any] = {
            "relative_path": rel_path,
            "extension": ext,
            "size_bytes": size_bytes,
            "size_human": format_size(size_bytes),
            "is_tabular": ext in TABULAR_EXTENSIONS,
        }

        if ext in TABULAR_EXTENSIONS:
            delimiter, is_gzipped = TABULAR_EXTENSIONS[ext]
            tabular_audit = inspect_tabular_file(
                file_path=file_path,
                delimiter=delimiter,
                is_gzipped=is_gzipped,
                max_duplicate_rows=max_duplicate_rows,
            )
            tabular_file_count += 1
            total_tabular_rows += tabular_audit.row_count
            entry["tabular"] = {
                "column_count": tabular_audit.column_count,
                "row_count": tabular_audit.row_count,
                "total_missing_cells": tabular_audit.total_missing_cells,
                "duplicate_row_count": tabular_audit.duplicate_row_count,
                "duplicate_check_status": tabular_audit.duplicate_check_status,
                "duplicate_check_note": tabular_audit.duplicate_check_note,
                "present_key_columns": tabular_audit.present_key_columns,
                "malformed_row_count": tabular_audit.malformed_row_count,
                "headers": tabular_audit.headers,
                "columns": tabular_audit.columns,
                "error_type": tabular_audit.error_type,
            }

        files_report.append(entry)

    return {
        "schema_version": "1.0",
        "privacy_notice": (
            "Metadata-only inventory. Contains zero patient records, zero clinical values, "
            "and zero free-text notes."
        ),
        "missing_value_definition": "empty_or_whitespace",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_directory_name": dataset_dir.name,
        "summary": {
            "total_files": len(files_report),
            "tabular_files": tabular_file_count,
            "non_tabular_files": len(files_report) - tabular_file_count,
            "total_size_bytes": total_size_bytes,
            "total_size_human": format_size(total_size_bytes),
            "total_tabular_rows": total_tabular_rows,
            "extensions": dict(sorted(extension_counts.items())),
            "max_duplicate_rows_limit": max_duplicate_rows,
        },
        "files": files_report,
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    """Render the metadata-only inventory dictionary into a clean Markdown report."""
    summary = report["summary"]
    lines: list[str] = [
        "# CLARA — Metadata-Only Dataset Inventory Report",
        "",
        f"> **Privacy Notice:** {report['privacy_notice']}",
        "",
        "## 1. Overview",
        "",
        f"- **Dataset Directory Name:** `{report['dataset_directory_name']}`",
        f"- **Generated (UTC):** `{report['generated_at_utc']}`",
        f"- **Total Files:** `{summary['total_files']}`",
        f"- **Tabular Files (`.csv` / `.csv.gz` / `.tsv` / `.tsv.gz`):** `{summary['tabular_files']}`",
        f"- **Non-Tabular Files:** `{summary['non_tabular_files']}`",
        f"- **Total Size:** `{summary['total_size_human']}` (`{summary['total_size_bytes']:,}` bytes)",
        f"- **Total Tabular Rows:** `{summary['total_tabular_rows']:,}`",
        f"- **Missing-Value Definition:** `{report['missing_value_definition']}`",
        f"- **Duplicate-Check Row Limit:** `{summary['max_duplicate_rows_limit']:,}`",
        "",
        "## 2. File Extensions",
        "",
        "| Extension | File Count |",
        "| :--- | ---: |",
    ]

    for ext, count in summary["extensions"].items():
        lines.append(f"| `{ext}` | {count} |")

    lines.extend(
        [
            "",
            "## 3. File Inventory",
            "",
            "| Relative Path | Extension | Size | Rows | Columns | Duplicate Rows | Key Columns Present |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | :--- |",
        ]
    )

    for entry in report["files"]:
        rel_path = entry["relative_path"]
        ext = entry["extension"]
        size_h = entry["size_human"]
        if entry["is_tabular"]:
            tab = entry["tabular"]
            rows_str = f"{tab['row_count']:,}"
            cols_str = str(tab["column_count"])
            if tab["duplicate_check_status"] == "computed":
                dup_str = f"{tab['duplicate_row_count']:,}"
            else:
                dup_str = f"`{tab['duplicate_check_status']}`"
            keys_str = ", ".join(f"`{k}`" for k in tab["present_key_columns"]) or "—"
        else:
            rows_str = "—"
            cols_str = "—"
            dup_str = "—"
            keys_str = "—"
        lines.append(
            f"| `{rel_path}` | `{ext}` | {size_h} | {rows_str} | {cols_str} | {dup_str} | {keys_str} |"
        )

    lines.extend(["", "## 4. Tabular Schema & Missingness Details", ""])

    for entry in report["files"]:
        if not entry["is_tabular"]:
            continue
        tab = entry["tabular"]
        lines.append(f"### `{entry['relative_path']}`")
        lines.append("")
        lines.append(
            f"- **Size:** {entry['size_human']} ({entry['size_bytes']:,} bytes) | "
            f"**Rows:** {tab['row_count']:,} | **Columns:** {tab['column_count']} | "
            f"**Total Missing Cells:** {tab['total_missing_cells']:,}"
        )
        if tab["duplicate_check_status"] == "computed":
            lines.append(f"- **Exact Duplicate Rows:** {tab['duplicate_row_count']:,}")
        else:
            lines.append(
                f"- **Duplicate Check:** `{tab['duplicate_check_status']}`"
                + (f" ({tab['duplicate_check_note']})" if tab["duplicate_check_note"] else "")
            )
        if tab["malformed_row_count"] > 0:
            lines.append(
                f"- **Malformed Rows (column-count mismatch):** {tab['malformed_row_count']:,}"
            )
        if tab["error_type"]:
            lines.append(f"- **Error Type:** `{tab['error_type']}`")
        lines.append("")

        if tab["columns"]:
            lines.append("| Column | Inferred Type | Non-Null | Missing | Missing % |")
            lines.append("| :--- | :--- | ---: | ---: | ---: |")
            for col in tab["columns"]:
                lines.append(
                    f"| `{col['name']}` | `{col['inferred_dtype']}` | "
                    f"{col['non_null_count']:,} | {col['missing_count']:,} | "
                    f"{col['missing_pct']:.2f}% |"
                )
            lines.append("")

    return "\n".join(lines) + "\n"


def is_subpath(child: Path, parent: Path) -> bool:
    """Return True if child is inside parent (or equal to parent)."""
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    repo_root = Path(__file__).resolve().parent.parent
    default_output_dir = repo_root / "data" / "audit"

    parser = argparse.ArgumentParser(
        description=(
            "Inspect an external MIMIC-IV dataset directory and generate local "
            "metadata-only inventory reports (JSON and Markdown) without printing "
            "or storing any patient records or clinical values."
        )
    )
    parser.add_argument(
        "dataset_dir",
        type=Path,
        help="Path to the external dataset directory (must reside outside the Git repository).",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=default_output_dir,
        help=f"Local directory to write metadata reports (default: {default_output_dir}).",
    )
    parser.add_argument(
        "--max-duplicate-rows",
        type=int,
        default=2_000_000,
        help=(
            "Maximum rows per table for exact duplicate-row hashing (default: 2,000,000). "
            "Set to 0 to disable duplicate checking."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    dataset_dir: Path = args.dataset_dir.expanduser().resolve()
    output_dir: Path = args.output_dir.expanduser().resolve()
    repo_root = Path(__file__).resolve().parent.parent

    if not dataset_dir.exists():
        print(f"Error: dataset directory does not exist: {dataset_dir}", file=sys.stderr)
        return 1
    if not dataset_dir.is_dir():
        print(f"Error: dataset path is not a directory: {dataset_dir}", file=sys.stderr)
        return 1

    if is_subpath(dataset_dir, repo_root):
        print(
            "WARNING: The target dataset directory appears to be inside the CLARA repository. "
            "Per AGENTS.md, raw MIMIC-IV datasets must remain outside the Git repository.",
            file=sys.stderr,
        )

    report = audit_dataset(dataset_dir=dataset_dir, max_duplicate_rows=args.max_duplicate_rows)

    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "dataset_inventory.json"
    md_path = output_dir / "dataset_inventory.md"

    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown_report(report), encoding="utf-8")

    summary = report["summary"]
    print("CLARA Phase 0 — Metadata-Only Dataset Audit Complete")
    print(f"Dataset directory : {report['dataset_directory_name']}")
    print(f"Total files       : {summary['total_files']}")
    print(f"Tabular files     : {summary['tabular_files']}")
    print(f"Total size        : {summary['total_size_human']}")
    print(f"Total tabular rows: {summary['total_tabular_rows']:,}")
    print(f"Extensions        : {summary['extensions']}")
    print(f"JSON report       : {json_path}")
    print(f"Markdown report   : {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
