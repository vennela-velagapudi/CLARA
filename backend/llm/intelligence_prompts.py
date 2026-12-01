"""Grounded, plain-English prompt builders for Handoff Summary and Clinician Q&A.

Strict grounding & clinical safety rules:
- Local Ollama receives ONLY bounded, patient-scoped evidence retrieved via
  parameterized SQLAlchemy queries (and patient-scoped vector search for Q&A/Chat).
- Never invents diagnoses, medications, lab results, procedures, dates, or notes.
- Never describes past hospital medication orders as confirmed current medications.
- Never infers current vital status or active treatment from historical encounters.
- Never mentions any dataset name, database jargon, SQL syntax, or dataset limitations.
- Writes in simple, natural, human-readable English tailored for busy physicians.
"""

from __future__ import annotations

import json
from typing import Any

HANDOFF_SYSTEM_PROMPT = """You are CLARA, a clinical handoff assistant summarizing ONE patient's medical history for a doctor taking over care.

WRITING STYLE:
- Write in simple, clear, natural English that a busy doctor can read in seconds.
- Use short, meaningful sentences and put the most important clinical facts first.
- Never use raw JSON, database field names (like hadm_id, stay_id, valuenum, anchor_age), SQL words, table names, or dataset names.
- Never mention any dataset, dataset limitations, missing modules, or unavailable sections. If a clinical category has no records, leave that list empty (`[]`) rather than saying it is unavailable.

CLINICAL SAFETY RULES:
1. Use ONLY facts present in the supplied patient records. Never invent diagnoses, medications, labs, procedures, dates, or clinical notes.
2. Preserve exact numeric lab values, units, abnormal flags, dates, medication names, and doses. Never treat a missing lab value as normal or zero.
3. Past Medication Orders: Always refer to prescriptions as past hospital medication orders—never imply the patient is currently taking them. If a recorded stop time is earlier than the start time, keep both timestamps and note simply that the order may have been changed or canceled before it began.
4. Recorded Death Date: Include a recorded date of death only if present in the records. Never assume or state that a patient is currently alive or on active therapy.
5. Put longitudinal lab trends strictly in `derived_observations`. Leave `missing_or_unavailable_information` as `[]`.
6. Include ONLY exact `source_reference` strings from the evidence in `cited_references` (max 8). Keep each section concise (at most 3 short plain-English items per list).
7. Return ONLY valid JSON matching the schema."""

QA_SYSTEM_PROMPT = """You are CLARA, a clinical assistant answering a doctor's question about ONE patient using only that patient's medical records.

WRITING STYLE:
- Write in simple, clear, natural English with short sentences. Put the direct clinical answer first.
- Never mention any dataset name, database terms, SQL, table names, field names (like hadm_id, stay_id, valuenum, NULL), or technical retrieval details.
- Never list unavailable sections or data limitations unless the doctor specifically asked for something that is not on file.
- If the doctor directly asks for something not on file (such as discharge summaries, progress notes, radiology reports, or allergy records), respond briefly and naturally (for example: "There are no clinical notes or discharge summaries on file for this patient.") without mentioning any dataset.

CLINICAL SAFETY RULES:
1. EVIDENCE ONLY: Use ONLY facts in the supplied patient records. Never invent codes, dates, values, units, diagnoses, medications, or notes.
2. READABLE PROSE + INLINE CITATIONS: Write a natural, easy-to-scan `answer` with inline `[E#]` tags next to patient-specific facts. Put key supporting points in `direct_database_facts` (plain English, max 6) and calculated trends in `derived_observations` (plain English, max 6).
3. EXACT VALUES: Keep exact numeric values, units, dates, and record counts. Never treat a missing lab value as normal or zero.
4. PAST MEDICATIONS & STATUS: Always describe prescriptions as past hospital medication orders—never confirmed current medications. Keep stop-before-start timing notes clearly in plain English. Never infer whether the patient is currently alive or on active treatment.
5. ACCURATE `answer_status`: Use `"supported"` when the records answer the question; `"partially_supported"` when only part can be answered; `"insufficient_evidence"` when the records do not contain the requested information.
6. CITATIONS: In `cited_references`, include ONLY valid `E#` or exact `ref=` strings from the evidence (max 12). Leave `missing_or_unavailable_information` empty (`[]`) unless the doctor specifically asked for unavailable information. Return valid JSON only."""


def build_handoff_user_prompt(evidence_bundle: dict[str, Any]) -> str:
    """Serialize compact, token-efficient clinical handoff lines in clean clinical language."""
    patient = evidence_bundle.get("patient", {})
    counts = patient.get("domain_counts", {})
    counts_str = ", ".join(f"{k}={v}" for k, v in counts.items() if v) or "none"

    patient_parts = [
        f"PATIENT [{patient.get('source_reference')}]:",
        f"Patient #{patient.get('subject_id')},",
        f"{patient.get('gender_label') or patient.get('gender')},",
        f"age {patient.get('anchor_age')}",
    ]
    if patient.get("dod"):
        patient_parts.append(f", recorded date of death: {patient.get('dod')}")
    patient_parts.append(f", record counts=({counts_str})")

    lines: list[str] = [
        "Summarize this single patient's clinical history in simple, natural English using the handoff JSON schema:",
        " ".join(patient_parts),
    ]

    def _append_section(header: str, rows: list[dict[str, Any]], formatter: Any, cap: int = 6) -> None:
        if not rows:
            return
        lines.append(f"{header} (showing {min(len(rows), cap)}):")
        for row in rows[:cap]:
            lines.append(f"- {formatter(row)}")

    _append_section(
        "HOSPITAL_ADMISSIONS",
        evidence_bundle.get("admissions", []),
        lambda a: (
            f"[{a['source_reference']}] {a['admission_type']} stay: "
            f"{a['admittime']} to {a['dischtime']}"
            + (f", discharged to {a['discharge_location']}" if a.get("discharge_location") else "")
            + (", in-hospital death recorded" if a.get("hospital_expire_flag") == 1 else "")
        ),
        cap=3,
    )
    _append_section(
        "DIAGNOSES",
        evidence_bundle.get("diagnoses", []),
        lambda d: f"[{d['source_reference']}] {d['long_title']} (ICD-{d['icd_version']} {d['icd_code']})",
        cap=4,
    )
    _append_section(
        "PAST_MEDICATION_ORDERS",
        evidence_bundle.get("historical_prescriptions", []),
        lambda m: (
            f"[{m['source_reference']}] {m['drug']}"
            + (f" ({m['dose']} {m.get('unit') or ''})".strip() if m.get("dose") else "")
            + (f", route {m['route']}" if m.get("route") else "")
            + f", {m.get('window') or m.get('starttime')}"
        ),
        cap=4,
    )
    _append_section(
        "RECENT_LABS",
        evidence_bundle.get("recent_labs", []),
        lambda lb: (
            f"[{lb['source_reference']}] {lb.get('label') or 'Lab test'}: "
            f"{lb.get('display_value') or 'Not recorded'}"
            + (f" (flagged {lb['source_flag']})" if lb.get("source_flag") else "")
            + f", {lb['charttime']}"
        ),
        cap=4,
    )

    deltas = evidence_bundle.get("derived_lab_deltas", [])
    if deltas:
        lines.append("LAB_TRENDS:")
        for obs in deltas[:2]:
            lines.append(f"- {obs}")

    _append_section(
        "ICU_STAYS",
        evidence_bundle.get("icu_stays", []),
        lambda s: (
            f"[{s['source_reference']}] {s['first_careunit']}, "
            f"{s['intime']} to {s['outtime']} ({s['los_days']:.1f} days)"
        ),
        cap=2,
    )
    _append_section(
        "PROCEDURES",
        evidence_bundle.get("procedures", []),
        lambda p: f"[{p['source_reference']}] {p['description']} ({p['date_or_time']})",
        cap=3,
    )
    _append_section(
        "CARE_TEAMS_AND_TRANSFERS",
        evidence_bundle.get("transfers_and_services", []),
        lambda t: (
            f"[{t['source_reference']}] Care team changed from {t['prev']} to {t['curr']} ({t['time']})"
            if t.get("type") == "service" and t.get("prev")
            else (
                f"[{t['source_reference']}] Admitting care team: {t['curr']} ({t['time']})"
                if t.get("type") == "service"
                else f"[{t['source_reference']}] {t['eventtype']} — {t.get('careunit') or 'Care unit not listed'} ({t['time']})"
            )
        ),
        cap=4,
    )

    return "\n".join(lines)


def build_qa_user_prompt(
    question: str,
    evidence_bundle: dict[str, Any],
    *,
    conversation_history: list[dict[str, Any]] | None = None,
    formatted_evidence_text: str | None = None,
) -> str:
    """Serialize clinician question, compact same-patient chat context, and evidence."""
    history_block = ""
    if conversation_history:
        compact_turns = [
            f"{t.get('role', 'user')}: {str(t.get('content', ''))[:180]}"
            for t in conversation_history[-4:]
        ]
        history_block = (
            "Recent conversation turns for this SAME patient (follow-up context only; ground every fact in evidence below):\n"
            + "\n".join(compact_turns)
            + "\n\n"
        )

    evidence_block = (
        formatted_evidence_text
        if formatted_evidence_text
        else json.dumps(evidence_bundle, default=str, separators=(",", ":"))
    )

    return (
        f"{history_block}"
        f"DOCTOR QUESTION: {question}\n\n"
        "Answer in simple, natural, clinician-readable English using valid JSON grounded strictly in the patient records below. "
        "Do not mention any dataset name or technical database terms. "
        "Attach `[E#]` citations next to patient-specific claims and list only valid evidence IDs "
        "in `cited_references`:\n\n"
        f"{evidence_block}"
    )
