"""Aggregated API v1 router."""

from __future__ import annotations

from fastapi import APIRouter

from backend.api.v1 import health, patients

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(patients.router)
