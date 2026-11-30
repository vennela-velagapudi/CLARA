"""Patient-scoped SQLAlchemy repository for laboratory trend analysis.

Design & clinical safety rules:
- 100% parameterized SQLAlchemy 2.0 queries strictly scoped to `subject_id`.
- Never invents clinical thresholds: `derived_range_status` is ONLY derived when
  source `ref_range_lower` / `ref_range_upper` and `valuenum` are present, and
  is strictly separated from `source_abnormal_flag`.
- Preserves missing numeric values (`valuenum IS NULL`), missing units, and
  nullable `hadm_id` (outpatient/ED labs).
- Detects duplicate collection timestamps explicitly rather than silently
  dropping measurements.
- Computes numeric delta (`latest - earliest`) ONLY when consistent units are
  present and at least 2 numeric measurements exist.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.exceptions import PatientNotFoundError
from backend.db.models import DLabItem, LabEvent, Patient
from backend.schemas.clinical import LabEventItem
from backend.schemas.common import PaginatedResponse, PaginationMeta
from backend.schemas.intelligence import (
    LabCatalogItem,
    LabRecentItem,
    LabTestTrendResponse,
    LabTrendPoint,
)


def _make_pagination(total: int, limit: int, offset: int) -> PaginationMeta:
    return PaginationMeta(
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + limit) < total,
    )


def compute_derived_range_status(
    valuenum: float | None,
    ref_low: float | None,
    ref_high: float | None,
) -> str:
    """Derive range comparison ONLY when source reference bounds exist (never invents thresholds)."""
    if valuenum is None:
        return "unavailable_missing_ref_range_or_numeric"
    if ref_low is None and ref_high is None:
        return "unavailable_missing_ref_range_or_numeric"
    if ref_low is not None and valuenum < ref_low:
        return "below_source_ref_range"
    if ref_high is not None and valuenum > ref_high:
        return "above_source_ref_range"
    return "within_source_ref_range"


class LabTrendRepository:
    """Patient-scoped laboratory history, trend aggregation, and recent-lab queries."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _require_patient(self, subject_id: int) -> None:
        exists = self.session.execute(
            select(Patient.subject_id).where(Patient.subject_id == subject_id)
        ).scalar_one_or_none()
        if exists is None:
            raise PatientNotFoundError(subject_id)

    def get_lab_history(
        self,
        subject_id: int,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        itemid: int | None = None,
        hadm_id: int | None = None,
        abnormal_only: bool = False,
        ascending: bool = True,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[LabEventItem]:
        """Retrieve patient-scoped lab history with date-range filtering and pagination."""
        self._require_patient(subject_id)
        filters: list[Any] = [LabEvent.subject_id == subject_id]
        if start_time is not None:
            filters.append(LabEvent.charttime >= start_time)
        if end_time is not None:
            filters.append(LabEvent.charttime <= end_time)
        if itemid is not None:
            filters.append(LabEvent.itemid == itemid)
        if hadm_id is not None:
            filters.append(LabEvent.hadm_id == hadm_id)
        if abnormal_only:
            filters.append(LabEvent.flag.is_not(None))

        total = int(
            self.session.execute(
                select(func.count()).select_from(LabEvent).where(*filters)
            ).scalar_one()
        )

        order_clauses = (
            (LabEvent.charttime.asc(), LabEvent.labevent_id.asc())
            if ascending
            else (LabEvent.charttime.desc(), LabEvent.labevent_id.desc())
        )

        rows = self.session.execute(
            select(LabEvent, DLabItem.label, DLabItem.fluid, DLabItem.category)
            .join(DLabItem, LabEvent.itemid == DLabItem.itemid)
            .where(*filters)
            .order_by(*order_clauses)
            .limit(limit)
            .offset(offset)
        ).all()

        items = [
            LabEventItem(
                labevent_id=lab.labevent_id,
                subject_id=lab.subject_id,
                hadm_id=lab.hadm_id,
                specimen_id=lab.specimen_id,
                itemid=lab.itemid,
                label=label,
                fluid=fluid,
                category=category,
                charttime=lab.charttime,
                storetime=lab.storetime,
                value=lab.value,
                valuenum=lab.valuenum,
                valueuom=lab.valueuom,
                ref_range_lower=lab.ref_range_lower,
                ref_range_upper=lab.ref_range_upper,
                flag=lab.flag,
                priority=lab.priority,
                comments=lab.comments,
                source_reference=f"labevents:{lab.labevent_id}",
            )
            for lab, label, fluid, category in rows
        ]
        return PaginatedResponse(items=items, pagination=_make_pagination(total, limit, offset))

    def list_patient_lab_tests(
        self,
        subject_id: int,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        hadm_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[LabCatalogItem]:
        """List distinct lab tests observed for this patient with counts and latest values."""
        self._require_patient(subject_id)
        filters: list[Any] = [LabEvent.subject_id == subject_id]
        if start_time is not None:
            filters.append(LabEvent.charttime >= start_time)
        if end_time is not None:
            filters.append(LabEvent.charttime <= end_time)
        if hadm_id is not None:
            filters.append(LabEvent.hadm_id == hadm_id)

        rows = self.session.execute(
            select(LabEvent, DLabItem.label, DLabItem.fluid, DLabItem.category)
            .join(DLabItem, LabEvent.itemid == DLabItem.itemid)
            .where(*filters)
            .order_by(LabEvent.charttime.asc(), LabEvent.labevent_id.asc())
        ).all()

        grouped: dict[int, dict[str, Any]] = {}
        for lab, label, fluid, category in rows:
            entry = grouped.get(lab.itemid)
            if entry is None:
                entry = {
                    "itemid": lab.itemid,
                    "label": label,
                    "fluid": fluid,
                    "category": category,
                    "measurement_count": 0,
                    "numeric_count": 0,
                    "source_abnormal_count": 0,
                    "earliest_charttime": lab.charttime,
                    "latest_charttime": lab.charttime,
                    "latest_value": lab.value,
                    "latest_valuenum": lab.valuenum,
                    "latest_unit": lab.valueuom,
                }
                grouped[lab.itemid] = entry

            entry["measurement_count"] += 1
            if lab.valuenum is not None:
                entry["numeric_count"] += 1
            if lab.flag is not None:
                entry["source_abnormal_count"] += 1
            entry["latest_charttime"] = lab.charttime
            entry["latest_value"] = lab.value
            entry["latest_valuenum"] = lab.valuenum
            entry["latest_unit"] = lab.valueuom

        all_items = [
            LabCatalogItem(**info)
            for info in sorted(
                grouped.values(),
                key=lambda x: (-x["measurement_count"], x["itemid"]),
            )
        ]
        total = len(all_items)
        return PaginatedResponse(
            items=all_items[offset : offset + limit],
            pagination=_make_pagination(total, limit, offset),
        )

    def get_lab_trend(
        self,
        subject_id: int,
        itemid: int,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        hadm_id: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> LabTestTrendResponse | None:
        """Build chronological lab trend series for one patient and one itemid."""
        self._require_patient(subject_id)

        lab_item = self.session.execute(
            select(DLabItem).where(DLabItem.itemid == itemid)
        ).scalar_one_or_none()
        if lab_item is None:
            return None

        filters: list[Any] = [
            LabEvent.subject_id == subject_id,
            LabEvent.itemid == itemid,
        ]
        if start_time is not None:
            filters.append(LabEvent.charttime >= start_time)
        if end_time is not None:
            filters.append(LabEvent.charttime <= end_time)
        if hadm_id is not None:
            filters.append(LabEvent.hadm_id == hadm_id)

        rows = self.session.execute(
            select(LabEvent)
            .where(*filters)
            .order_by(LabEvent.charttime.asc(), LabEvent.labevent_id.asc())
        ).scalars().all()

        total_count = len(rows)
        ts_counts = Counter(r.charttime for r in rows)
        duplicate_ts_rows = sum(1 for r in rows if ts_counts[r.charttime] > 1)

        numeric_rows = [r for r in rows if r.valuenum is not None]
        missing_numeric_count = total_count - len(numeric_rows)
        abnormal_count = sum(1 for r in rows if r.flag is not None)
        units_set = sorted({r.valueuom for r in rows if r.valueuom})

        missing_notes: list[str] = []
        if total_count == 0:
            unit_consistency = "no_measurements"
            missing_notes.append("No laboratory measurements recorded for this itemid within the requested filter.")
        elif len(units_set) == 0:
            unit_consistency = "missing_units"
            missing_notes.append("Measurement unit (valueuom) is missing on all records for this lab test.")
        elif len(units_set) == 1:
            unit_consistency = "consistent"
        else:
            unit_consistency = "mixed_units"
            missing_notes.append(
                f"Multiple distinct units observed ({', '.join(units_set)}); numeric delta not computed across mixed units."
            )

        if missing_numeric_count > 0:
            missing_notes.append(
                f"{missing_numeric_count} record(s) have NULL valuenum (preserved without zero-imputation)."
            )
        if any(r.ref_range_lower is None and r.ref_range_upper is None for r in rows):
            missing_notes.append(
                "One or more records lack source reference ranges; no synthetic clinical thresholds were invented."
            )
        if duplicate_ts_rows > 0:
            missing_notes.append(
                f"{duplicate_ts_rows} record(s) share identical collection timestamps and are preserved with has_duplicate_charttime=true."
            )

        earliest_ts = rows[0].charttime if rows else None
        latest_ts = rows[-1].charttime if rows else None
        earliest_val = numeric_rows[0].valuenum if numeric_rows else None
        latest_val = numeric_rows[-1].valuenum if numeric_rows else None

        delta: float | None = None
        direction: str = "not_computed_insufficient_or_mixed_units"
        if (
            len(numeric_rows) >= 2
            and unit_consistency in ("consistent", "missing_units")
            and earliest_val is not None
            and latest_val is not None
        ):
            delta = round(latest_val - earliest_val, 4)
            if delta > 0:
                direction = "increased"
            elif delta < 0:
                direction = "decreased"
            else:
                direction = "unchanged"

        page_rows = rows[offset : offset + limit]
        points = [
            LabTrendPoint(
                labevent_id=r.labevent_id,
                subject_id=r.subject_id,
                hadm_id=r.hadm_id,
                charttime=r.charttime,
                storetime=r.storetime,
                value=r.value,
                valuenum=r.valuenum,
                valueuom=r.valueuom,
                ref_range_lower=r.ref_range_lower,
                ref_range_upper=r.ref_range_upper,
                source_abnormal_flag=r.flag,
                derived_range_status=compute_derived_range_status(
                    r.valuenum, r.ref_range_lower, r.ref_range_upper
                ),
                is_missing_numeric=(r.valuenum is None),
                has_duplicate_charttime=(ts_counts[r.charttime] > 1),
                source_reference=f"labevents:{r.labevent_id}",
            )
            for r in page_rows
        ]

        return LabTestTrendResponse(
            subject_id=subject_id,
            itemid=lab_item.itemid,
            label=lab_item.label,
            fluid=lab_item.fluid,
            category=lab_item.category,
            total_measurements=total_count,
            numeric_measurements=len(numeric_rows),
            missing_numeric_count=missing_numeric_count,
            duplicate_timestamp_count=duplicate_ts_rows,
            source_abnormal_count=abnormal_count,
            units_observed=units_set,
            unit_consistency=unit_consistency,
            earliest_charttime=earliest_ts,
            latest_charttime=latest_ts,
            earliest_valuenum=earliest_val,
            latest_valuenum=latest_val,
            derived_absolute_delta=delta,
            derived_trend_direction=direction,
            missing_data_notes=missing_notes,
            pagination=_make_pagination(total_count, limit, offset),
            points=points,
        )

    def get_recent_labs(
        self,
        subject_id: int,
        *,
        hadm_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[LabRecentItem]:
        """Return the most recent recorded measurement per distinct lab itemid for a patient."""
        self._require_patient(subject_id)
        filters: list[Any] = [LabEvent.subject_id == subject_id]
        if hadm_id is not None:
            filters.append(LabEvent.hadm_id == hadm_id)

        rows = self.session.execute(
            select(LabEvent, DLabItem.label, DLabItem.fluid, DLabItem.category)
            .join(DLabItem, LabEvent.itemid == DLabItem.itemid)
            .where(*filters)
            .order_by(LabEvent.charttime.desc(), LabEvent.labevent_id.desc())
        ).all()

        latest_by_item: dict[int, LabRecentItem] = {}
        for lab, label, fluid, category in rows:
            if lab.itemid in latest_by_item:
                continue
            latest_by_item[lab.itemid] = LabRecentItem(
                labevent_id=lab.labevent_id,
                subject_id=lab.subject_id,
                hadm_id=lab.hadm_id,
                itemid=lab.itemid,
                label=label,
                fluid=fluid,
                category=category,
                charttime=lab.charttime,
                value=lab.value,
                valuenum=lab.valuenum,
                valueuom=lab.valueuom,
                ref_range_lower=lab.ref_range_lower,
                ref_range_upper=lab.ref_range_upper,
                source_abnormal_flag=lab.flag,
                derived_range_status=compute_derived_range_status(
                    lab.valuenum, lab.ref_range_lower, lab.ref_range_upper
                ),
                source_reference=f"labevents:{lab.labevent_id}",
            )

        ordered = sorted(
            latest_by_item.values(),
            key=lambda x: (x.charttime, x.labevent_id),
            reverse=True,
        )
        total = len(ordered)
        return PaginatedResponse(
            items=ordered[offset : offset + limit],
            pagination=_make_pagination(total, limit, offset),
        )
