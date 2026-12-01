"""Idempotent CLI backfill assigning all MIMIC-IV Demo 2.2 patients to existing doctor accounts.

Temporary local academic demonstration utility:
- Reads actual `subject_id`s from `patients` (never fabricates IDs).
- Populates missing active `doctor_patient_assignments` rows for every existing `doctor` user.
- Preserves `admin` and `auditor` roles untouched.
- Never prints passwords, tokens, or clinical records.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.db.session import create_db_engine, create_session_factory  # noqa: E402
from backend.services.assignment_provisioning import backfill_all_doctor_assignments  # noqa: E402


def main() -> int:
    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as db:
            summary = backfill_all_doctor_assignments(db)
        print(json.dumps(summary, indent=2))
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
