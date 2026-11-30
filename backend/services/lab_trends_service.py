"""Service wrapper for laboratory history, trend analysis, and recent lab review."""

from __future__ import annotations

from datetime import datetime

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from backend.retrieval.lab_repository import LabTrendRepository
from backend.schemas.clinical import LabEventItem
from backend.schemas.common import PaginatedResponse
from backend.schemas.intelligence import (
    LabCatalogItem,
    LabRecentItem,
    LabTestTrendResponse,
)


def _validate_date_range(start_time: datetime | None, end_time: datetime | None) -> None:
    if start_time is not None and end_time is not None and end_time < start_time:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT
            if hasattr(status, "HTTP_422_UNPROCESSABLE_CONTENT")
            else 422,
            detail="end_time must not precede start_time.",
        )


class LabTrendsService:
    """Patient-scoped laboratory history and trend aggregation service."""

    def __init__(self, session: Session) -> None:
        self.repo = LabTrendRepository(session)

    def get_history(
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
        _validate_date_range(start_time, end_time)
        return self.repo.get_lab_history(
            subject_id,
            start_time=start_time,
            end_time=end_time,
            itemid=itemid,
            hadm_id=hadm_id,
            abnormal_only=abnormal_only,
            ascending=ascending,
            limit=limit,
            offset=offset,
        )

    def list_trends_catalog(
        self,
        subject_id: int,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        hadm_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[LabCatalogItem]:
        _validate_date_range(start_time, end_time)
        return self.repo.list_patient_lab_tests(
            subject_id,
            start_time=start_time,
            end_time=end_time,
            hadm_id=hadm_id,
            limit=limit,
            offset=offset,
        )

    def get_test_trend(
        self,
        subject_id: int,
        itemid: int,
        *,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        hadm_id: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> LabTestTrendResponse:
        _validate_date_range(start_time, end_time)
        trend = self.repo.get_lab_trend(
            subject_id,
            itemid,
            start_time=start_time,
            end_time=end_time,
            hadm_id=hadm_id,
            limit=limit,
            offset=offset,
        )
        if trend is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Requested laboratory itemid was not found in d_labitems.",
            )
        return trend

    def get_recent(
        self,
        subject_id: int,
        *,
        hadm_id: int | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[LabRecentItem]:
        return self.repo.get_recent_labs(
            subject_id,
            hadm_id=hadm_id,
            limit=limit,
            offset=offset,
        )
