"""Shared pagination, provenance reference, and generic envelope schemas."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PaginationMeta(BaseModel):
    """Pagination metadata returned on collection endpoints."""

    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
    has_more: bool


class PaginatedResponse(BaseModel, Generic[T]):
    """Consistent paginated response wrapper."""

    items: list[T]
    pagination: PaginationMeta


class SourceReference(BaseModel):
    """Verifiable pointer to an underlying PostgreSQL clinical record."""

    table: str
    record_id: str
    hadm_id: int | None = None
    stay_id: int | None = None
    timestamp: str | None = None
