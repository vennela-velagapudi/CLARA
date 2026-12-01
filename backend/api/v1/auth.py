"""Clinician authentication and HttpOnly refresh-cookie session API routes (Phases 6A + 6D)."""

from __future__ import annotations

import hmac
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep
from backend.core.config import AppSettings, get_app_settings
from backend.core.rate_limit import (
    enforce_login_rate_limits,
    rate_limit_password_change,
    rate_limit_refresh,
    rate_limit_register,
)
from backend.core.request_context import get_request_id
from backend.core.security import AuthContext, _authenticate_jwt_bearer, _extract_bearer_token, get_current_user
from backend.schemas.auth import (
    AuthenticatedUserResponse,
    ChangePasswordRequest,
    DoctorRegisterRequest,
    LoginRequest,
    LogoutResponse,
    PasswordChangeResponse,
    TokenPairResponse,
)
from backend.services.audit_service import AuditService
from backend.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _apply_no_store_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def _extract_client_metadata(request: Request) -> tuple[str | None, str | None]:
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    return ip_address, user_agent


def _extract_origin_from_url(url_value: str) -> str | None:
    parsed = urlparse(url_value.strip())
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}".lower()
    return None


def _verify_origin(request: Request, settings: AppSettings) -> None:
    """Validate browser Origin/Referer against explicit CORS_ORIGINS allowlist."""
    allowed = {o.lower().rstrip("/") for o in settings.cors_origins}
    origin = request.headers.get("origin")
    if origin is not None:
        normalized = _extract_origin_from_url(origin)
        if not normalized or normalized not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Request origin is not permitted for cookie-authenticated endpoints.",
            )
        return

    referer = request.headers.get("referer")
    if referer is not None:
        normalized = _extract_origin_from_url(referer)
        if not normalized or normalized not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Request referer origin is not permitted for cookie-authenticated endpoints.",
            )


def _verify_double_submit_csrf(request: Request, settings: AppSettings) -> None:
    """Verify Origin/Referer and constant-time double-submit CSRF cookie vs `X-CSRF-Token` header."""
    _verify_origin(request, settings)
    cookie_csrf = (request.cookies.get(settings.auth_csrf_cookie_name) or "").strip()
    header_csrf = (request.headers.get("x-csrf-token") or "").strip()
    if not cookie_csrf or not header_csrf or not hmac.compare_digest(cookie_csrf, header_csrf):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing or invalid CSRF token.",
        )


def _set_auth_cookies(
    response: Response,
    *,
    refresh_token: str,
    csrf_token: str,
    settings: AppSettings,
) -> None:
    max_age = settings.refresh_token_expire_days * 86400
    response.set_cookie(
        key=settings.auth_refresh_cookie_name,
        value=refresh_token,
        max_age=max_age,
        path=settings.auth_cookie_path,
        secure=settings.effective_cookie_secure,
        httponly=True,
        samesite=settings.effective_cookie_samesite,  # type: ignore[arg-type]
    )
    response.set_cookie(
        key=settings.auth_csrf_cookie_name,
        value=csrf_token,
        max_age=max_age,
        path="/",
        secure=settings.effective_cookie_secure,
        httponly=False,
        samesite=settings.effective_cookie_samesite,  # type: ignore[arg-type]
    )


def _clear_auth_cookies(response: Response, settings: AppSettings) -> None:
    response.delete_cookie(
        key=settings.auth_refresh_cookie_name,
        path=settings.auth_cookie_path,
        secure=settings.effective_cookie_secure,
        httponly=True,
        samesite=settings.effective_cookie_samesite,  # type: ignore[arg-type]
    )
    response.delete_cookie(
        key=settings.auth_csrf_cookie_name,
        path="/",
        secure=settings.effective_cookie_secure,
        httponly=False,
        samesite=settings.effective_cookie_samesite,  # type: ignore[arg-type]
    )


@router.post(
    "/register",
    response_model=TokenPairResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_register)],
    summary="Self-register a doctor account (doctor role only), assign demo cohort patients, and issue secure session cookies",
)
def register_doctor(
    payload: DoctorRegisterRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> TokenPairResponse:
    _apply_no_store_headers(response)
    _verify_origin(request, settings)
    ip_address, user_agent = _extract_client_metadata(request)
    service = AuthService(db=db, settings=settings)
    issued = service.register_doctor(
        full_name=payload.full_name,
        email=str(payload.email),
        password=payload.password,
        department=payload.department,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _set_auth_cookies(
        response,
        refresh_token=issued.refresh_token,
        csrf_token=issued.csrf_token,
        settings=settings,
    )
    return issued.response


@router.post(
    "/login",
    response_model=TokenPairResponse,
    summary="Authenticate a clinician, issue short-lived Bearer JWT, and set HttpOnly refresh + CSRF cookies",
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> TokenPairResponse:
    _apply_no_store_headers(response)
    _verify_origin(request, settings)
    enforce_login_rate_limits(
        request=request,
        response=response,
        email=str(payload.email),
        db=db,
        settings=settings,
    )
    ip_address, user_agent = _extract_client_metadata(request)
    service = AuthService(db=db, settings=settings)
    issued = service.login(
        email=str(payload.email),
        password=payload.password,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    _set_auth_cookies(
        response,
        refresh_token=issued.refresh_token,
        csrf_token=issued.csrf_token,
        settings=settings,
    )
    return issued.response


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
    dependencies=[Depends(rate_limit_refresh)],
    summary="Rotate single-use HttpOnly refresh cookie (CSRF + Origin verified) and issue fresh access token",
)
def refresh_tokens(
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> TokenPairResponse:
    _apply_no_store_headers(response)
    _verify_double_submit_csrf(request, settings)

    refresh_cookie = (request.cookies.get(settings.auth_refresh_cookie_name) or "").strip()
    if not refresh_cookie:
        AuditService(db=db, settings=settings).record_event(
            action="auth.refresh.failure",
            resource_type="auth_session",
            outcome="failure",
            http_status=status.HTTP_401_UNAUTHORIZED,
            details={"reason": "missing_cookie"},
            critical=True,
        )
        content: dict[str, object] = {
            "error": "http_error",
            "detail": "Missing refresh session cookie.",
        }
        req_id = get_request_id()
        if req_id:
            content["request_id"] = req_id
        err_resp = JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content=content,
            headers={
                "Cache-Control": "no-store",
                "Pragma": "no-cache",
                "WWW-Authenticate": "Bearer",
            },
        )
        _clear_auth_cookies(err_resp, settings)
        return err_resp  # type: ignore[return-value]

    ip_address, user_agent = _extract_client_metadata(request)
    service = AuthService(db=db, settings=settings)
    try:
        issued = service.refresh(
            refresh_token=refresh_cookie,
            ip_address=ip_address,
            user_agent=user_agent,
        )
    except HTTPException as exc:
        if exc.status_code == status.HTTP_401_UNAUTHORIZED:
            err_content: dict[str, object] = {"error": "http_error", "detail": exc.detail}
            req_id = get_request_id()
            if req_id:
                err_content["request_id"] = req_id
            err_resp = JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content=err_content,
                headers={
                    "Cache-Control": "no-store",
                    "Pragma": "no-cache",
                    "WWW-Authenticate": "Bearer",
                },
            )
            _clear_auth_cookies(err_resp, settings)
            return err_resp  # type: ignore[return-value]
        raise

    _set_auth_cookies(
        response,
        refresh_token=issued.refresh_token,
        csrf_token=issued.csrf_token,
        settings=settings,
    )
    return issued.response


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke the caller's current authentication session and clear HttpOnly refresh + CSRF cookies",
)
def logout(
    request: Request,
    response: Response,
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> LogoutResponse:
    _apply_no_store_headers(response)
    _verify_origin(request, settings)

    refresh_cookie = (request.cookies.get(settings.auth_refresh_cookie_name) or "").strip()
    csrf_cookie = (request.cookies.get(settings.auth_csrf_cookie_name) or "").strip()
    if refresh_cookie or csrf_cookie:
        _verify_double_submit_csrf(request, settings)

    auth_ctx: AuthContext | None = None
    bearer = _extract_bearer_token(authorization)
    if bearer and settings.has_valid_jwt_secret:
        try:
            auth_ctx = _authenticate_jwt_bearer(bearer, db=db, settings=settings)
        except HTTPException:
            # Allow logout via valid refresh cookie even if short-lived access JWT already expired
            if not refresh_cookie:
                raise

    if auth_ctx is None and not refresh_cookie:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials required to log out.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    service = AuthService(db=db, settings=settings)
    result = service.logout(auth_ctx=auth_ctx, refresh_token=refresh_cookie or None)
    _clear_auth_cookies(response, settings)
    return result


@router.post(
    "/logout-all",
    response_model=LogoutResponse,
    summary="Revoke all active authentication sessions for the current clinician and clear cookies",
)
def logout_all(
    request: Request,
    response: Response,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> LogoutResponse:
    _apply_no_store_headers(response)
    _verify_origin(request, settings)
    if request.cookies.get(settings.auth_refresh_cookie_name) or request.cookies.get(
        settings.auth_csrf_cookie_name
    ):
        _verify_double_submit_csrf(request, settings)

    service = AuthService(db=db, settings=settings)
    result = service.logout_all(auth_ctx=auth_ctx)
    _clear_auth_cookies(response, settings)
    return result


@router.get(
    "/me",
    response_model=AuthenticatedUserResponse,
    summary="Return the authenticated clinician's non-sensitive account profile",
)
def get_me(
    response: Response,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> AuthenticatedUserResponse:
    _apply_no_store_headers(response)
    service = AuthService(db=db, settings=settings)
    return service.get_profile(auth_ctx=auth_ctx)


@router.post(
    "/change-password",
    response_model=PasswordChangeResponse,
    dependencies=[Depends(rate_limit_password_change)],
    summary="Verify current password, rotate to a strong Argon2id password, and revoke other sessions",
)
def change_password(
    payload: ChangePasswordRequest,
    response: Response,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> PasswordChangeResponse:
    _apply_no_store_headers(response)
    service = AuthService(db=db, settings=settings)
    return service.change_password(
        auth_ctx=auth_ctx,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
