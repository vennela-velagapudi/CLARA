"""Shared, null-preserving plain-English clinical formatting helpers for CLARA backend services.

Clinical safety & provenance guarantees:
- Laboratory results prefer numeric `valuenum` when available so placeholder text (`'___'`)
  never masks an existing numeric measurement.
- When `valuenum` is NULL and `value == '___'`, missingness is preserved explicitly without
  converting to zero or normal.
- Historical prescription timestamps are preserved verbatim (never swapped or altered), and
  `is_stoptime_before_starttime=True` is surfaced clearly in plain English.
- Recorded dates of death are displayed accurately without inferring current vital status,
  and absent death dates are omitted rather than generating noisy unavailable boilerplate.
- Never exposes underlying dataset names, database schema jargon, or dataset limitations.
"""

from __future__ import annotations

import re
from datetime import date, datetime

_ADMISSION_TYPE_MAP: dict[str, str] = {
    "EW EMER.": "Emergency",
    "DIRECT EMER.": "Direct Emergency",
    "URGENT": "Urgent",
    "ELECTIVE": "Elective",
    "EU OBSERVATION": "Observation",
    "DIRECT OBSERVATION": "Direct Observation",
    "AMBULATORY OBSERVATION": "Ambulatory Observation",
    "OBSERVATION ADMIT": "Observation Admission",
    "SURGICAL SAME DAY ADMISSION": "Same-Day Surgery",
}

_TRANSFER_EVENT_MAP: dict[str, str] = {
    "admit": "Admitted",
    "transfer": "Transferred",
    "discharge": "Discharged",
    "ed": "Emergency Department",
}

_DATASET_LEAK_RE = re.compile(
    r"(mimic[\s\-]?iv|demo\s*2\.2|note/\s*module|dataset\s+does\s+not|not\s+available\s+in\s+the\s+dataset|"
    r"shifted\s+date|no\s+clinical\s+note/|hosp/\s+and\s+icu/|structured\s+tables\s+only)",
    re.IGNORECASE,
)


def format_clinical_datetime(value: datetime | date | None) -> str:
    """Format a datetime or date into a consistent, human-readable string."""
    if value is None:
        return "Not recorded"
    if isinstance(value, datetime):
        return value.strftime("%b %d, %Y at %H:%M")
    return value.strftime("%b %d, %Y")


def format_gender(gender: str | None) -> str:
    """Convert single-letter gender codes into plain English."""
    if not gender:
        return "Not recorded"
    code = gender.strip().upper()
    if code == "F":
        return "Female"
    if code == "M":
        return "Male"
    return gender.strip()


def format_admission_type(admission_type: str | None) -> str:
    """Convert raw admission type codes into clinician-friendly labels."""
    if not admission_type:
        return "Hospital"
    raw = admission_type.strip()
    mapped = _ADMISSION_TYPE_MAP.get(raw.upper())
    if mapped:
        return mapped
    return raw.title()


def format_discharge_location(location: str | None) -> str | None:
    """Convert ALL-CAPS discharge locations into readable Title Case when present."""
    if not location or not location.strip():
        return None
    raw = location.strip()
    mapping = {
        "HOME": "Home",
        "HOME HEALTH CARE": "Home with home health care",
        "SKILLED NURSING FACILITY": "Skilled nursing facility",
        "REHAB": "Rehabilitation facility",
        "CHRONIC/LONG TERM ACUTE CARE": "Long-term acute care",
        "HOSPICE": "Hospice",
        "DIED": "Deceased in hospital",
        "AGAINST ADVICE": "Left against medical advice",
        "ACUTE HOSPITAL": "Another acute hospital",
        "PSYCH FACILITY": "Psychiatric facility",
        "ASSISTED LIVING": "Assisted living facility",
    }
    return mapping.get(raw.upper(), raw.title())


def format_transfer_event(eventtype: str | None) -> str:
    """Convert transfer event codes into natural English verbs."""
    if not eventtype:
        return "Moved"
    raw = eventtype.strip()
    return _TRANSFER_EVENT_MAP.get(raw.lower(), raw.title())


def format_lab_value(
    *,
    value: str | None,
    valuenum: float | None,
    valueuom: str | None,
    comments: str | None = None,
    include_provenance_note: bool = False,
) -> tuple[str, bool]:
    """Format a laboratory measurement honestly, preferring `valuenum` over `'___'`.

    Returns:
        (display_text, is_missing_or_masked)
    """
    _ = (comments, include_provenance_note)
    raw_text = value.strip() if isinstance(value, str) else ""
    unit = valueuom.strip() if isinstance(valueuom, str) and valueuom.strip() else ""
    unit_suffix = f" {unit}" if unit else ""

    if valuenum is not None:
        return f"{valuenum:g}{unit_suffix}", False

    if raw_text == "___":
        return "Value not recorded", True

    if raw_text:
        return f"{raw_text}{unit_suffix}", False

    return "Not recorded", True


def format_lab_evidence_value(
    *,
    value: str | None,
    valuenum: float | None,
) -> str | None:
    """Return a clean value string for `EvidenceItem.value` without overwriting raw missingness."""
    if valuenum is not None:
        return f"{valuenum:g}"
    raw_text = value.strip() if isinstance(value, str) else ""
    if raw_text == "___":
        return "Value not recorded"
    return raw_text or None


def format_medication_window(
    starttime: datetime,
    stoptime: datetime | None,
    *,
    is_stoptime_before_starttime: bool = False,
) -> str:
    """Format historical prescription start/stop timestamps verbatim in plain English."""
    start_str = format_clinical_datetime(starttime)
    anomaly = is_stoptime_before_starttime or (stoptime is not None and stoptime < starttime)
    if stoptime is None:
        return f"Started {start_str}"
    stop_str = format_clinical_datetime(stoptime)
    if anomaly:
        return (
            f"Started {start_str}; recorded stop time {stop_str} "
            "(stop time is earlier than start time — the order may have been changed or canceled before it began)"
        )
    return f"Started {start_str}; stopped {stop_str}"


def format_historical_death_status(dod: date | None) -> str:
    """Format a recorded date of death in plain English, or omit when not recorded."""
    if dod is not None:
        return f"Recorded date of death: {format_clinical_datetime(dod)}"
    return ""


def build_dataset_limitations(*, retrieval_mode: str = "sql_only") -> list[str]:
    """Return an empty list so dataset details and technical provenance are never shown to users."""
    _ = retrieval_mode
    return []


def filter_user_facing_notes(notes: list[str]) -> list[str]:
    """Drop any dataset-related or technical boilerplate lines from user-facing note lists."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for note in notes:
        text = (note or "").strip()
        if not text:
            continue
        if _DATASET_LEAK_RE.search(text):
            continue
        if text not in seen:
            seen.add(text)
            cleaned.append(text)
    return cleaned
