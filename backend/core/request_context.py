"""Per-request correlation ID and safe client metadata context (Phase 6E).

Uses `contextvars` so security middleware, service-layer audit writers, rate limiters,
and exception handlers share the exact `X-Request-ID` and sanitized client metadata
without leaking raw headers or clinical payloads.
"""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar, Token
from dataclasses import dataclass

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


@dataclass(frozen=True)
class RequestContextData:
    """Safe, non-clinical metadata associated with the current HTTP request."""

    request_id: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    method: str | None = None
    path: str | None = None


_REQUEST_CONTEXT: ContextVar[RequestContextData] = ContextVar(
    "clara_request_context",
    default=RequestContextData(),
)
_RATE_LIMIT_HEADERS_BAG: ContextVar[dict[str, str] | None] = ContextVar(
    "clara_rate_limit_headers_bag",
    default=None,
)


def normalize_request_id(raw_value: str | None) -> str:
    """Accept a valid caller-supplied correlation ID or generate a fresh UUID4."""
    if raw_value:
        candidate = raw_value.strip()
        if _SAFE_REQUEST_ID_RE.match(candidate):
            return candidate
    return str(uuid.uuid4())


def sanitize_user_agent(raw_value: str | None, *, max_length: int = 256) -> str | None:
    """Remove control characters and cap length for safe persistence."""
    if not raw_value:
        return None
    cleaned = _CONTROL_CHARS_RE.sub(" ", raw_value).strip()
    return cleaned[:max_length] if cleaned else None


def sanitize_ip_address(raw_value: str | None, *, max_length: int = 64) -> str | None:
    """Normalize client IP address string without accepting arbitrary header blobs."""
    if not raw_value:
        return None
    cleaned = _CONTROL_CHARS_RE.sub("", raw_value).strip()
    return cleaned[:max_length] if cleaned else None


def set_request_context(data: RequestContextData) -> Token[RequestContextData]:
    """Bind safe request context for the current async/thread execution context."""
    return _REQUEST_CONTEXT.set(data)


def reset_request_context(token: Token[RequestContextData]) -> None:
    """Restore previous request context after the request completes."""
    _REQUEST_CONTEXT.reset(token)


def get_request_context() -> RequestContextData:
    """Return the active RequestContextData (empty fields outside an HTTP request)."""
    return _REQUEST_CONTEXT.get()


def get_request_id() -> str | None:
    """Return the active request correlation ID if inside a request lifecycle."""
    return _REQUEST_CONTEXT.get().request_id


def set_rate_limit_headers_bag(bag: dict[str, str]) -> Token[dict[str, str] | None]:
    """Bind a per-request mutable dict so rate-limit headers survive HTTPException responses."""
    return _RATE_LIMIT_HEADERS_BAG.set(bag)


def reset_rate_limit_headers_bag(token: Token[dict[str, str] | None]) -> None:
    """Reset the per-request rate-limit header bag."""
    _RATE_LIMIT_HEADERS_BAG.reset(token)


def record_rate_limit_headers(headers: dict[str, str]) -> None:
    """Record rate-limit telemetry headers into the current request bag if active."""
    bag = _RATE_LIMIT_HEADERS_BAG.get()
    if bag is not None:
        bag.update(headers)
