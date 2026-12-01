"""Phase 6D backend test suite for HttpOnly refresh cookies, CSRF protection, and Origin checks."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.auth_crypto import hash_password
from backend.core.config import AppSettings
from backend.db.models import Base, DoctorPatientAssignment, Patient, User
from backend.main import create_app

TEST_JWT_SECRET = "clara-phase6d-cookie-csrf-synthetic-secret-32chars!!"
STRONG_PW = "ClaraCookie!2026#Secure9"


def _build_cookie_app(*, app_env: str = "test", cookie_secure: bool | None = None):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    sf = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    with sf() as db:
        db.add(
            Patient(
                subject_id=91001,
                gender="F",
                anchor_age=55,
                anchor_year=2150,
                anchor_year_group="2014 - 2016",
            )
        )
        doc = User(
            email="dr.cookie@hospital.org",
            full_name="Dr. Cookie Tester",
            password_hash=hash_password(STRONG_PW),
            role="doctor",
            department="Internal Medicine",
            is_active=True,
        )
        db.add(doc)
        db.flush()
        db.add(
            DoctorPatientAssignment(
                doctor_user_id=doc.user_id,
                subject_id=91001,
                is_active=True,
            )
        )
        db.commit()

    settings = AppSettings(
        app_env=app_env,
        api_auth_enabled=True,
        jwt_secret_key=TEST_JWT_SECRET,
        cors_origins_raw="http://localhost:3000,http://127.0.0.1:3000",
        auth_cookie_secure=cookie_secure,
    )
    app = create_app(settings=settings, db_engine=engine)
    return app, engine, settings


def test_01_login_sets_httponly_refresh_and_csrf_cookies_without_json_refresh_token() -> None:
    app, engine, _settings = _build_cookie_app(app_env="test")
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.cookie@hospital.org", "password": STRONG_PW},
                headers={"Origin": "http://127.0.0.1:3000"},
            )
            assert resp.status_code == 200
            body = resp.json()
            assert "refresh_token" not in body
            assert body["access_token"]
            assert body["csrf_token"]

            set_cookies = resp.headers.get_list("set-cookie")
            refresh_hdr = next(h for h in set_cookies if h.startswith("clara_refresh_token="))
            csrf_hdr = next(h for h in set_cookies if h.startswith("clara_csrf_token="))

            assert "httponly" in refresh_hdr.lower()
            assert "samesite=lax" in refresh_hdr.lower()
            assert "path=/api/v1/auth" in refresh_hdr.lower()
            assert "httponly" not in csrf_hdr.lower()
            assert "samesite=lax" in csrf_hdr.lower()
            assert "path=/" in csrf_hdr.lower()
    finally:
        engine.dispose()

    # Verify production sets `Secure` flag on both cookies
    prod_app, prod_engine, _ps = _build_cookie_app(app_env="production", cookie_secure=True)
    try:
        with TestClient(prod_app, base_url="https://clara.hospital.org") as pclient:
            presp = pclient.post(
                "/api/v1/auth/login",
                json={"email": "dr.cookie@hospital.org", "password": STRONG_PW},
            )
            assert presp.status_code == 200
            for hdr in presp.headers.get_list("set-cookie"):
                assert "secure" in hdr.lower()
    finally:
        prod_engine.dispose()


def test_02_csrf_and_origin_validation_on_refresh_logout_and_login() -> None:
    app, engine, _settings = _build_cookie_app()
    try:
        with TestClient(app) as client:
            # Disallowed origin rejected even on login
            bad_origin_login = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.cookie@hospital.org", "password": STRONG_PW},
                headers={"Origin": "https://evil.attacker.org"},
            )
            assert bad_origin_login.status_code == 403

            # Legitimate login
            login_resp = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.cookie@hospital.org", "password": STRONG_PW},
                headers={"Origin": "http://127.0.0.1:3000"},
            )
            assert login_resp.status_code == 200
            csrf = login_resp.json()["csrf_token"]
            access = login_resp.json()["access_token"]

            # Missing X-CSRF-Token on refresh -> 403
            assert client.post("/api/v1/auth/refresh").status_code == 403
            # Wrong X-CSRF-Token on refresh -> 403
            assert client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": "wrong"}).status_code == 403
            # Disallowed Origin with valid CSRF -> 403
            assert client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf, "Origin": "https://evil.attacker.org"},
            ).status_code == 403
            # Disallowed Referer with valid CSRF -> 403
            assert client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf, "Referer": "https://evil.attacker.org/phish"},
            ).status_code == 403

            # Valid Origin + valid CSRF rotates cleanly
            ok_refresh = client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf, "Origin": "http://127.0.0.1:3000"},
            )
            assert ok_refresh.status_code == 200
            new_csrf = ok_refresh.json()["csrf_token"]
            new_access = ok_refresh.json()["access_token"]

            # Missing CSRF on cookie-backed logout -> 403
            assert client.post(
                "/api/v1/auth/logout",
                headers={"Authorization": f"Bearer {new_access}"},
            ).status_code == 403

            # Valid logout clears cookies and revokes session
            ok_logout = client.post(
                "/api/v1/auth/logout",
                headers={
                    "Authorization": f"Bearer {new_access}",
                    "X-CSRF-Token": new_csrf,
                    "Origin": "http://127.0.0.1:3000",
                },
            )
            assert ok_logout.status_code == 200
            assert ok_logout.json()["revoked_sessions"] == 1
            logout_cookies = " ".join(ok_logout.headers.get_list("set-cookie")).lower()
            assert "clara_refresh_token=" in logout_cookies and "max-age=0" in logout_cookies
            assert "clara_csrf_token=" in logout_cookies

            # Both old & new access tokens rejected after logout
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code == 401
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_access}"}).status_code == 401
    finally:
        engine.dispose()


def test_03_missing_cookie_and_expired_jwt_logout_and_fail_closed_cookie_config() -> None:
    app, engine, _settings = _build_cookie_app()
    try:
        with TestClient(app) as client:
            # Missing refresh cookie with matching CSRF cookie -> 401 and cookies cleared
            client.cookies.set("clara_csrf_token", "dummy-csrf", path="/")
            miss_resp = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": "dummy-csrf"})
            assert miss_resp.status_code == 401
            assert "max-age=0" in " ".join(miss_resp.headers.get_list("set-cookie")).lower()

            # Logout still works via valid refresh cookie + CSRF even if Bearer access JWT is absent/expired
            login_resp = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.cookie@hospital.org", "password": STRONG_PW},
            )
            csrf = login_resp.json()["csrf_token"]
            access = login_resp.json()["access_token"]
            cookie_only_logout = client.post(
                "/api/v1/auth/logout",
                headers={"X-CSRF-Token": csrf},
            )
            assert cookie_only_logout.status_code == 200
            assert cookie_only_logout.json()["revoked_sessions"] == 1
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {access}"}).status_code == 401
    finally:
        engine.dispose()

    # Fail closed in production if AUTH_COOKIE_SECURE=false or CORS wildcard '*'
    with pytest.raises(RuntimeError, match="AUTH_COOKIE_SECURE=false"):
        create_app(
            settings=AppSettings(
                app_env="production",
                api_auth_enabled=True,
                jwt_secret_key=TEST_JWT_SECRET,
                auth_cookie_secure=False,
            )
        )
    with pytest.raises(RuntimeError, match="Wildcard"):
        create_app(
            settings=AppSettings(
                app_env="development",
                CORS_ORIGINS="*",
            )
        )
