"""Deterministic, null-preserving clinical text builders for Phase 4B embeddings.

Rules enforced on every document:
- Builds embeddings strictly from verified structured MIMIC-IV Demo 2.2 SQL tables.
- MIMIC-IV Demo 2.2 has NO `note/` module (no discharge summaries or radiology reports).
- Preserves `subject_id`, `hadm_id` (including NULL), `stay_id`, `source_table`,
  `source_record_id`, `content_reference`, and event dates/times.
- Never invents missing clinical details and never converts NULL values into 0 or
  fabricated clinical text.
- Preserves original string clinical codes (`icd_code`, `drg_code`, `ndc`, `gsn`).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.db.models import (
    Admission,
    DIcdDiagnosis,
    DIcdProcedure,
    DItem,
    DLabItem,
    DiagnosisIcd,
    DrgCode,
    IcuProcedureEvent,
    IcuStay,
    LabEvent,
    MicrobiologyEvent,
    Prescription,
    ProcedureIcd,
    Service,
)

SUPPORTED_EMBEDDING_TABLES: tuple[str, ...] = (
    "admissions",
    "diagnoses_icd",
    "drgcodes",
    "prescriptions",
    "procedures_icd",
    "icustays",
    "icu_procedureevents",
    "microbiologyevents",
    "services",
    "labevents",
)


@dataclass(frozen=True)
class ClinicalDocument:
    """Structured clinical record rendered into a grounded text representation for embedding."""

    subject_id: int
    hadm_id: int | None
    stay_id: int | None
    source_table: str
    source_record_id: str
    content_reference: str
    content_text: str
    metadata_json: dict[str, Any] = field(default_factory=dict)


def _fmt_dt(val: datetime | date | None) -> str:
    if val is None:
        return "not recorded"
    return val.isoformat(sep=" ", timespec="minutes") if isinstance(val, datetime) else val.isoformat()


def _fmt_opt(val: Any, fallback: str = "not recorded") -> str:
    if val is None:
        return fallback
    text_val = str(val).strip()
    return text_val if text_val else fallback


def _header(
    *,
    source_table: str,
    source_record_id: str,
    subject_id: int,
    hadm_id: int | None = None,
    stay_id: int | None = None,
) -> str:
    parts = [
        f"Source: {source_table}",
        f"Record: {source_record_id}",
        f"Patient: {subject_id}",
        f"Admission: {hadm_id if hadm_id is not None else 'NULL (unlinked)'}",
    ]
    if stay_id is not None:
        parts.append(f"ICU Stay: {stay_id}")
    return " | ".join(parts)


def build_admission_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    stmt = select(Admission).order_by(Admission.subject_id.asc(), Admission.admittime.asc(), Admission.hadm_id.asc())
    if subject_ids is not None:
        stmt = stmt.where(Admission.subject_id.in_(list(subject_ids)))
    if limit is not None:
        stmt = stmt.limit(limit)

    docs: list[ClinicalDocument] = []
    for row in session.execute(stmt).scalars().all():
        rec_id = str(row.hadm_id)
        hdr = _header(source_table="admissions", source_record_id=rec_id, subject_id=row.subject_id, hadm_id=row.hadm_id)
        death_part = f" Recorded in-hospital death time: {_fmt_dt(row.deathtime)}." if row.deathtime else ""
        text_body = (
            f"{hdr}. Hospital admission ({row.admission_type}) from {row.admission_location} "
            f"admitted {_fmt_dt(row.admittime)}, discharged {_fmt_dt(row.dischtime)} "
            f"to {_fmt_opt(row.discharge_location)}. Insurance: {row.insurance}. "
            f"Hospital expire flag: {row.hospital_expire_flag}.{death_part}"
        )
        docs.append(
            ClinicalDocument(
                subject_id=row.subject_id,
                hadm_id=row.hadm_id,
                stay_id=None,
                source_table="admissions",
                source_record_id=rec_id,
                content_reference=f"admissions:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "admissions",
                    "event_time": row.admittime.isoformat(),
                    "admission_type": row.admission_type,
                    "hospital_expire_flag": row.hospital_expire_flag,
                },
            )
        )
    return docs


def build_diagnosis_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    stmt = (
        select(DiagnosisIcd, DIcdDiagnosis.long_title, Admission.admittime)
        .join(
            DIcdDiagnosis,
            (DiagnosisIcd.icd_code == DIcdDiagnosis.icd_code)
            & (DiagnosisIcd.icd_version == DIcdDiagnosis.icd_version),
        )
        .outerjoin(Admission, DiagnosisIcd.hadm_id == Admission.hadm_id)
        .order_by(DiagnosisIcd.subject_id.asc(), DiagnosisIcd.hadm_id.asc(), DiagnosisIcd.seq_num.asc())
    )
    if subject_ids is not None:
        stmt = stmt.where(DiagnosisIcd.subject_id.in_(list(subject_ids)))
    if limit is not None:
        stmt = stmt.limit(limit)

    docs: list[ClinicalDocument] = []
    for diag, long_title, admittime in session.execute(stmt).all():
        rec_id = f"{diag.hadm_id}:{diag.seq_num}"
        hdr = _header(source_table="diagnoses_icd", source_record_id=rec_id, subject_id=diag.subject_id, hadm_id=diag.hadm_id)
        text_body = (
            f"{hdr}. Clinical diagnosis (sequence #{diag.seq_num}, admission time {_fmt_dt(admittime)}): "
            f"{long_title} (ICD-{diag.icd_version} code {diag.icd_code})."
        )
        docs.append(
            ClinicalDocument(
                subject_id=diag.subject_id,
                hadm_id=diag.hadm_id,
                stay_id=None,
                source_table="diagnoses_icd",
                source_record_id=rec_id,
                content_reference=f"diagnoses_icd:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "diagnoses",
                    "icd_code": diag.icd_code,
                    "icd_version": diag.icd_version,
                    "seq_num": diag.seq_num,
                    "event_time": admittime.isoformat() if admittime else None,
                },
            )
        )
    return docs


def build_drg_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    stmt = (
        select(DrgCode, Admission.admittime)
        .outerjoin(Admission, DrgCode.hadm_id == Admission.hadm_id)
        .order_by(DrgCode.subject_id.asc(), DrgCode.hadm_id.asc(), DrgCode.drg_type.asc(), DrgCode.drg_code.asc())
    )
    if subject_ids is not None:
        stmt = stmt.where(DrgCode.subject_id.in_(list(subject_ids)))
    if limit is not None:
        stmt = stmt.limit(limit)

    docs: list[ClinicalDocument] = []
    for drg, admittime in session.execute(stmt).all():
        rec_id = f"{drg.hadm_id}:{drg.drg_type}:{drg.drg_code}"
        hdr = _header(source_table="drgcodes", source_record_id=rec_id, subject_id=drg.subject_id, hadm_id=drg.hadm_id)
        sev_bits: list[str] = []
        if drg.drg_severity is not None:
            sev_bits.append(f"severity={drg.drg_severity}")
        if drg.drg_mortality is not None:
            sev_bits.append(f"mortality={drg.drg_mortality}")
        sev_str = f" ({', '.join(sev_bits)})" if sev_bits else ""
        text_body = (
            f"{hdr}. DRG classification (admission time {_fmt_dt(admittime)}): "
            f"{drg.drg_type} code {drg.drg_code} — {drg.description}{sev_str}."
        )
        docs.append(
            ClinicalDocument(
                subject_id=drg.subject_id,
                hadm_id=drg.hadm_id,
                stay_id=None,
                source_table="drgcodes",
                source_record_id=rec_id,
                content_reference=f"drgcodes:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "diagnoses",
                    "drg_type": drg.drg_type,
                    "drg_code": drg.drg_code,
                    "event_time": admittime.isoformat() if admittime else None,
                },
            )
        )
    return docs


def build_prescription_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    stmt = select(Prescription).order_by(
        Prescription.subject_id.asc(), Prescription.starttime.asc(), Prescription.prescription_id.asc()
    )
    if subject_ids is not None:
        stmt = stmt.where(Prescription.subject_id.in_(list(subject_ids)))
    if limit is not None:
        stmt = stmt.limit(limit)

    docs: list[ClinicalDocument] = []
    for rx in session.execute(stmt).scalars().all():
        rec_id = str(rx.prescription_id)
        hdr = _header(source_table="prescriptions", source_record_id=rec_id, subject_id=rx.subject_id, hadm_id=rx.hadm_id)
        dose_parts = [p for p in (rx.dose_val_rx, rx.dose_unit_rx) if p]
        dose_str = " ".join(dose_parts) if dose_parts else "not recorded"
        codes_bits: list[str] = []
        if rx.ndc:
            codes_bits.append(f"NDC={rx.ndc}")
        if rx.gsn:
            codes_bits.append(f"GSN={rx.gsn}")
        codes_str = f" Codes: {', '.join(codes_bits)}." if codes_bits else ""
        anomaly_note = (
            " Source timestamp anomaly: recorded stop time precedes start time "
            "(order may have been modified or discontinued prior to scheduled start)."
            if rx.is_stoptime_before_starttime or (rx.stoptime is not None and rx.stoptime < rx.starttime)
            else ""
        )
        text_body = (
            f"{hdr}. Historical inpatient medication order ({rx.drug_type}): {rx.drug}. "
            f"Strength: {_fmt_opt(rx.prod_strength)}; Dose: {dose_str}; Route: {_fmt_opt(rx.route)}. "
            f"Start: {_fmt_dt(rx.starttime)}; Stop: {_fmt_dt(rx.stoptime)}.{anomaly_note}{codes_str}"
        )
        docs.append(
            ClinicalDocument(
                subject_id=rx.subject_id,
                hadm_id=rx.hadm_id,
                stay_id=None,
                source_table="prescriptions",
                source_record_id=rec_id,
                content_reference=f"prescriptions:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "medications",
                    "event_time": rx.starttime.isoformat(),
                    "drug_type": rx.drug_type,
                    "route": rx.route,
                },
            )
        )
    return docs


def build_procedure_icd_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    stmt = (
        select(ProcedureIcd, DIcdProcedure.long_title)
        .join(
            DIcdProcedure,
            (ProcedureIcd.icd_code == DIcdProcedure.icd_code)
            & (ProcedureIcd.icd_version == DIcdProcedure.icd_version),
        )
        .order_by(ProcedureIcd.subject_id.asc(), ProcedureIcd.chartdate.asc(), ProcedureIcd.hadm_id.asc(), ProcedureIcd.seq_num.asc())
    )
    if subject_ids is not None:
        stmt = stmt.where(ProcedureIcd.subject_id.in_(list(subject_ids)))
    if limit is not None:
        stmt = stmt.limit(limit)

    docs: list[ClinicalDocument] = []
    for proc, long_title in session.execute(stmt).all():
        rec_id = f"{proc.hadm_id}:{proc.seq_num}"
        hdr = _header(source_table="procedures_icd", source_record_id=rec_id, subject_id=proc.subject_id, hadm_id=proc.hadm_id)
        text_body = (
            f"{hdr}. Hospital ICD procedure (sequence #{proc.seq_num}, date {_fmt_dt(proc.chartdate)}): "
            f"{long_title} (ICD-{proc.icd_version} code {proc.icd_code})."
        )
        docs.append(
            ClinicalDocument(
                subject_id=proc.subject_id,
                hadm_id=proc.hadm_id,
                stay_id=None,
                source_table="procedures_icd",
                source_record_id=rec_id,
                content_reference=f"procedures_icd:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "procedures",
                    "icd_code": proc.icd_code,
                    "icd_version": proc.icd_version,
                    "event_time": proc.chartdate.isoformat(),
                },
            )
        )
    return docs


def build_icustay_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    stmt = select(IcuStay).order_by(IcuStay.subject_id.asc(), IcuStay.intime.asc(), IcuStay.stay_id.asc())
    if subject_ids is not None:
        stmt = stmt.where(IcuStay.subject_id.in_(list(subject_ids)))
    if limit is not None:
        stmt = stmt.limit(limit)

    docs: list[ClinicalDocument] = []
    for stay in session.execute(stmt).scalars().all():
        rec_id = str(stay.stay_id)
        hdr = _header(
            source_table="icustays",
            source_record_id=rec_id,
            subject_id=stay.subject_id,
            hadm_id=stay.hadm_id,
            stay_id=stay.stay_id,
        )
        los_str = f"{stay.los:.2f} days" if stay.los is not None else "not recorded"
        text_body = (
            f"{hdr}. Intensive care unit stay: first care unit {stay.first_careunit}, "
            f"last care unit {stay.last_careunit}. In-time: {_fmt_dt(stay.intime)}; "
            f"Out-time: {_fmt_dt(stay.outtime)}; Length of stay: {los_str}."
        )
        docs.append(
            ClinicalDocument(
                subject_id=stay.subject_id,
                hadm_id=stay.hadm_id,
                stay_id=stay.stay_id,
                source_table="icustays",
                source_record_id=rec_id,
                content_reference=f"icustays:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "icu_stays",
                    "event_time": stay.intime.isoformat(),
                    "first_careunit": stay.first_careunit,
                    "last_careunit": stay.last_careunit,
                    "los": stay.los,
                },
            )
        )
    return docs


def build_icu_procedure_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    stmt = (
        select(IcuProcedureEvent, DItem.label)
        .join(DItem, IcuProcedureEvent.itemid == DItem.itemid)
        .order_by(
            IcuProcedureEvent.subject_id.asc(),
            IcuProcedureEvent.starttime.asc(),
            IcuProcedureEvent.procedureevent_id.asc(),
        )
    )
    if subject_ids is not None:
        stmt = stmt.where(IcuProcedureEvent.subject_id.in_(list(subject_ids)))
    if limit is not None:
        stmt = stmt.limit(limit)

    docs: list[ClinicalDocument] = []
    for ev, label in session.execute(stmt).all():
        rec_id = str(ev.procedureevent_id)
        hdr = _header(
            source_table="icu_procedureevents",
            source_record_id=rec_id,
            subject_id=ev.subject_id,
            hadm_id=ev.hadm_id,
            stay_id=ev.stay_id,
        )
        loc_part = f" Location: {ev.location}." if ev.location else ""
        text_body = (
            f"{hdr}. Bedside ICU procedure: {label} (itemid {ev.itemid}, category {ev.ordercategoryname}). "
            f"Start: {_fmt_dt(ev.starttime)}; End: {_fmt_dt(ev.endtime)}; "
            f"Value: {ev.value} {ev.valueuom}; Status: {ev.statusdescription}.{loc_part}"
        )
        docs.append(
            ClinicalDocument(
                subject_id=ev.subject_id,
                hadm_id=ev.hadm_id,
                stay_id=ev.stay_id,
                source_table="icu_procedureevents",
                source_record_id=rec_id,
                content_reference=f"icu_procedureevents:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "procedures",
                    "itemid": ev.itemid,
                    "event_time": ev.starttime.isoformat(),
                    "ordercategoryname": ev.ordercategoryname,
                },
            )
        )
    return docs


def build_microbiology_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    stmt = select(MicrobiologyEvent).order_by(
        MicrobiologyEvent.subject_id.asc(),
        MicrobiologyEvent.chartdate.asc(),
        MicrobiologyEvent.microevent_id.asc(),
    )
    if subject_ids is not None:
        stmt = stmt.where(MicrobiologyEvent.subject_id.in_(list(subject_ids)))
    if limit is not None:
        stmt = stmt.limit(limit)

    docs: list[ClinicalDocument] = []
    for m in session.execute(stmt).scalars().all():
        rec_id = str(m.microevent_id)
        hdr = _header(
            source_table="microbiologyevents",
            source_record_id=rec_id,
            subject_id=m.subject_id,
            hadm_id=m.hadm_id,
        )
        event_dt = m.charttime if m.charttime is not None else m.chartdate
        org_str = _fmt_opt(m.org_name, "no organism recorded")
        ab_part = (
            f" Susceptibility test: antibiotic {m.ab_name}, interpretation {_fmt_opt(m.interpretation)}."
            if m.ab_name
            else ""
        )
        comment_part = f" Comment: {m.comments.strip()}." if m.comments and m.comments.strip() else ""
        text_body = (
            f"{hdr}. Microbiology test on {_fmt_dt(event_dt)}: specimen {m.spec_type_desc}, "
            f"test {m.test_name}. Organism: {org_str}.{ab_part}{comment_part}"
        )
        docs.append(
            ClinicalDocument(
                subject_id=m.subject_id,
                hadm_id=m.hadm_id,
                stay_id=None,
                source_table="microbiologyevents",
                source_record_id=rec_id,
                content_reference=f"microbiologyevents:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "microbiology",
                    "event_time": event_dt.isoformat(),
                    "spec_type_desc": m.spec_type_desc,
                    "org_name": m.org_name,
                },
            )
        )
    return docs


def build_service_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    stmt = select(Service).order_by(
        Service.subject_id.asc(), Service.transfertime.asc(), Service.hadm_id.asc(), Service.curr_service.asc()
    )
    if subject_ids is not None:
        stmt = stmt.where(Service.subject_id.in_(list(subject_ids)))
    if limit is not None:
        stmt = stmt.limit(limit)

    docs: list[ClinicalDocument] = []
    for svc in session.execute(stmt).scalars().all():
        rec_id = f"{svc.hadm_id}:{svc.transfertime.isoformat()}:{svc.curr_service}"
        hdr = _header(source_table="services", source_record_id=rec_id, subject_id=svc.subject_id, hadm_id=svc.hadm_id)
        prev_str = _fmt_opt(svc.prev_service, "initial admission service (NULL)")
        text_body = (
            f"{hdr}. Clinical service handoff at {_fmt_dt(svc.transfertime)}: "
            f"previous service {prev_str} -> current service {svc.curr_service}."
        )
        docs.append(
            ClinicalDocument(
                subject_id=svc.subject_id,
                hadm_id=svc.hadm_id,
                stay_id=None,
                source_table="services",
                source_record_id=rec_id,
                content_reference=f"services:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "services",
                    "event_time": svc.transfertime.isoformat(),
                    "prev_service": svc.prev_service,
                    "curr_service": svc.curr_service,
                },
            )
        )
    return docs


def build_lab_summary_docs(
    session: Session,
    *,
    subject_ids: Sequence[int] | None = None,
    limit: int | None = None,
) -> list[ClinicalDocument]:
    """Build longitudinal per-(subject_id, itemid) laboratory summaries covering all labevents."""
    stmt = (
        select(
            LabEvent.subject_id,
            LabEvent.itemid,
            LabEvent.hadm_id,
            LabEvent.charttime,
            LabEvent.value,
            LabEvent.valuenum,
            LabEvent.valueuom,
            LabEvent.flag,
            LabEvent.ref_range_lower,
            LabEvent.ref_range_upper,
            DLabItem.label,
            DLabItem.fluid,
            DLabItem.category,
        )
        .join(DLabItem, LabEvent.itemid == DLabItem.itemid)
        .order_by(LabEvent.subject_id.asc(), LabEvent.itemid.asc(), LabEvent.charttime.asc(), LabEvent.labevent_id.asc())
    )
    if subject_ids is not None:
        stmt = stmt.where(LabEvent.subject_id.in_(list(subject_ids)))

    grouped: dict[tuple[int, int], list[Any]] = {}
    for row in session.execute(stmt).all():
        key = (int(row.subject_id), int(row.itemid))
        grouped.setdefault(key, []).append(row)

    docs: list[ClinicalDocument] = []
    for (sid, itemid), rows in grouped.items():
        if limit is not None and len(docs) >= limit:
            break
        first = rows[0]
        latest = rows[-1]
        label = _fmt_opt(first.label, f"Lab Item {itemid}")
        numeric_vals = [float(r.valuenum) for r in rows if r.valuenum is not None]
        units = sorted({str(r.valueuom) for r in rows if r.valueuom})
        abnormal_count = sum(1 for r in rows if r.flag is not None and str(r.flag).strip())
        hadm_ids = sorted({int(r.hadm_id) for r in rows if r.hadm_id is not None})
        latest_hadm = int(latest.hadm_id) if latest.hadm_id is not None else None

        unit_str = ", ".join(units) if units else "unit not recorded"
        latest_val_str = (
            f"{latest.valuenum} {latest.valueuom or ''}".strip()
            if latest.valuenum is not None
            else f"{_fmt_opt(latest.value, 'NULL')} (non-numeric)"
        )
        if numeric_vals:
            range_str = f"Numeric min={min(numeric_vals):g}, max={max(numeric_vals):g} ({unit_str})."
        else:
            range_str = "No numeric measurements recorded (qualitative or NULL valuenum only)."

        rec_id = f"{sid}:{itemid}"
        hdr = _header(
            source_table="labevents",
            source_record_id=rec_id,
            subject_id=sid,
            hadm_id=latest_hadm,
        )
        text_body = (
            f"{hdr}. Longitudinal laboratory test summary: {label} "
            f"(itemid {itemid}, fluid {first.fluid}, category {first.category}). "
            f"Total measurements: {len(rows)}; source-flagged abnormal: {abnormal_count}; "
            f"time span: {_fmt_dt(first.charttime)} to {_fmt_dt(latest.charttime)}. "
            f"Latest recorded result: {latest_val_str}. {range_str}"
        )
        docs.append(
            ClinicalDocument(
                subject_id=sid,
                hadm_id=latest_hadm,
                stay_id=None,
                source_table="labevents",
                source_record_id=rec_id,
                content_reference=f"labevents:summary:{rec_id}",
                content_text=text_body,
                metadata_json={
                    "domain": "labs",
                    "itemid": itemid,
                    "label": label,
                    "fluid": first.fluid,
                    "category": first.category,
                    "measurement_count": len(rows),
                    "source_abnormal_count": abnormal_count,
                    "hadm_ids": hadm_ids,
                    "earliest_charttime": first.charttime.isoformat(),
                    "latest_charttime": latest.charttime.isoformat(),
                },
            )
        )
    return docs


_TABLE_BUILDERS = {
    "admissions": build_admission_docs,
    "diagnoses_icd": build_diagnosis_docs,
    "drgcodes": build_drg_docs,
    "prescriptions": build_prescription_docs,
    "procedures_icd": build_procedure_icd_docs,
    "icustays": build_icustay_docs,
    "icu_procedureevents": build_icu_procedure_docs,
    "microbiologyevents": build_microbiology_docs,
    "services": build_service_docs,
    "labevents": build_lab_summary_docs,
}


def extract_clinical_documents(
    session: Session,
    *,
    tables: Sequence[str] | None = None,
    subject_ids: Sequence[int] | None = None,
    limit_per_table: int | None = None,
) -> list[ClinicalDocument]:
    """Extract deterministic clinical documents across the selected supported source tables."""
    selected = tuple(tables) if tables is not None else SUPPORTED_EMBEDDING_TABLES
    unknown = [t for t in selected if t not in _TABLE_BUILDERS]
    if unknown:
        raise ValueError(f"Unsupported embedding source table(s): {unknown}")

    docs: list[ClinicalDocument] = []
    for table_name in selected:
        builder = _TABLE_BUILDERS[table_name]
        docs.extend(builder(session, subject_ids=subject_ids, limit=limit_per_table))
    return docs


def count_eligible_records(
    session: Session,
    *,
    tables: Sequence[str] | None = None,
    subject_ids: Sequence[int] | None = None,
) -> dict[str, int]:
    """Count exact eligible embedding documents per source table without loading clinical text."""
    selected = tuple(tables) if tables is not None else SUPPORTED_EMBEDDING_TABLES
    model_map = {
        "admissions": Admission,
        "diagnoses_icd": DiagnosisIcd,
        "drgcodes": DrgCode,
        "prescriptions": Prescription,
        "procedures_icd": ProcedureIcd,
        "icustays": IcuStay,
        "icu_procedureevents": IcuProcedureEvent,
        "microbiologyevents": MicrobiologyEvent,
        "services": Service,
    }
    counts: dict[str, int] = {}
    sid_list = list(subject_ids) if subject_ids is not None else None
    for tbl in selected:
        if tbl == "labevents":
            subq = select(LabEvent.subject_id, LabEvent.itemid).distinct()
            if sid_list is not None:
                subq = subq.where(LabEvent.subject_id.in_(sid_list))
            stmt = select(func.count()).select_from(subq.subquery())
            counts[tbl] = int(session.execute(stmt).scalar_one())
        elif tbl in model_map:
            mdl = model_map[tbl]
            stmt = select(func.count()).select_from(mdl)
            if sid_list is not None:
                stmt = stmt.where(mdl.subject_id.in_(sid_list))
            counts[tbl] = int(session.execute(stmt).scalar_one())
        else:
            raise ValueError(f"Unsupported embedding source table: {tbl}")
    return counts
