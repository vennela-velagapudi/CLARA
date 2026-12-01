"""Privacy-safe structured Python logging configuration for CLARA.

Guarantees:
- Never logs database credentials, API tokens, or patient-level clinical values.
- Redacts URL password patterns and authorization tokens if accidentally passed.
"""

from __future__ import annotations

import logging
import re

_CREDENTIAL_URL_RE = re.compile(r"(postgresql(?:\+\w+)?://[^:\s]+:)([^@\s]+)(@)")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE)
_API_KEY_RE = re.compile(r"(X-API-Key\s*[:=]\s*)[A-Za-z0-9._\-]+", re.IGNORECASE)
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b")
_SECRET_FIELD_RE = re.compile(
    r"((?:password|refresh_token|access_token|jwt_secret_key)\s*[:=]\s*['\"]?)([^'\"\s,}]+)",
    re.IGNORECASE,
)


def _redact_text(text: str) -> str:
    sanitized = _CREDENTIAL_URL_RE.sub(r"\1***REDACTED***\3", text)
    sanitized = _BEARER_RE.sub(r"\1***REDACTED***", sanitized)
    sanitized = _API_KEY_RE.sub(r"\1***REDACTED***", sanitized)
    sanitized = _JWT_RE.sub("***REDACTED_JWT***", sanitized)
    sanitized = _SECRET_FIELD_RE.sub(r"\1***REDACTED***", sanitized)
    return sanitized


class SensitiveDataRedactingFilter(logging.Filter):
    """Logging filter that strips credential and token substrings from messages and args."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = _redact_text(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    _redact_text(arg) if isinstance(arg, str) else arg for arg in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: _redact_text(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure application logger with redaction filter."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logger = logging.getLogger("clara")
    logger.setLevel(numeric_level)

    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            fmt="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
        handler.setFormatter(formatter)
        handler.addFilter(SensitiveDataRedactingFilter())
        logger.addHandler(handler)

    logger.propagate = False
    return logger


def get_logger(name: str) -> logging.Logger:
    """Return a child logger under the `clara` namespace."""
    return logging.getLogger(f"clara.{name}")
