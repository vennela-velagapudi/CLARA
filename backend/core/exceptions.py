"""Safe FastAPI exception handlers that never expose credentials, SQL, or stack traces."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import InterfaceError, OperationalError, ProgrammingError, SQLAlchemyError

from backend.core.config import AppSettings, get_app_settings
from backend.core.logging import get_logger
from backend.core.request_context import get_request_id
from backend.db.config import get_db_settings

logger = get_logger("exceptions")


def _with_request_id(payload: dict[str, object]) -> dict[str, object]:
    """Attach the active X-Request-ID correlation identifier when available."""
    request_id = get_request_id()
    if request_id:
        payload["request_id"] = request_id
    return payload


def _build_safe_db_dev_diagnostics(exc: SQLAlchemyError) -> tuple[str, str]:
    """Build credential-free, clinical-data-free diagnostics for development mode."""
    exc_name = type(exc).__name__
    try:
        meta = get_db_settings().safe_connection_summary()
        target = f"{meta['host']}:{meta['port']}/{meta['database']} (user={meta['user']})"
        host = meta["host"]
        port = meta["port"]
    except Exception:
        target = "configured PostgreSQL target"
        host = "127.0.0.1"
        port = 5433

    if isinstance(exc, (OperationalError, InterfaceError)):
        return (
            f"{exc_name}: Unable to connect to PostgreSQL at {target}.",
            f"Verify the CLARA PostgreSQL cluster is running on {host}:{port} "
            f"(pg_isready -h {host} -p {port}) and matches your local .env configuration.",
        )
    if isinstance(exc, ProgrammingError):
        return (
            f"{exc_name}: Database schema or query error on {target}.",
            "Verify Alembic migrations are applied (scripts/database/init_schema.py) and all 22 tables exist.",
        )
    return (
        f"{exc_name} while querying PostgreSQL at {target}.",
        "Inspect the local FastAPI backend logs and PostgreSQL server status.",
    )


class PatientNotFoundError(Exception):
    """Raised when a requested subject_id does not exist in `patients`."""

    def __init__(self, subject_id: int) -> None:
        self.subject_id = subject_id
        super().__init__("Requested patient record was not found.")


class LLMServiceError(Exception):
    """Raised when the local Ollama service fails, times out, or returns invalid output."""

    def __init__(self, message: str, *, code: str = "llm_unavailable") -> None:
        self.code = code
        super().__init__(message)


class AuditWriteError(Exception):
    """Raised when a critical security operation cannot durably persist its audit record."""

    def __init__(
        self,
        message: str = "Critical security audit logging is currently unavailable.",
    ) -> None:
        super().__init__(message)


class RateLimitExceededError(Exception):
    """Raised when a caller exceeds the configured shared rate-limit threshold."""

    def __init__(
        self,
        *,
        detail: str = "Too many requests. Please wait before trying again.",
        retry_after_seconds: int,
        limit: int,
        remaining: int = 0,
        reset_epoch: int,
    ) -> None:
        self.detail = detail
        self.retry_after_seconds = max(1, int(retry_after_seconds))
        self.limit = int(limit)
        self.remaining = max(0, int(remaining))
        self.reset_epoch = int(reset_epoch)
        super().__init__(detail)


class RateLimitStoreError(Exception):
    """Raised when the shared rate-limit store fails under a fail-closed policy."""

    def __init__(
        self,
        message: str = "Rate-limiting protection is temporarily unavailable.",
    ) -> None:
        super().__init__(message)


def register_exception_handlers(
    app: FastAPI,
    *,
    settings: AppSettings | None = None,
) -> None:
    """Register privacy-safe HTTP exception handlers on the FastAPI app."""
    cfg = settings or get_app_settings()
    is_dev = cfg.app_env.strip().lower() in {"development", "dev", "local"}

    @app.exception_handler(PatientNotFoundError)
    async def handle_patient_not_found(
        _request: Request,
        _exc: PatientNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=_with_request_id(
                {
                    "error": "patient_not_found",
                    "detail": "No patient record matches the requested subject_id.",
                }
            ),
        )

    @app.exception_handler(LLMServiceError)
    async def handle_llm_error(
        _request: Request,
        exc: LLMServiceError,
    ) -> JSONResponse:
        logger.warning("Local LLM service error (%s).", exc.code)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=_with_request_id(
                {
                    "error": exc.code,
                    "detail": str(exc),
                }
            ),
        )

    @app.exception_handler(AuditWriteError)
    async def handle_audit_write_error(
        _request: Request,
        exc: AuditWriteError,
    ) -> JSONResponse:
        logger.error("Critical audit persistence failure; failing closed.")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=_with_request_id(
                {
                    "error": "audit_unavailable",
                    "detail": str(exc),
                }
            ),
        )

    @app.exception_handler(RateLimitExceededError)
    async def handle_rate_limit_exceeded(
        _request: Request,
        exc: RateLimitExceededError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content=_with_request_id(
                {
                    "error": "rate_limit_exceeded",
                    "detail": exc.detail,
                    "retry_after_seconds": exc.retry_after_seconds,
                }
            ),
            headers={
                "Retry-After": str(exc.retry_after_seconds),
                "X-RateLimit-Limit": str(exc.limit),
                "X-RateLimit-Remaining": str(exc.remaining),
                "X-RateLimit-Reset": str(exc.reset_epoch),
            },
        )

    @app.exception_handler(RateLimitStoreError)
    async def handle_rate_limit_store_error(
        _request: Request,
        exc: RateLimitStoreError,
    ) -> JSONResponse:
        logger.error("Shared rate-limit store error under fail-closed policy.")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=_with_request_id(
                {
                    "error": "rate_limit_unavailable",
                    "detail": str(exc),
                }
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        safe_errors = [
            {
                "loc": [str(item) for item in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid parameter.")),
                "type": str(err.get("type", "value_error")),
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=_with_request_id(
                {
                    "error": "validation_error",
                    "detail": "One or more request parameters failed validation.",
                    "fields": safe_errors,
                }
            ),
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_db_error(
        _request: Request,
        exc: SQLAlchemyError,
    ) -> JSONResponse:
        dev_detail, hint = _build_safe_db_dev_diagnostics(exc)
        logger.error("Database operation failed: %s", dev_detail)
        payload: dict[str, object] = {
            "error": "database_error",
            "detail": "A local database error occurred while serving this request.",
        }
        if is_dev:
            payload["dev_detail"] = dev_detail
            payload["hint"] = hint
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=_with_request_id(payload),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(
        _request: Request,
        exc: HTTPException,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_with_request_id(
                {
                    "error": "http_error",
                    "detail": str(exc.detail),
                }
            ),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(
        _request: Request,
        exc: Exception,
    ) -> JSONResponse:
        logger.error("Unhandled internal error (%s).", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_with_request_id(
                {
                    "error": "internal_server_error",
                    "detail": "An unexpected internal error occurred.",
                }
            ),
        )
