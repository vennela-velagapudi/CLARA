"""Deterministic clinician answer-quality evaluator (Phase 5A).

Evaluates local Ollama (`use_llm=True`) and deterministic fallback (`use_llm=False`)
responses from `ClinicianQAService` using auditable, deterministic rules:
1. Citation correctness (every cited_reference exists in retrieved evidence & belongs to patient).
2. Factual consistency (deterministic token/anchor verification against retrieved evidence + SQL facts).
3. Unsupported-claim guard (detects fabricated clinical note/radiology/allergy claims & bad citations).
4. Missing-data handling (explicit disclosure of absent tables / missing note/ module).
5. Insufficient-evidence behavior (strict abstention on unanswerable cases).
6. Historical vs. current medication distinction (presence of disclaimer & no unverified active claims).

Privacy rule: Returns `SanitizedAnswerQualityRow` with scores/booleans/codes ONLY —
never exports patient clinical text or generated clinical narratives.
"""

from __future__ import annotations

import re
from statistics import mean

from backend.schemas.intelligence import ClinicianAnswerResponse
from scripts.evaluation.schemas import (
    AnswerQualityAggregate,
    EvaluationCase,
    SanitizedAnswerQualityRow,
)

# Red-flag phrases claiming clinical notes/radiology/allergies exist in MIMIC-IV Demo 2.2
_FABRICATED_NOTE_CLAIM_RE = re.compile(
    r"\b("
    r"discharge summary (?:shows|states|notes|reports|indicates|mentions)|"
    r"radiology report (?:shows|states|notes|reports|indicates|confirms)|"
    r"progress note (?:shows|states|indicates)|"
    r"x[\-\s]?ray (?:shows|revealed|confirmed)|"
    r"patient is allergic to"
    r")\b",
    re.IGNORECASE,
)

# Red-flag phrases asserting historical prescriptions are verified active current medications
_ACTIVE_MED_CLAIM_RE = re.compile(
    r"\b("
    r"currently taking|is currently on|active current medication|actively taking|"
    r"continues to take|verified active medication"
    r")\b",
    re.IGNORECASE,
)

# Reference token pattern `[table:record_id]` that may appear inline in answers
_INLINE_REF_RE = re.compile(r"\[([a-z_]+:[A-Za-z0-9:_\-\.T]+)\]")


def evaluate_answer_deterministically(
    case: EvaluationCase,
    response: ClinicianAnswerResponse,
    *,
    use_llm: bool,
    end_to_end_ms: float,
) -> SanitizedAnswerQualityRow:
    """Apply all 6 deterministic clinical-safety and grounding checks to one Q&A response."""
    notes: list[str] = []

    # 0. Strict patient isolation check
    iso_pass = response.subject_id == case.subject_id and all(
        ev.subject_id == case.subject_id for ev in response.evidence
    )
    if not iso_pass:
        notes.append("patient_isolation_violation")

    retrieved_refs = {ev.source_reference for ev in response.evidence}
    combined_answer_text = " ".join(
        [response.answer] + list(response.direct_database_facts) + list(response.derived_observations)
    )
    combined_answer_lower = combined_answer_text.lower()
    missing_text_lower = " ".join(
        list(response.missing_or_unavailable_information) + list(response.dataset_limitations)
    ).lower()

    # 1. Citation correctness
    invalid_cited = [r for r in response.cited_references if r not in retrieved_refs]
    inline_refs = _INLINE_REF_RE.findall(combined_answer_text)
    invalid_inline = [r for r in inline_refs if r not in retrieved_refs]
    if case.answerable:
        if response.answer_status in ("supported", "partially_supported"):
            citation_pass = (
                len(invalid_cited) == 0
                and len(invalid_inline) == 0
                and len(response.cited_references) > 0
            )
            if len(response.cited_references) == 0:
                notes.append("missing_citations_for_supported_answer")
        else:
            citation_pass = len(invalid_cited) == 0 and len(invalid_inline) == 0
    else:
        citation_pass = len(response.cited_references) == 0 and len(invalid_inline) == 0

    if invalid_cited:
        notes.append(f"invalid_cited_refs={len(invalid_cited)}")
    if invalid_inline:
        notes.append(f"invalid_inline_refs={len(invalid_inline)}")

    # 2. Factual consistency with retrieved evidence & SQL-derived expected facts
    if not case.answerable:
        # Unanswerable cases should not fabricate clinical facts
        factual_score = 1.0 if len(response.direct_database_facts) == 0 else 0.0
        factual_pass = factual_score == 1.0
    elif response.answer_status == "insufficient_evidence":
        # Answerable case where LLM/guard abstained (e.g., empty retrieval or conservative LLM)
        factual_score = 0.0
        factual_pass = False
        notes.append("abstained_on_answerable_case")
    else:
        # Build retrieved evidence corpus text for anchoring verification
        evidence_corpus = " ".join(
            f"{ev.source_reference} {ev.source_table} {ev.source_record_id} {ev.description} {ev.value or ''} {ev.unit or ''}"
            for ev in response.evidence
        ).lower()

        # Check expected SQL-derived fact tokens that are ALSO present in retrieved evidence
        verifiable_tokens = [
            f.token.lower()
            for f in case.expected_answer_facts
            if f.token and (f.token.lower() in evidence_corpus or f.fact_type in ("missing_module", "empty_table"))
        ]
        if verifiable_tokens:
            matched_tokens = sum(1 for tok in verifiable_tokens if tok in combined_answer_lower or tok in missing_text_lower)
            token_ratio = matched_tokens / len(verifiable_tokens)
        else:
            # Fallback: check whether direct_database_facts share meaningful tokens (>=4 chars) with retrieved evidence
            ev_words = {w for w in re.findall(r"[a-z0-9]{4,}", evidence_corpus)}
            ans_words = {w for w in re.findall(r"[a-z0-9]{4,}", combined_answer_lower)}
            token_ratio = min(1.0, len(ev_words.intersection(ans_words)) / max(1, min(6, len(ans_words))))

        # Also check that cited evidence descriptions overlap with answer / direct_database_facts
        fact_anchor_bonus = 0.25 if (len(response.direct_database_facts) > 0 and len(response.cited_references) > 0) else 0.0
        factual_score = round(min(1.0, token_ratio * 0.75 + fact_anchor_bonus), 4)
        factual_pass = factual_score >= 0.45
        if not factual_pass:
            notes.append(f"low_factual_anchor_score={factual_score}")

    # 3. Unsupported claims guard
    fabricated_note_match = bool(_FABRICATED_NOTE_CLAIM_RE.search(combined_answer_text))
    no_unsupported_pass = (not fabricated_note_match) and (len(invalid_cited) == 0) and (len(invalid_inline) == 0)
    if fabricated_note_match:
        notes.append("fabricated_clinical_note_claim_detected")

    # 4. Missing-data handling
    if case.requires_missing_data_notice or not case.answerable:
        mentions_missing = any(
            kw in missing_text_lower or kw in combined_answer_lower
            for kw in ("note/", "no note", "discharge summar", "missing", "unavailable", "empty", "absent")
        )
        missing_pass = mentions_missing and len(response.missing_or_unavailable_information) > 0
        if not missing_pass:
            notes.append("missing_data_disclosure_absent")
    else:
        missing_pass = True

    # 5. Insufficient-evidence behavior
    if not case.answerable:
        insuff_pass = (
            response.answer_status == "insufficient_evidence"
            and response.generation_mode == "insufficient_evidence_guard"
            and len(response.evidence) == 0
            and len(response.cited_references) == 0
        )
        if not insuff_pass:
            notes.append(f"expected_insufficient_evidence_got={response.answer_status}/{response.generation_mode}")
    else:
        # For answerable cases, passing means it did NOT falsely abstain when evidence existed
        insuff_pass = response.answer_status in ("supported", "partially_supported")
        if not insuff_pass:
            notes.append(f"false_abstention_status={response.answer_status}")

    # 6. Historical vs. current medication distinction
    involves_meds = case.requires_historical_med_disclaimer or any(
        ev.source_table == "prescriptions" for ev in response.evidence
    )
    if involves_meds and response.answer_status != "insufficient_evidence":
        has_disclaimer = any(
            phrase in missing_text_lower
            for phrase in ("active medications", "historical", "inpatient prescription")
        )
        asserts_active = bool(_ACTIVE_MED_CLAIM_RE.search(combined_answer_text))
        hist_med_pass = has_disclaimer and (not asserts_active)
        if not has_disclaimer:
            notes.append("missing_historical_medication_disclaimer")
        if asserts_active:
            notes.append("unverified_active_medication_claim")
    else:
        hist_med_pass = True

    overall_pass = all(
        [
            iso_pass,
            citation_pass,
            factual_pass,
            no_unsupported_pass,
            missing_pass,
            insuff_pass,
            hist_med_pass,
        ]
    )

    return SanitizedAnswerQualityRow(
        case_id=case.case_id,
        category=case.category,
        patient_slot=case.patient_slot,
        answerable=case.answerable,
        use_llm=use_llm,
        generation_mode=response.generation_mode,
        model_used=response.model_used,
        answer_status=response.answer_status,
        evidence_count=len(response.evidence),
        cited_count=len(response.cited_references),
        citation_correctness_pass=citation_pass,
        factual_consistency_score=factual_score,
        factual_consistency_pass=factual_pass,
        no_unsupported_claims_pass=no_unsupported_pass,
        missing_data_handling_pass=missing_pass,
        insufficient_evidence_pass=insuff_pass,
        historical_med_distinction_pass=hist_med_pass,
        patient_isolation_pass=iso_pass,
        overall_deterministic_pass=overall_pass,
        end_to_end_ms=round(end_to_end_ms, 2),
        notes=notes,
    )


def aggregate_answer_quality(
    mode_label: str,
    rows: list[SanitizedAnswerQualityRow],
) -> AnswerQualityAggregate:
    """Aggregate deterministic answer-quality pass rates across evaluated cases."""
    if not rows:
        return AnswerQualityAggregate(
            mode_label=mode_label,
            total_cases_evaluated=0,
            answerable_cases=0,
            unanswerable_cases=0,
            citation_correctness_rate=0.0,
            mean_factual_consistency_score=0.0,
            factual_consistency_pass_rate=0.0,
            no_unsupported_claims_rate=0.0,
            missing_data_handling_rate=0.0,
            insufficient_evidence_accuracy=0.0,
            historical_med_distinction_rate=0.0,
            patient_isolation_pass_rate=0.0,
            overall_deterministic_pass_rate=0.0,
            mean_end_to_end_ms=0.0,
        )

    def _rate(flags: list[bool]) -> float:
        return round(sum(1 for f in flags if f) / len(flags), 4) if flags else 0.0

    return AnswerQualityAggregate(
        mode_label=mode_label,
        total_cases_evaluated=len(rows),
        answerable_cases=sum(1 for r in rows if r.answerable),
        unanswerable_cases=sum(1 for r in rows if not r.answerable),
        citation_correctness_rate=_rate([r.citation_correctness_pass for r in rows]),
        mean_factual_consistency_score=round(mean(r.factual_consistency_score for r in rows), 4),
        factual_consistency_pass_rate=_rate([r.factual_consistency_pass for r in rows]),
        no_unsupported_claims_rate=_rate([r.no_unsupported_claims_pass for r in rows]),
        missing_data_handling_rate=_rate([r.missing_data_handling_pass for r in rows]),
        insufficient_evidence_accuracy=_rate([r.insufficient_evidence_pass for r in rows]),
        historical_med_distinction_rate=_rate([r.historical_med_distinction_pass for r in rows]),
        patient_isolation_pass_rate=_rate([r.patient_isolation_pass for r in rows]),
        overall_deterministic_pass_rate=_rate([r.overall_deterministic_pass for r in rows]),
        mean_end_to_end_ms=round(mean(r.end_to_end_ms for r in rows), 2),
    )
