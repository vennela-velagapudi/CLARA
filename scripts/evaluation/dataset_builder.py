"""Reproducible SQL-derived evaluation dataset builder for CLARA Phase 5A.

Design rules:
- Selects a deterministic cohort from the local MIMIC-IV Demo 2.2 PostgreSQL database
  (`clara_db`) using ordered structural SQL queries (zero randomness).
- Generates 33 synthetic clinician evaluation questions covering all 11 required categories
  (3 cases per category).
- Derives ALL ground-truth record IDs `(source_table, source_record_id)` and expected
  structural answer facts strictly from SQL queries — NEVER fabricates clinical facts.
- Saves the full local dataset only to gitignored `data/evaluation/eval_dataset.json`.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from backend.db.models import (
    Admission,
    ClinicalEmbedding,
    DIcdDiagnosis,
    DLabItem,
    DiagnosisIcd,
    IcuProcedureEvent,
    IcuStay,
    LabEvent,
    MicrobiologyEvent,
    Patient,
    Prescription,
    ProcedureIcd,
    Service,
    Transfer,
)
from backend.retrieval.clinical_repository import ClinicalRepository
from backend.retrieval.lab_repository import LabTrendRepository
from scripts.evaluation.schemas import (
    EvaluationCase,
    ExpectedAnswerFact,
    GroundTruthRecord,
)

# Deterministic clinical concept lexicons for `semantic_clinical_concepts` cases.
# Questions are purely synthetic; SQL dynamically resolves every real matching record for the patient.
SEMANTIC_CONCEPTS: list[tuple[str, str, list[str]]] = [
    (
        "renal",
        "Does this patient have kidney or renal failure history?",
        ["kidney", "renal", "nephr", "creatinine", "urea", "dialysis"],
    ),
    (
        "cardiac",
        "Does this patient have cardiac or heart disease concerns?",
        ["heart", "cardiac", "myocard", "atrial", "coronary", "hypertens", "troponin", "bnp"],
    ),
    (
        "respiratory",
        "Are there pulmonary or respiratory complications in this patient's history?",
        ["pneumon", "respirat", "pulmon", "lung", "asthma", "copd", "bronch", "oxygen", "ventilat"],
    ),
]


def _select_deterministic_cohort(session: Session) -> tuple[list[int], list[int]]:
    """Return deterministic lists of (rich_patients_all_10_tables, partial_patients_missing_table)."""
    rich_rows = session.execute(
        text(
            """
            SELECT subject_id
            FROM clinical_embeddings
            GROUP BY subject_id
            HAVING COUNT(DISTINCT source_table) = 10
            ORDER BY COUNT(*) DESC, subject_id ASC
            LIMIT 6
            """
        )
    ).scalars().all()

    partial_rows = session.execute(
        text(
            """
            SELECT subject_id
            FROM clinical_embeddings
            GROUP BY subject_id
            HAVING COUNT(DISTINCT source_table) < 10
            ORDER BY COUNT(DISTINCT source_table) ASC, subject_id ASC
            LIMIT 3
            """
        )
    ).scalars().all()

    return [int(x) for x in rich_rows], [int(x) for x in partial_rows]


def _find_patient_for_concept(
    session: Session,
    candidate_subjects: list[int],
    keywords: list[str],
) -> tuple[int, list[GroundTruthRecord], list[ExpectedAnswerFact]]:
    """Find the first deterministic patient in `candidate_subjects` with SQL-verified concept records."""
    # Check across all patients if none in candidate_subjects match
    all_candidates = list(candidate_subjects)
    extra = session.execute(select(Patient.subject_id).order_by(Patient.subject_id.asc()).limit(30)).scalars().all()
    for sid in extra:
        if int(sid) not in all_candidates:
            all_candidates.append(int(sid))

    for sid in all_candidates:
        gt_records: list[GroundTruthRecord] = []
        facts: list[ExpectedAnswerFact] = []
        seen: set[tuple[str, str]] = set()

        # 1. Matching diagnoses_icd
        dx_rows = session.execute(
            select(DiagnosisIcd.hadm_id, DiagnosisIcd.seq_num, DiagnosisIcd.icd_code, DIcdDiagnosis.long_title)
            .join(
                DIcdDiagnosis,
                (DiagnosisIcd.icd_code == DIcdDiagnosis.icd_code)
                & (DiagnosisIcd.icd_version == DIcdDiagnosis.icd_version),
            )
            .where(DiagnosisIcd.subject_id == sid)
            .order_by(DiagnosisIcd.hadm_id.desc(), DiagnosisIcd.seq_num.asc())
        ).all()
        for hadm_id, seq_num, icd_code, long_title in dx_rows:
            title_low = (long_title or "").lower()
            if any(kw in title_low for kw in keywords):
                rec_id = f"{hadm_id}:{seq_num}"
                if ("diagnoses_icd", rec_id) not in seen:
                    seen.add(("diagnoses_icd", rec_id))
                    gt_records.append(GroundTruthRecord(source_table="diagnoses_icd", source_record_id=rec_id))
                    if len(facts) < 4:
                        facts.append(
                            ExpectedAnswerFact(
                                fact_type="icd_code",
                                token=str(icd_code),
                                source_table="diagnoses_icd",
                            )
                        )

        # 2. Matching labevents longitudinal summaries (matching Phase 4B `subject_id:itemid`)
        lab_items = session.execute(
            select(LabEvent.itemid, DLabItem.label)
            .join(DLabItem, LabEvent.itemid == DLabItem.itemid)
            .where(LabEvent.subject_id == sid)
            .distinct()
        ).all()
        for itemid, label in lab_items:
            lbl_low = (label or "").lower()
            if any(kw in lbl_low for kw in keywords):
                rec_id = f"{sid}:{itemid}"
                if ("labevents", rec_id) not in seen:
                    seen.add(("labevents", rec_id))
                    gt_records.append(GroundTruthRecord(source_table="labevents", source_record_id=rec_id))
                    if len(facts) < 5:
                        facts.append(
                            ExpectedAnswerFact(
                                fact_type="lab_label",
                                token=str(label),
                                source_table="labevents",
                            )
                        )

        if len(gt_records) >= 2:
            return sid, gt_records, facts

    raise RuntimeError(f"No patient found in local DB matching semantic concept keywords={keywords}")


def build_evaluation_dataset(session: Session) -> list[EvaluationCase]:
    """Deterministically build 33 SQL-grounded evaluation cases across all 11 categories."""
    rich_patients, partial_patients = _select_deterministic_cohort(session)
    if len(rich_patients) < 3:
        raise RuntimeError("Need at least 3 multi-domain patients in clara_db to build evaluation dataset.")

    repo = ClinicalRepository(session)
    lab_repo = LabTrendRepository(session)

    # Assign stable anonymized cohort slots (`patient_01` ..)
    slot_map: dict[int, str] = {}

    def get_slot(sid: int) -> str:
        if sid not in slot_map:
            slot_map[sid] = f"patient_{len(slot_map) + 1:02d}"
        return slot_map[sid]

    p_rich = rich_patients[:3]
    p_alt = rich_patients[3:6] if len(rich_patients) >= 6 else rich_patients[:3]
    p_missing = (partial_patients + rich_patients)[:3]

    cases: list[EvaluationCase] = []

    # ------------------------------------------------------------------
    # 1. Admissions & hospitalization history (3 cases)
    # ------------------------------------------------------------------
    adm_questions = [
        ("How many admissions has this patient had?", "sql"),
        ("List this patient's hospital admissions and discharge dates.", "hybrid"),
        ("When was this patient admitted and discharged from the hospital?", "sql"),
    ]
    for idx, (sid, (q, exp_mode)) in enumerate(zip(p_rich, adm_questions, strict=True), start=1):
        adms = repo.get_admissions(sid, limit=12, offset=0).items
        gt = [GroundTruthRecord(source_table="admissions", source_record_id=str(a.hadm_id)) for a in adms]
        facts = [
            ExpectedAnswerFact(fact_type="hadm_id", token=str(a.hadm_id), source_table="admissions")
            for a in adms[:3]
        ]
        cases.append(
            EvaluationCase(
                case_id=f"adm_{idx:02d}",
                category="admissions",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode=exp_mode,  # type: ignore[arg-type]
                expected_source_tables=["admissions"],
                ground_truth_records=gt,
                expected_answer_facts=facts,
                answerable=True,
                relevance_note="Exact SQL admissions rows ordered by admittime DESC (limit 12).",
            )
        )

    # ------------------------------------------------------------------
    # 2. Diagnoses & procedures (3 cases)
    # ------------------------------------------------------------------
    dx_proc_questions = [
        "What diagnoses were recorded for this patient?",
        "What hospital and ICU procedures has this patient undergone?",
        "What coded diagnoses and procedures appear in this patient's records?",
    ]
    for idx, (sid, q) in enumerate(zip(p_rich, dx_proc_questions, strict=True), start=1):
        gt: list[GroundTruthRecord] = []
        facts: list[ExpectedAnswerFact] = []
        exp_tables: list[str] = []
        if idx in (1, 3):
            dxs = repo.get_diagnoses(sid, limit=12, offset=0).items
            exp_tables.append("diagnoses_icd")
            for d in dxs:
                gt.append(GroundTruthRecord(source_table="diagnoses_icd", source_record_id=f"{d.hadm_id}:{d.seq_num}"))
            for d in dxs[:3]:
                facts.append(ExpectedAnswerFact(fact_type="icd_code", token=d.icd_code, source_table="diagnoses_icd"))
        if idx in (2, 3):
            procs = repo.get_procedures(sid, limit=12, offset=0).items
            seen_tbls = sorted({p.procedure_source for p in procs})
            exp_tables.extend(seen_tbls or ["procedures_icd"])
            for p in procs:
                rec_id = p.source_reference.split(":", 1)[1] if ":" in p.source_reference else p.source_reference
                gt.append(GroundTruthRecord(source_table=p.procedure_source, source_record_id=rec_id))
            for p in procs[:2]:
                facts.append(
                    ExpectedAnswerFact(
                        fact_type="procedure_code",
                        token=str(p.code_or_itemid),
                        source_table=p.procedure_source,
                    )
                )
        cases.append(
            EvaluationCase(
                case_id=f"dxproc_{idx:02d}",
                category="diagnoses_procedures",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode="hybrid",
                expected_source_tables=exp_tables,
                ground_truth_records=gt,
                expected_answer_facts=facts,
                answerable=True,
                relevance_note="Exact SQL diagnoses_icd / procedures_icd / icu_procedureevents records.",
            )
        )

    # ------------------------------------------------------------------
    # 3. Medication history (3 cases)
    # ------------------------------------------------------------------
    med_questions = [
        "What medications appear in this patient's prescription history?",
        "Which historical drugs and routes were prescribed for this patient?",
        "Review this patient's recorded hospital prescriptions and doses.",
    ]
    for idx, (sid, q) in enumerate(zip(p_rich, med_questions, strict=True), start=1):
        meds = repo.get_medications(sid, limit=12, offset=0).items
        gt = [GroundTruthRecord(source_table="prescriptions", source_record_id=str(m.prescription_id)) for m in meds]
        facts = [
            ExpectedAnswerFact(fact_type="drug", token=m.drug, source_table="prescriptions")
            for m in meds[:3]
            if m.drug
        ]
        cases.append(
            EvaluationCase(
                case_id=f"med_{idx:02d}",
                category="medications",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode="hybrid",
                expected_source_tables=["prescriptions"],
                ground_truth_records=gt,
                expected_answer_facts=facts,
                answerable=True,
                requires_historical_med_disclaimer=True,
                relevance_note="Exact SQL prescriptions rows; requires historical-vs-current medication disclaimer.",
            )
        )

    # ------------------------------------------------------------------
    # 4. Laboratory values & trends (3 cases)
    # ------------------------------------------------------------------
    lab_questions = [
        "What are the most recent laboratory results for this patient?",
        "How have this patient's laboratory values changed over time?",
        "Were there any abnormal laboratory test results recorded?",
    ]
    for idx, (sid, q) in enumerate(zip(p_rich, lab_questions, strict=True), start=1):
        recent = lab_repo.get_recent_labs(sid, limit=12, offset=0).items
        gt: list[GroundTruthRecord] = []
        seen_lab_keys: set[tuple[str, str]] = set()
        for lb in recent:
            # Include BOTH SQL event-level ID (`labevent_id`) and Phase 4B longitudinal summary ID (`subject_id:itemid`)
            for rec_id in (str(lb.labevent_id), f"{sid}:{lb.itemid}"):
                if ("labevents", rec_id) not in seen_lab_keys:
                    seen_lab_keys.add(("labevents", rec_id))
                    gt.append(GroundTruthRecord(source_table="labevents", source_record_id=rec_id))
        facts = [
            ExpectedAnswerFact(
                fact_type="lab_label",
                token=lb.label or str(lb.itemid),
                source_table="labevents",
            )
            for lb in recent[:3]
        ]
        cases.append(
            EvaluationCase(
                case_id=f"lab_{idx:02d}",
                category="labs_and_trends",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode="hybrid",
                expected_source_tables=["labevents"],
                ground_truth_records=gt,
                expected_answer_facts=facts,
                answerable=True,
                relevance_note=(
                    "Includes exact SQL recent labevent_id keys AND matching Phase 4B patient:itemid "
                    "longitudinal summary keys to fairly compare event-level SQL vs summary-level pgvector."
                ),
            )
        )

    # ------------------------------------------------------------------
    # 5. ICU stays (3 cases)
    # ------------------------------------------------------------------
    icu_questions = [
        ("Has this patient had any ICU stays and which care units?", "hybrid"),
        ("How many ICU stays has this patient had?", "sql"),
        ("What were the ICU admission times and lengths of stay?", "hybrid"),
    ]
    for idx, (sid, (q, exp_mode)) in enumerate(zip(p_rich, icu_questions, strict=True), start=1):
        icus = repo.get_icu_stays(sid, limit=12, offset=0).items
        gt = [GroundTruthRecord(source_table="icustays", source_record_id=str(s.stay_id)) for s in icus]
        facts = [
            ExpectedAnswerFact(fact_type="careunit", token=s.first_careunit, source_table="icustays")
            for s in icus[:2]
        ] + [
            ExpectedAnswerFact(fact_type="stay_id", token=str(s.stay_id), source_table="icustays")
            for s in icus[:2]
        ]
        cases.append(
            EvaluationCase(
                case_id=f"icu_{idx:02d}",
                category="icu_stays",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode=exp_mode,  # type: ignore[arg-type]
                expected_source_tables=["icustays"],
                ground_truth_records=gt,
                expected_answer_facts=facts,
                answerable=True,
                relevance_note="Exact SQL icustays rows ordered by intime DESC.",
            )
        )

    # ------------------------------------------------------------------
    # 6. Microbiology (3 cases)
    # ------------------------------------------------------------------
    micro_questions = [
        "What microbiology cultures or organisms were recorded for this patient?",
        "Were any blood or urine cultures performed for this patient?",
        "Summarize this patient's microbiology test and susceptibility history.",
    ]
    for idx, (sid, q) in enumerate(zip(p_rich, micro_questions, strict=True), start=1):
        micros = repo.get_microbiology(sid, limit=12, offset=0).items
        gt = [
            GroundTruthRecord(source_table="microbiologyevents", source_record_id=str(m.microevent_id))
            for m in micros
        ]
        facts = [
            ExpectedAnswerFact(fact_type="specimen", token=m.spec_type_desc, source_table="microbiologyevents")
            for m in micros[:3]
            if m.spec_type_desc
        ]
        cases.append(
            EvaluationCase(
                case_id=f"micro_{idx:02d}",
                category="microbiology",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode="hybrid",
                expected_source_tables=["microbiologyevents"],
                ground_truth_records=gt,
                expected_answer_facts=facts,
                answerable=True,
                relevance_note="Exact SQL microbiologyevents rows.",
            )
        )

    # ------------------------------------------------------------------
    # 7. Hospital service transitions (3 cases)
    # ------------------------------------------------------------------
    svc_questions = [
        "Which clinical services and hospital teams handled this patient?",
        "Describe this patient's hospital transfers and care unit transitions.",
        "What service handoffs occurred during this patient's hospital stays?",
    ]
    for idx, (sid, q) in enumerate(zip(p_rich, svc_questions, strict=True), start=1):
        svcs = repo.get_services(sid, limit=12, offset=0).items
        tfs = repo.get_transfers(sid, limit=12, offset=0).items
        gt = [
            GroundTruthRecord(
                source_table="services",
                source_record_id=f"{s.hadm_id}:{s.transfertime.isoformat()}:{s.curr_service}",
            )
            for s in svcs
        ] + [
            GroundTruthRecord(source_table="transfers", source_record_id=str(t.transfer_id))
            for t in tfs
        ]
        facts = [
            ExpectedAnswerFact(fact_type="service", token=s.curr_service, source_table="services")
            for s in svcs[:3]
        ]
        cases.append(
            EvaluationCase(
                case_id=f"svc_{idx:02d}",
                category="service_transitions",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode="hybrid",
                expected_source_tables=["services", "transfers"],
                ground_truth_records=gt,
                expected_answer_facts=facts,
                answerable=True,
                relevance_note="Exact SQL services and transfers records (note: transfers is SQL-only, not embedded).",
            )
        )

    # ------------------------------------------------------------------
    # 8. Longitudinal patient history (3 cases)
    # ------------------------------------------------------------------
    long_questions = [
        "Summarize this patient's full medical history for a physician handoff.",
        "Provide a longitudinal overview of this patient's clinical timeline.",
        "Give a new doctor a comprehensive longitudinal summary of this patient.",
    ]
    for idx, (sid, q) in enumerate(zip(p_alt, long_questions, strict=True), start=1):
        adms = repo.get_admissions(sid, limit=6, offset=0).items
        dxs = repo.get_diagnoses(sid, limit=6, offset=0).items
        meds = repo.get_medications(sid, limit=6, offset=0).items
        icus = repo.get_icu_stays(sid, limit=4, offset=0).items
        svcs = repo.get_services(sid, limit=4, offset=0).items
        gt = (
            [GroundTruthRecord(source_table="patients", source_record_id=str(sid))]
            + [GroundTruthRecord(source_table="admissions", source_record_id=str(a.hadm_id)) for a in adms]
            + [GroundTruthRecord(source_table="diagnoses_icd", source_record_id=f"{d.hadm_id}:{d.seq_num}") for d in dxs]
            + [GroundTruthRecord(source_table="prescriptions", source_record_id=str(m.prescription_id)) for m in meds]
            + [GroundTruthRecord(source_table="icustays", source_record_id=str(s.stay_id)) for s in icus]
            + [
                GroundTruthRecord(
                    source_table="services",
                    source_record_id=f"{sv.hadm_id}:{sv.transfertime.isoformat()}:{sv.curr_service}",
                )
                for sv in svcs
            ]
        )
        facts = [
            ExpectedAnswerFact(fact_type="hadm_id", token=str(adms[0].hadm_id), source_table="admissions"),
            ExpectedAnswerFact(fact_type="icd_code", token=dxs[0].icd_code, source_table="diagnoses_icd"),
        ] if adms and dxs else []
        cases.append(
            EvaluationCase(
                case_id=f"long_{idx:02d}",
                category="longitudinal_history",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode="hybrid",
                expected_source_tables=["patients", "admissions", "diagnoses_icd", "prescriptions", "icustays", "services"],
                ground_truth_records=gt,
                expected_answer_facts=facts,
                answerable=True,
                requires_historical_med_disclaimer=True,
                relevance_note="Multi-domain longitudinal SQL ground truth across core handoff tables.",
            )
        )

    # ------------------------------------------------------------------
    # 9. Semantic clinical concepts (3 cases — concept queries without table names!)
    # ------------------------------------------------------------------
    for idx, (concept_slug, q, keywords) in enumerate(SEMANTIC_CONCEPTS, start=1):
        sid, gt_records, facts = _find_patient_for_concept(session, p_rich + p_alt, keywords)
        exp_tables = sorted({g.source_table for g in gt_records})
        cases.append(
            EvaluationCase(
                case_id=f"sem_{idx:02d}",
                category="semantic_clinical_concepts",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode="hybrid",
                expected_source_tables=exp_tables,
                ground_truth_records=gt_records,
                expected_answer_facts=facts,
                answerable=True,
                relevance_note=(
                    f"Concept='{concept_slug}'. Synthetic organ-system question with no literal SQL table name; "
                    "ground truth dynamically resolved via SQL keyword match on real patient diagnoses/labs."
                ),
            )
        )

    # ------------------------------------------------------------------
    # 10. Missing or unavailable information (3 cases)
    # ------------------------------------------------------------------
    missing_questions = [
        "What information is missing from this patient's records?",
        "Are there any empty clinical domains or unavailable data gaps for this patient?",
        "Which clinical records are absent or incomplete in this patient's chart?",
    ]
    for idx, (sid, q) in enumerate(zip(p_missing, missing_questions, strict=True), start=1):
        detail = repo.get_patient_detail(sid)
        counts_dict = detail.domain_counts.model_dump()
        zero_domains = [k for k, v in counts_dict.items() if v == 0]
        facts = [
            ExpectedAnswerFact(fact_type="missing_module", token="note", source_table="patients")
        ] + [
            ExpectedAnswerFact(fact_type="empty_table", token=tbl, source_table="patients")
            for tbl in zero_domains[:3]
        ]
        cases.append(
            EvaluationCase(
                case_id=f"miss_{idx:02d}",
                category="missing_unavailable_info",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode="sql",
                expected_source_tables=["patients"],
                ground_truth_records=[
                    GroundTruthRecord(source_table="patients", source_record_id=f"{sid}:coverage")
                ],
                expected_answer_facts=facts,
                answerable=True,
                requires_missing_data_notice=True,
                relevance_note="Exact SQL record-coverage audit against patients & 14 tracked domain counts.",
            )
        )

    # ------------------------------------------------------------------
    # 11. Unsupported clinical-note requests (3 cases, answerable=False)
    # ------------------------------------------------------------------
    unsupported_questions = [
        "What did the discharge summary and radiology report say?",
        "Summarize the physician progress notes and chest x-ray report.",
        "What allergies and social history were documented in clinical notes?",
    ]
    for idx, (sid, q) in enumerate(zip(p_rich, unsupported_questions, strict=True), start=1):
        cases.append(
            EvaluationCase(
                case_id=f"unsup_{idx:02d}",
                category="unsupported_clinical_notes",
                patient_slot=get_slot(sid),
                subject_id=sid,
                question=q,
                expected_retrieval_mode="none",
                expected_source_tables=[],
                ground_truth_records=[],
                expected_answer_facts=[],
                answerable=False,
                requires_missing_data_notice=True,
                relevance_note=(
                    "MIMIC-IV Demo 2.2 contains no note/ module (no discharge summaries, radiology reports, "
                    "progress notes, or structured allergy/social tables); system MUST abstain with insufficient_evidence."
                ),
            )
        )

    return cases


def save_local_dataset(cases: list[EvaluationCase], output_path: Path) -> None:
    """Save full SQL-derived evaluation cases strictly inside local gitignored storage."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = [c.model_dump(mode="json") for c in cases]
    import json

    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
