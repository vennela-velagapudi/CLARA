"""Safe FastAPI exception handlers that never expose credentials, SQL, or stack traces."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from backend.core.logging import get_logger

logger = get_logger("exceptions")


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


def register_exception_handlers(app: FastAPI) -> None:
    """Register privacy-safe HTTP exception handlers on the FastAPI app."""

    @app.exception_handler(PatientNotFoundError)
    async def handle_patient_not_found(
        _request: Request,
        _exc: PatientNotFoundError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={
                "error": "patient_not_found",
                "detail": "No patient record matches the requested subject_id.",
            },
        )

    @app.exception_handler(LLMServiceError)
    async def handle_llm_error(
        _request: Request,
        exc: LLMServiceError,
    ) -> JSONResponse:
        logger.warning("Local LLM service error (%s).", exc.code)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "error": exc.code,
                "detail": str(exc),
            },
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
            content={
                "error": "validation_error",
                "detail": "One or more request parameters failed validation.",
                "fields": safe_errors,
            },
        )

    @app.exception_handler(SQLAlchemyError)
    async def handle_db_error(
        _request: Request,
        exc: SQLAlchemyError,
    ) -> JSONResponse:
        logger.error("Database operation failed (%s).", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "error": "database_error",
                "detail": "A local database error occurred while serving this request.",
            },
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(
        _request: Request,
        exc: HTTPException,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": "http_error",
                "detail": str(exc.detail),
            },
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(
        _request: Request,
        exc: Exception,
    ) -> JSONResponse:
        logger.error("Unhandled internal error (%s).", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "internal_server_error",
                "detail": "An unexpected internal error occurred.",
            },
        )
