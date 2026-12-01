"""ASGI security headers and request correlation middleware (Phase 6E).

Responsibilities:
- Propagates or generates `X-Request-ID` on every request and response.
- Stores safe non-clinical request context (`request_id`, `ip_address`, `user_agent`,
  `method`, `path`) in `contextvars` for service-layer auditing and error responses.
- Applies defensive HTTP security headers across all responses:
  - `X-Content-Type-Options: nosniff`
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: strict-origin-when-cross-origin`
  - `Permissions-Policy: camera=(), microphone=(), geolocation=(), payment=()`
  - `Content-Security-Policy` (strict `default-src 'none'` on API routes; dev-safe for `/docs`)
  - `Strict-Transport-Security` ONLY in non-development HTTPS deployments (never local HTTP dev)
  - `Cache-Control: no-store` + `Pragma: no-cache` on auth, clinical, admin, and security routes.
"""

from __future__ import annotations

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.core.config import AppSettings
from backend.core.request_context import (
    RequestContextData,
    normalize_request_id,
    reset_rate_limit_headers_bag,
    reset_request_context,
    sanitize_ip_address,
    sanitize_user_agent,
    set_rate_limit_headers_bag,
    set_request_context,
)

_SENSITIVE_PATH_PREFIXES: tuple[str, ...] = (
    "/api/v1/auth",
    "/api/v1/patients",
    "/api/v1/admin",
    "/api/v1/security",
)

_DEV_DOCS_PATHS: frozenset[str] = frozenset({"/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"})

API_STRICT_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
DEV_DOCS_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "frame-ancestors 'none'; base-uri 'self'"
)
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=()"


class SecurityHeadersAndRequestIdMiddleware:
    """Pure ASGI middleware applying request correlation and defensive HTTP security headers."""

    def __init__(self, app: ASGIApp, *, settings: AppSettings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        raw_headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        request_id = normalize_request_id(raw_headers.get("x-request-id"))
        client = scope.get("client")
        ip_address = sanitize_ip_address(client[0] if client else None)
        user_agent = sanitize_user_agent(raw_headers.get("user-agent"))
        method = str(scope.get("method", "")).upper() or None
        path = str(scope.get("path", "")) or "/"
        scheme = str(scope.get("scheme", "http")).lower()
        forwarded_proto = raw_headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
        is_https = scheme == "https" or forwarded_proto == "https"

        ctx_token = set_request_context(
            RequestContextData(
                request_id=request_id,
                ip_address=ip_address,
                user_agent=user_agent,
                method=method,
                path=path,
            )
        )
        rl_headers_bag: dict[str, str] = {}
        rl_token = set_rate_limit_headers_bag(rl_headers_bag)

        is_sensitive_path = any(path.startswith(prefix) for prefix in _SENSITIVE_PATH_PREFIXES)
        is_dev_docs = self.settings.is_local_dev_env and path in _DEV_DOCS_PATHS
        csp_value = DEV_DOCS_CSP if is_dev_docs else API_STRICT_CSP
        emit_hsts = (
            (not self.settings.is_local_dev_env)
            and is_https
            and self.settings.security_hsts_max_age > 0
        )

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                headers["Permissions-Policy"] = PERMISSIONS_POLICY
                headers["Content-Security-Policy"] = csp_value

                if emit_hsts:
                    headers["Strict-Transport-Security"] = (
                        f"max-age={self.settings.security_hsts_max_age}; includeSubDomains"
                    )

                if is_sensitive_path:
                    headers["Cache-Control"] = "no-store"
                    headers["Pragma"] = "no-cache"

                for key, val in rl_headers_bag.items():
                    if key not in headers:
                        headers[key] = val

            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            reset_rate_limit_headers_bag(rl_token)
            reset_request_context(ctx_token)
