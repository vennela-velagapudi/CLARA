#!/usr/bin/env python3
"""Top-level CLI wrapper for CLARA Phase 1 MIMIC-IV Data Cleaning Pipeline."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure repository root is on sys.path when invoked as `python scripts/clean_dataset.py`.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.data_cleaning.pipeline import main

if __name__ == "__main__":
    raise SystemExit(main())
