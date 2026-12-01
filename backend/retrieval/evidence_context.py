"""Reusable evidence context builder for grounded local Ollama synthesis (Phases 4C & 5B).

Responsibilities:
- Strictly enforces single-patient identity (`item.subject_id == subject_id`) on every item.
- Deduplicates evidence by `(source_table, source_record_id)`.
- Assigns deterministic stable short IDs (`E1`, `E2`, ...) mapped 1-to-1 to exact `source_reference`.
- Prioritizes high-ranked hybrid/SQL/vector items while respecting max item & character budgets.
- Filters `direct_database_facts` strictly to facts whose references survived truncation (eliminating
  post-truncation dangling inline references).
- Formats a compact, clinically explicit evidence block distinguishing EXACT_SQL vs
  HYBRID_SQL_AND_VECTOR vs SEMANTIC_VECTOR origins, explicit NULL/MISSING values, exact SQL
  domain counts, historical medication disclaimers, and MIMIC-IV Demo 2.2 limitations.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from backend.schemas.retrieval import RankedEvidenceItem
from backend.services.handoff_service import (
    DATASET_LIMITATIONS,
    HISTORICAL_MEDICATION_DISCLAIMER,
)

_INLINE_REF_RE = re.compile(r"\[([a-z_]+:[A-Za-z0-9:_\-\.T]+)\]")


@dataclass(frozen=True)
class BuiltEvidenceContext:
    """Bounded, verified patient-scoped context ready for local Ollama prompt serialization."""

    evidence_bundle: dict[str, Any]
    selected_evidence: list[RankedEvidenceItem]
    direct_database_facts: list[str]
    derived_observations: list[str]
    missing_or_unavailable_information: list[str]
    evidence_id_to_ref: dict[str, str] = field(default_factory=dict)
    formatted_evidence_text: str = ""
    context_truncated: bool = False
    serialized_chars: int = 0
    dataset_limitations: list[str] = field(default_factory=lambda: list(DATASET_LIMITATIONS))


def _format_origin_label(item: RankedEvidenceItem) -> str:
    if item.retrieval_method == "hybrid":
        sim_txt = f",sim={item.cosine_similarity:.2f}" if item.cosine_similarity is not None else ""
        return f"HYBRID_SQL_AND_VECTOR(exact_sql_verified{sim_txt})"
    if item.retrieval_method == "sql":
        return "EXACT_SQL"
    sim_txt = f"(sim={item.cosine_similarity:.2f})" if item.cosine_similarity is not None else ""
    return f"SEMANTIC_VECTOR{sim_txt}"


def _build_formatted_evidence_text(
    *,
    subject_id: int,
    hadm_id_filter: int | None,
    selected: list[RankedEvidenceItem],
    evidence_ids: list[str],
    truncated: bool,
    total_available: int,
    has_prescriptions: bool,
    derived_observations: list[str],
    missing_notes: list[str],
    structured_sections: dict[str, Any] | None,
) -> str:
    """Render a compact, token-efficient, explicitly structured clinical evidence block."""
    lines: list[str] = [
        f"PATIENT SCOPE: subject_id={subject_id} | hadm_id_filter={hadm_id_filter if hadm_id_filter is not None else 'ALL'} | "
        f"shown_evidence={len(selected)}/{total_available} (truncated={'yes' if truncated else 'no'})",
        "DATASET SCOPE: MIMIC-IV Clinical Database Demo 2.2 (structured hosp/ and icu/ tables only; NO clinical note/ module).",
    ]

    if structured_sections:
        domain_counts = structured_sections.get("patient_domain_counts")
        if isinstance(domain_counts, dict) and domain_counts:
            non_zero = [f"{k}={v}" for k, v in domain_counts.items() if v > 0]
            zero_tbls = [k for k, v in domain_counts.items() if v == 0]
            lines.append(
                "EXACT SQL PATIENT RECORD COUNTS: "
                + (", ".join(non_zero) if non_zero else "none")
                + (f" | ZERO_ROW_TABLES: {', '.join(zero_tbls)}" if zero_tbls else " | ZERO_ROW_TABLES: none")
            )
        demo = structured_sections.get("demographics")
        if isinstance(demo, dict):
            lines.append(
                f"DEMOGRAPHICS (EXACT SQL): gender={demo.get('gender')}, anchor_age={demo.get('anchor_age')}, "
                f"anchor_year_group={demo.get('anchor_year_group')}, dod={demo.get('dod') or 'NULL'} [{demo.get('source_reference')}]"
            )
        cov = structured_sections.get("record_coverage_and_missing_data")
        if isinstance(cov, dict):
            z = cov.get("zero_record_domains") or []
            lines.append(
                f"COVERAGE AUDIT (EXACT SQL): notes_module_available=False, dod_recorded={cov.get('dod_recorded')}, "
                f"empty_tables={', '.join(z) if z else 'none'} [{cov.get('source_reference')}]"
            )

    if has_prescriptions:
        lines.append(f"HISTORICAL MEDICATION RULE: {HISTORICAL_MEDICATION_DISCLAIMER}")

    if derived_observations:
        lines.append("DERIVED OBSERVATIONS (SQL-COMPUTED):")
        for obs in derived_observations[:6]:
            lines.append(f"- {obs}")

    lines.append("RETRIEVED EVIDENCE (ranked by authority; cite exact source_reference or [E#]):")
    for eid, item in zip(evidence_ids, selected, strict=True):
        hadm_txt = str(item.hadm_id) if item.hadm_id is not None else "NULL"
        time_txt = item.event_time if item.event_time else "MISSING"
        origin_txt = _format_origin_label(item)
        val_part = ""
        if item.value is not None or item.unit is not None:
            val_txt = item.value if item.value is not None else "NULL"
            unit_txt = f" {item.unit}" if item.unit else ""
            val_part = f" | value={val_txt}{unit_txt}"
        elif item.source_table == "labevents":
            val_part = " | value=NULL"
        desc = item.description[:320].replace("\n", " ").strip()
        lines.append(
            f"[{eid}] ref={item.source_reference} | origin={origin_txt} | table={item.source_table} | "
            f"record_id={item.source_record_id} | hadm_id={hadm_txt} | time={time_txt} | {desc}{val_part}"
        )

    if missing_notes:
        lines.append("KNOWN DATA GAPS / DISCLAIMERS (for missing_or_unavailable_information):")
        for note in missing_notes[:6]:
            lines.append(f"- {note}")

    return "\n".join(lines)


def _filter_facts_to_selected_evidence(
    direct_database_facts: list[str],
    selected_evidence: list[RankedEvidenceItem],
    *,
    max_facts: int = 12,
) -> list[str]:
    """Keep only direct_database_facts whose inline [source_reference] survived truncation."""
    selected_refs = {ev.source_reference for ev in selected_evidence}
    filtered: list[str] = []
    seen: set[str] = set()
    for fact in direct_database_facts:
        refs = _INLINE_REF_RE.findall(fact)
        if refs and not all(r in selected_refs for r in refs):
            continue
        if fact not in seen:
            seen.add(fact)
            filtered.append(fact)
        if len(filtered) >= max_facts:
            break

    # If filtering dropped all pre-built facts (e.g., semantic vector hits), synthesize strictly from selected_evidence
    if not filtered:
        for ev in selected_evidence[:max_facts]:
            val_txt = f" (value={ev.value} {ev.unit or ''})".strip() if ev.value is not None else ""
            line = f"{ev.description}{val_txt} [{ev.source_reference}]"
            if line not in seen:
                seen.add(line)
                filtered.append(line)

    return filtered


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
            if k in (
                "demographics",
                "record_coverage_and_missing_data",
                "derived_lab_trends",
                "patient_domain_counts",
            ):
                compact_sections[k] = v
        if compact_sections:
            base_bundle["structured_summary"] = compact_sections

    selected: list[RankedEvidenceItem] = []
    evidence_ids: list[str] = []
    evidence_id_to_ref: dict[str, str] = {}
    ranked_payload: list[dict[str, Any]] = []

    for idx, item in enumerate(candidate_items, start=1):
        eid = f"E{idx}"
        entry: dict[str, Any] = {
            "evidence_id": eid,
            "source_reference": item.source_reference,
            "source_table": item.source_table,
            "source_record_id": item.source_record_id,
            "hadm_id": item.hadm_id,
            "event_time": item.event_time or "MISSING",
            "retrieval_origin": _format_origin_label(item),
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
        evidence_ids.append(eid)
        evidence_id_to_ref[eid] = item.source_reference

    final_serialized = json.dumps(base_bundle, default=str, separators=(",", ":"))
    filtered_facts = _filter_facts_to_selected_evidence(
        direct_database_facts,
        selected,
        max_facts=12,
    )
    formatted_text = _build_formatted_evidence_text(
        subject_id=subject_id,
        hadm_id_filter=hadm_id_filter,
        selected=selected,
        evidence_ids=evidence_ids,
        truncated=truncated,
        total_available=len(verified_items),
        has_prescriptions=has_prescriptions,
        derived_observations=derived_observations,
        missing_notes=missing_notes,
        structured_sections=structured_sections,
    )

    return BuiltEvidenceContext(
        evidence_bundle=base_bundle,
        selected_evidence=selected,
        direct_database_facts=filtered_facts,
        derived_observations=list(derived_observations[:8]),
        missing_or_unavailable_information=missing_notes,
        evidence_id_to_ref=evidence_id_to_ref,
        formatted_evidence_text=formatted_text,
        context_truncated=truncated,
        serialized_chars=len(final_serialized),
        dataset_limitations=list(DATASET_LIMITATIONS),
    )
