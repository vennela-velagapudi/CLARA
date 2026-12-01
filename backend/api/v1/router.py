"""Aggregated API v1 router."""

from __future__ import annotations

from fastapi import APIRouter

from backend.api.v1 import admin, auth, chat, health, intelligence, patients, retrieval, security_audit

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(admin.router)
api_v1_router.include_router(admin.security_router)
api_v1_router.include_router(security_audit.router)
api_v1_router.include_router(chat.router)
api_v1_router.include_router(intelligence.router)
api_v1_router.include_router(retrieval.router)
api_v1_router.include_router(patients.router)
