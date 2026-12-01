"""Deterministic clinical query understanding and retrieval-mode router (Phase 4C).

Classifies clinician questions into explicit intents and decides between:
- `sql`: exact numeric, count, date, demographic, or missing-data coverage queries where
  semantic retrieval adds no value.
- `hybrid`: longitudinal, diagnosis/medication, lab trend, timeline, broad summary, or
  semantic clinical-context queries where exact SQL facts + pgvector semantic matching complement each other.
- `none`: unsupported questions asking exclusively for unavailable clinical notes/radiology/allergies
  or completely non-clinical out-of-scope queries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from backend.schemas.retrieval import ExecutedRetrievalMode, QueryIntent

# Unsupported / absent data patterns in MIMIC-IV Demo 2.2 (no note/ module, no allergy/social tables)
UNSUPPORTED_NOTE_PATTERNS = re.compile(
    r"\b("
    r"discharge summar(?:y|ies)|radiology(?:\s+reports?)?|x[\-\s]?ray(?:\s+reports?)?|"
    r"ct scan(?:\s+reports?)?|mri(?:\s+reports?)?|ultrasound report|"
    r"clinical notes?|progress notes?|nursing notes?|physician notes?|consult notes?|"
    r"(?:drug|medication|med|food|penicillin|antibiotic|latex|contrast|environmental)\s+allerg(?:y|ies)|"
    r"(?:drug|medication)\s+intolerances?|adverse drug reactions?|allerg(?:y|ies)|"
    r"family history|social history|smoking history|alcohol history|substance use history|"
    r"physical exam(?:ination)?|chief complaint|history of present illness|hpi"
    r")\b",
    re.IGNORECASE,
)

DOMAIN_PATTERNS: dict[str, re.Pattern[str]] = {
    "admissions": re.compile(
        r"\b(admission|admissions|admitted|hospitalization|hospitalizations|hospital\s+stays?|encounter|encounters|discharge|discharged|readmission|visit|visits)\b",
        re.IGNORECASE,
    ),
    "diagnoses": re.compile(
        r"\b(diagnos(?:is|es|ed)|icd|condition|conditions|disease|diseases|problem list|drg|comorbidit(?:y|ies))\b",
        re.IGNORECASE,
    ),
    "medications": re.compile(
        r"\b(medication|medications|meds|drug|drugs|prescription|prescriptions|prescribed|antibiotic|antibiotics|therapy|ndc|gsn|dose|dosing)\b",
        re.IGNORECASE,
    ),
    "labs": re.compile(
        r"\b(lab|labs|laboratory|laboratories|blood test|creatinine|hemoglobin|glucose|potassium|sodium|wbc|platelet|troponin|lactate|abnormal|trend|trends|changed over time|results)\b",
        re.IGNORECASE,
    ),
    "procedures": re.compile(
        r"\b(procedure|procedures|surgery|surgeries|operation|intubation|ventilation|dialysis|catheter|line)\b",
        re.IGNORECASE,
    ),
    "icu_stays": re.compile(
        r"\b(icu|intensive care|critical care|micu|sicu|ccu|cvicu|length of stay|los)\b",
        re.IGNORECASE,
    ),
    "transfers_services": re.compile(
        r"\b(transfer|transfers|ward|care unit|careunit|service|services|team|department|handoff|handled)\b",
        re.IGNORECASE,
    ),
    "microbiology": re.compile(
        r"\b(microbiology|culture|cultures|organism|bacteria|infection|susceptibility|sensitivity|blood culture|urine culture)\b",
        re.IGNORECASE,
    ),
    "demographics": re.compile(
        r"\b(age|gender|sex|demographics|overview|who is|mortality|death|dod|alive)\b",
        re.IGNORECASE,
    ),
    "missing_data": re.compile(
        r"\b(missing|unavailable|absent|gaps?|lacking|incomplete|not recorded|not available)\b",
        re.IGNORECASE,
    ),
    "timeline": re.compile(
        r"\b(timeline|chronolog(?:y|ical)|sequence of events|hospital course)\b",
        re.IGNORECASE,
    ),
    "full_handoff": re.compile(
        r"\b(summarize|summary|handoff|handover|new doctor|full history|medical history|longitudinal|overview of)\b",
        re.IGNORECASE,
    ),
}

# Semantic clinical concepts that may not use literal table names (e.g., "renal issues", "cardiac history")
SEMANTIC_CLINICAL_PATTERNS = re.compile(
    r"\b("
    r"renal|kidney|cardiac|heart|pulmonary|lung|respiratory|hepatic|liver|neurolog(?:y|ic|ical)|"
    r"sepsis|septic|anemia|diabetes|diabetic|hypertension|stroke|bleed|bleeding|hemorrhage|"
    r"clot|thrombosis|embolism|anticoagula\w+|steroid|insulin|pain|fever|pneumonia|edema|"
    r"electrolyte|acidosis|hypotension|arrhythmia|atrial fibrillation|copd|asthma|cancer|tumor|"
    r"fracture|wound|ulcer|chest|abdom\w+|urinary|blood pressure|oxygen|failure|syndrome|"
    r"treated|treatment|clinical|patient|history|issues?|problems?|concerns?|findings?|status"
    r")\b",
    re.IGNORECASE,
)

# Exact numeric / count / date-specific / demographic queries where SQL alone is authoritative
EXACT_FACTUAL_PATTERNS = re.compile(
    r"\b("
    r"how many|count of|number of|total number|what is the patient'?s (age|gender|sex|dod|date of death)|"
    r"date of death|anchor age|hadm_id\s*\d+|stay_id\s*\d+|when was .* (admitted|discharged)|"
    r"exact date|how long was"
    r")\b",
    re.IGNORECASE,
)

FOLLOWUP_PATTERNS = re.compile(
    r"\b("
    r"previous|earlier|prior|that|those|it|them|first|second|third|last|"
    r"more details?|tell me more|elaborate|what about|how about|and what|any other"
    r")\b",
    re.IGNORECASE,
)

FULL_HANDOFF_DOMAINS: list[str] = [
    "demographics",
    "admissions",
    "diagnoses",
    "medications",
    "labs",
    "procedures",
    "icu_stays",
    "transfers_services",
]


@dataclass(frozen=True)
class QueryRouteDecision:
    """Structured routing outcome driving SQL, vector, or hybrid retrieval."""

    query_intent: QueryIntent
    recommended_mode: ExecutedRetrievalMode
    routed_domains: list[str] = field(default_factory=list)
    asks_unsupported_notes: bool = False
    followup_context_used: bool = False
    vector_source_tables: list[str] | None = None


_DOMAIN_TO_VECTOR_TABLES: dict[str, list[str]] = {
    "admissions": ["admissions"],
    "diagnoses": ["diagnoses_icd", "drgcodes"],
    "medications": ["prescriptions"],
    "labs": ["labevents"],
    "procedures": ["procedures_icd", "icu_procedureevents"],
    "icu_stays": ["icustays", "icu_procedureevents"],
    "transfers_services": ["services", "admissions"],
    "microbiology": ["microbiologyevents"],
    "timeline": ["admissions", "icustays", "procedures_icd", "icu_procedureevents", "services", "microbiologyevents"],
}


def route_clinical_query(
    question: str,
    *,
    conversation_history: list[dict[str, Any]] | None = None,
) -> QueryRouteDecision:
    """Deterministically analyze clinician query intent, domains, and optimal retrieval mode."""
    asks_unsupported = bool(UNSUPPORTED_NOTE_PATTERNS.search(question))
    routing_text = UNSUPPORTED_NOTE_PATTERNS.sub(" ", question) if asks_unsupported else question
    if asks_unsupported:
        # Strip framing prepositions like "from this admission" / "during the visit" and verb
        # "summarize" when they merely modify the unavailable clinical note/radiology document.
        routing_text = re.sub(
            r"\b(?:from|during|for|of|in)\s+(?:this|the|that|last|recent)?\s*(?:hospital\s+)?(?:admission|visit|encounter)\b",
            " ",
            routing_text,
            flags=re.IGNORECASE,
        )
        routing_text = re.sub(r"\bsummariz(?:e|ing)\b", " ", routing_text, flags=re.IGNORECASE)

    matched: list[str] = [
        domain for domain, pattern in DOMAIN_PATTERNS.items() if pattern.search(routing_text)
    ]

    # Same-patient follow-up domain inheritance (NEVER overrides unsupported-note guard).
    followup_used = False
    if not asks_unsupported and conversation_history:
        prior_domains: list[str] = []
        for turn in reversed(conversation_history):
            if turn.get("role") == "assistant" and turn.get("routed_domains"):
                prior_domains = [
                    str(d)
                    for d in turn["routed_domains"]
                    if str(d) in DOMAIN_PATTERNS and str(d) != "full_handoff"
                ]
                if prior_domains:
                    break
        if prior_domains and (not matched or bool(FOLLOWUP_PATTERNS.search(question))):
            for d in prior_domains:
                if d not in matched:
                    matched.append(d)
            followup_used = True

    # 1. Unsupported notes / radiology / allergies exclusively
    if asks_unsupported and not matched:
        return QueryRouteDecision(
            query_intent="unsupported_clinical_notes",
            recommended_mode="none",
            routed_domains=[],
            asks_unsupported_notes=True,
            followup_context_used=False,
        )

    # 2. Broad summary / full handoff
    if "full_handoff" in matched:
        domains = list(FULL_HANDOFF_DOMAINS)
        if "timeline" in matched:
            domains.append("timeline")
        return QueryRouteDecision(
            query_intent="broad_summary",
            recommended_mode="hybrid",
            routed_domains=domains,
            asks_unsupported_notes=asks_unsupported,
            followup_context_used=followup_used,
            vector_source_tables=None,
        )

    # 3. Explicit missing-data coverage audit -> SQL authoritative
    if matched == ["missing_data"]:
        return QueryRouteDecision(
            query_intent="missing_data",
            recommended_mode="sql",
            routed_domains=["missing_data"],
            asks_unsupported_notes=asks_unsupported,
            followup_context_used=followup_used,
        )

    # 4. Exact factual count / date / demographic queries -> SQL-only (semantic search adds no value)
    if matched and bool(EXACT_FACTUAL_PATTERNS.search(routing_text)) and set(matched).issubset(
        {"demographics", "admissions", "icu_stays", "missing_data"}
    ):
        return QueryRouteDecision(
            query_intent="exact_factual",
            recommended_mode="sql",
            routed_domains=matched,
            asks_unsupported_notes=asks_unsupported,
            followup_context_used=followup_used,
        )

    if matched == ["demographics"]:
        return QueryRouteDecision(
            query_intent="exact_factual",
            recommended_mode="sql",
            routed_domains=["demographics"],
            asks_unsupported_notes=asks_unsupported,
            followup_context_used=followup_used,
        )

    # 5. Structured domains matched -> choose specific clinical intent + hybrid retrieval
    if matched:
        vec_tables_set: set[str] = set()
        for d in matched:
            vec_tables_set.update(_DOMAIN_TO_VECTOR_TABLES.get(d, []))
        vec_tables = sorted(vec_tables_set) if vec_tables_set else None

        if "timeline" in matched:
            intent: QueryIntent = "timeline"
            # Ensure admissions/transfers/procedures also accompany timeline
            for extra in ("admissions", "icu_stays", "transfers_services"):
                if extra not in matched:
                    matched.append(extra)
        elif "labs" in matched and len(matched) == 1:
            intent = "lab_trend"
        elif any(d in matched for d in ("diagnoses", "medications")):
            intent = "diagnosis_medication"
        else:
            intent = "historical_longitudinal"

        return QueryRouteDecision(
            query_intent=intent,
            recommended_mode="hybrid",
            routed_domains=matched,
            asks_unsupported_notes=asks_unsupported,
            followup_context_used=followup_used,
            vector_source_tables=vec_tables,
        )

    # 6. No narrow keyword domain matched, but recognizable clinical/semantic context -> vector-led hybrid
    # Keep SQL domains empty so if semantic search finds zero matches above threshold, CLARA honestly
    # returns insufficient_evidence rather than answering with unrelated demographics.
    if not asks_unsupported and bool(SEMANTIC_CLINICAL_PATTERNS.search(routing_text)):
        return QueryRouteDecision(
            query_intent="semantic_clinical_context",
            recommended_mode="hybrid",
            routed_domains=[],
            asks_unsupported_notes=False,
            followup_context_used=followup_used,
            vector_source_tables=None,  # Search across all 10 embedded tables for this patient
        )

    # 7. Completely out-of-scope / non-clinical query -> insufficient evidence guard
    return QueryRouteDecision(
        query_intent="out_of_scope",
        recommended_mode="none",
        routed_domains=[],
        asks_unsupported_notes=asks_unsupported,
        followup_context_used=followup_used,
    )
