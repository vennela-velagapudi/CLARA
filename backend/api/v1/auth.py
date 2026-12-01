"""Clinician authentication and session management API routes (Phase 6A)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session_dep
from backend.core.config import AppSettings, get_app_settings
from backend.core.security import AuthContext, get_current_user
from backend.schemas.auth import (
    AuthenticatedUserResponse,
    ChangePasswordRequest,
    LoginRequest,
    LogoutResponse,
    PasswordChangeResponse,
    RefreshTokenRequest,
    TokenPairResponse,
)
from backend.services.auth_service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _apply_no_store_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def _extract_client_metadata(request: Request) -> tuple[str | None, str | None]:
    ip_address = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    return ip_address, user_agent


@router.post(
    "/login",
    response_model=TokenPairResponse,
    summary="Authenticate a clinician account and issue access + refresh tokens",
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> TokenPairResponse:
    _apply_no_store_headers(response)
    ip_address, user_agent = _extract_client_metadata(request)
    service = AuthService(db=db, settings=settings)
    return service.login(
        email=str(payload.email),
        password=payload.password,
        ip_address=ip_address,
        user_agent=user_agent,
    )


@router.post(
    "/refresh",
    response_model=TokenPairResponse,
    summary="Rotate a single-use refresh token and issue a fresh token pair",
)
def refresh_tokens(
    payload: RefreshTokenRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> TokenPairResponse:
    _apply_no_store_headers(response)
    ip_address, user_agent = _extract_client_metadata(request)
    service = AuthService(db=db, settings=settings)
    return service.refresh(
        refresh_token=payload.refresh_token,
        ip_address=ip_address,
        user_agent=user_agent,
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke the caller's current authentication session",
)
def logout(
    response: Response,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> LogoutResponse:
    _apply_no_store_headers(response)
    service = AuthService(db=db, settings=settings)
    return service.logout(auth_ctx=auth_ctx)


@router.post(
    "/logout-all",
    response_model=LogoutResponse,
    summary="Revoke all active authentication sessions for the current clinician",
)
def logout_all(
    response: Response,
    auth_ctx: AuthContext = Depends(get_current_user),
    db: Session = Depends(get_db_session_dep),
    settings: AppSettings = Depends(get_app_settings),
) -> LogoutResponse:
    _apply_no_store_headers(response)
    service = AuthService(db=db, settings=settings)
    return service.logout_all(auth_ctx=auth_ctx)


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
