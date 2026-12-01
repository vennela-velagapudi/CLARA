"""FastAPI application entrypoint for CLARA Phase 3A Backend."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine

from backend.api.v1.router import api_v1_router
from backend.core.config import AppSettings, get_app_settings
from backend.core.exceptions import register_exception_handlers
from backend.core.logging import configure_logging, get_logger
from backend.core.middleware import SecurityHeadersAndRequestIdMiddleware
from backend.db.session import create_db_engine
from backend.schemas.health import AppHealthResponse


def create_app(
    *,
    settings: AppSettings | None = None,
    db_engine: Engine | None = None,
) -> FastAPI:
    """Create and configure the CLARA FastAPI application."""
    cfg = settings or get_app_settings()
    cfg.validate_security_posture()
    configure_logging(cfg.log_level)
    logger = get_logger("app")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owns_engine = db_engine is None
        engine = db_engine or create_db_engine()
        app.state.db_engine = engine
        logger.info("CLARA backend initialized (env=%s, local_only=%s).", cfg.app_env, not cfg.allow_external_llm)
        try:
            yield
        finally:
            if owns_engine:
                engine.dispose()
                logger.info("CLARA database engine disposed.")

    app = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description=(
            "Local-first clinical longitudinal analysis and retrieval API built on "
            "MIMIC-IV Clinical Database Demo 2.2 (structured PostgreSQL records + local Ollama)."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-API-Key",
            "X-CSRF-Token",
            "X-Request-ID",
        ],
        expose_headers=[
            "X-Request-ID",
            "Retry-After",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
        ],
    )
    app.add_middleware(SecurityHeadersAndRequestIdMiddleware, settings=cfg)

    register_exception_handlers(app, settings=cfg)

    if settings is not None:
        app.dependency_overrides[get_app_settings] = lambda: cfg

    @app.get(
        "/health",
        response_model=AppHealthResponse,
        tags=["Health"],
        summary="Application liveness and local-first privacy posture",
    )
    def root_health(app_cfg: AppSettings = Depends(get_app_settings)) -> AppHealthResponse:
        return AppHealthResponse(
            status="ok",
            service=app_cfg.app_name,
            version=app_cfg.app_version,
            environment=app_cfg.app_env,
            dataset="MIMIC-IV Clinical Database Demo 2.2",
            notes_module_available=False,
            local_only_inference=not app_cfg.allow_external_llm,
            external_llm_enabled=app_cfg.allow_external_llm,
        )

    app.include_router(api_v1_router)
    return app


app = create_app()
