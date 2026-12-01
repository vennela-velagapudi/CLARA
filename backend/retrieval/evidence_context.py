"""Reusable evidence context builder for grounded local Ollama synthesis (Phase 4C).

Responsibilities:
- Strictly enforces single-patient identity (`item.subject_id == subject_id`) on every item.
- Deduplicates evidence by `(source_table, source_record_id)`.
- Prioritizes high-ranked hybrid/SQL/vector items while respecting max item & character budgets.
- Clearly marks historical medication disclaimers and missing-data / dataset limitations.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from backend.schemas.retrieval import RankedEvidenceItem
from backend.services.handoff_service import (
    DATASET_LIMITATIONS,
    HISTORICAL_MEDICATION_DISCLAIMER,
)


@dataclass(frozen=True)
class BuiltEvidenceContext:
    """Bounded, verified patient-scoped context ready for local Ollama prompt serialization."""

    evidence_bundle: dict[str, Any]
    selected_evidence: list[RankedEvidenceItem]
    direct_database_facts: list[str]
    derived_observations: list[str]
    missing_or_unavailable_information: list[str]
    context_truncated: bool = False
    serialized_chars: int = 0
    dataset_limitations: list[str] = field(default_factory=lambda: list(DATASET_LIMITATIONS))


def build_evidence_context(
    *,
    subject_id: int,
    hadm_id_filter: int | None,
    fused_evidence: list[RankedEvidenceItem],
    direct_database_facts: list[str],
    derived_observations: list[str],
    missing_or_unavailable_information: list[str],
    structured_sections: dict[str, Any] | None = None,
    max_items: int = 24,
    max_context_chars: int = 10000,
) -> BuiltEvidenceContext:
    """Construct a bounded, patient-verified context bundle for local Ollama."""
    seen_keys: set[tuple[str, str]] = set()
    verified_items: list[RankedEvidenceItem] = []

    for item in fused_evidence:
        if item.subject_id != subject_id:
            raise ValueError(
                "Cross-patient evidence detected in context builder: "
                f"expected subject_id={subject_id}, found {item.subject_id}."
            )
        key = (item.source_table, item.source_record_id)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        verified_items.append(item)

    # Deduplicate missing notices and attach historical medication disclaimer if prescriptions present
    missing_notes: list[str] = []
    for note in missing_or_unavailable_information:
        if note not in missing_notes:
            missing_notes.append(note)

    has_prescriptions = any(it.source_table == "prescriptions" for it in verified_items)
    if has_prescriptions and HISTORICAL_MEDICATION_DISCLAIMER not in missing_notes:
        missing_notes.append(HISTORICAL_MEDICATION_DISCLAIMER)

    # Select items within max_items and max_context_chars budget
    truncated = len(verified_items) > max_items
    candidate_items = verified_items[:max_items]

    base_bundle: dict[str, Any] = {
        "patient_scope": {
            "subject_id": subject_id,
            "hadm_id_filter": hadm_id_filter,
            "notes_module_available": False,
        },
        "missing_or_unavailable_information": missing_notes,
        "derived_observations": list(derived_observations[:8]),
        "ranked_evidence": [],
    }
    if has_prescriptions:
        base_bundle["historical_medication_disclaimer"] = HISTORICAL_MEDICATION_DISCLAIMER

    # Include compact structured domain summary counts/metadata if provided
    if structured_sections:
        compact_sections: dict[str, Any] = {}
        for k, v in structured_sections.items():
            if k in ("demographics", "record_coverage_and_missing_data", "derived_lab_trends"):
                compact_sections[k] = v
        if compact_sections:
            base_bundle["structured_summary"] = compact_sections

    selected: list[RankedEvidenceItem] = []
    ranked_payload: list[dict[str, Any]] = []
    for item in candidate_items:
        entry: dict[str, Any] = {
            "source_reference": item.source_reference,
            "source_table": item.source_table,
            "source_record_id": item.source_record_id,
            "hadm_id": item.hadm_id,
            "event_time": item.event_time,
            "retrieval_method": item.retrieval_method,
            "fused_score": round(item.fused_score, 4),
            "description": item.description[:320],
        }
        if item.value is not None:
            entry["value"] = item.value
        if item.unit is not None:
            entry["unit"] = item.unit
        if item.cosine_similarity is not None:
            entry["cosine_similarity"] = round(item.cosine_similarity, 4)

        ranked_payload.append(entry)
        base_bundle["ranked_evidence"] = ranked_payload
        serialized = json.dumps(base_bundle, default=str, separators=(",", ":"))
        if len(serialized) > max_context_chars and selected:
            ranked_payload.pop()
            base_bundle["ranked_evidence"] = ranked_payload
            truncated = True
            break
        selected.append(item)

    final_serialized = json.dumps(base_bundle, default=str, separators=(",", ":"))
    return BuiltEvidenceContext(
        evidence_bundle=base_bundle,
        selected_evidence=selected,
        direct_database_facts=list(direct_database_facts[:12]),
        derived_observations=list(derived_observations[:8]),
        missing_or_unavailable_information=missing_notes,
        context_truncated=truncated,
        serialized_chars=len(final_serialized),
        dataset_limitations=list(DATASET_LIMITATIONS),
    )
