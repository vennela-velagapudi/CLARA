"""Grounded prompt templates for longitudinal clinical summaries.

Safety rules enforced by this prompt:
- Strictly single-patient scope (only facts present in the supplied patient records).
- Zero hallucination: never invent diagnoses, labs, medications, dates, or notes.
- Write in simple, natural English without mentioning any dataset or database jargon.
- Return structured JSON matching `StructuredClinicalSummary`.
"""

from __future__ import annotations

import json
from typing import Any

SUMMARY_SYSTEM_PROMPT = """You are CLARA, a clinical assistant preparing a longitudinal summary for ONE patient.

RULES:
1. Use ONLY clinical facts explicitly present in the patient records provided below.
2. Write in simple, clear, natural English with short sentences. Never mention any dataset name, database terms, SQL, or technical schema names.
3. Never invent diagnoses, medications, laboratory values, procedures, dates, or clinical notes.
4. Always describe prescriptions as past hospital medication orders—never confirmed current medications.
5. Omit unavailable sections cleanly (leave lists empty rather than listing missing data).
6. For `source_references`, include ONLY exact reference strings provided in the input records.
7. Respond with valid JSON matching the required schema and nothing else."""


def build_summary_user_prompt(evidence_bundle: dict[str, Any]) -> str:
    """Serialize bounded, verified single-patient clinical evidence for local Ollama synthesis."""
    serialized = json.dumps(evidence_bundle, indent=2, default=str)
    return (
        "Generate a simple, human-readable longitudinal clinical summary strictly grounded in "
        "the single-patient records below. Preserve exact clinical values and dates, "
        "and cite only exact `source_reference` values present in the records.\n\n"
        f"PATIENT RECORDS:\n{serialized}"
    )
