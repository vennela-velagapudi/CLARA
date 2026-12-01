"""Phase 6A comprehensive unit and API integration tests for clinician authentication.

Covers:
1. Argon2id password hashing and password-strength policy validation
2. Successful login, `/auth/me`, and Bearer JWT protection on clinical routes
3. Generic login failures for wrong password, unknown account, and inactive account
4. JWT expiry, tampered signature, algorithm confusion (`none`), issuer/audience, and invalid token type
5. Single-use refresh-token rotation and immediate old-session invalidation
6. Refresh-token replay detection and whole-token-family revocation
7. Logout and logout-all session revocation
8. Failed-login tracking, temporary account lockout, and lockout expiry recovery
9. Inactive account rejection across login, `/me`, clinical routes, and `/refresh`
10. Password change verification, policy enforcement, and revocation of other active sessions
11. Production fail-closed startup guards and log/config secret redaction
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.auth_crypto import (
    PasswordPolicyError,
    hash_password,
    hash_refresh_token,
    validate_password_strength,
    verify_password,
)
from backend.core.config import AppSettings
from backend.core.logging import SensitiveDataRedactingFilter
from backend.db.models import AuthSession, Base, DoctorPatientAssignment, Patient, User
from backend.main import create_app

TEST_JWT_SECRET = "clara-phase6a-synthetic-signing-secret-9f8e7d6c5b4a3210!"
STRONG_PASSWORD = "ClaraClinician!2026#Secure"
STRONG_PASSWORD_2 = "UpdatedClinician!2026#Rotate9"


def _build_auth_test_app(
    *,
    max_failed_logins: int = 5,
    lockout_minutes: int = 15,
    access_expire_minutes: int = 15,
    app_env: str = "test",
):
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    with session_factory() as db:
        db.add(
            Patient(
                subject_id=90001,
                gender="F",
                anchor_age=58,
                anchor_year=2150,
                anchor_year_group="2014 - 2016",
            )
        )
        clara = User(
            email="dr.clara@hospital.org",
            full_name="Dr. Clara Rivera",
            password_hash=hash_password(STRONG_PASSWORD),
            role="doctor",
            department="Internal Medicine",
            is_active=True,
        )
        db.add(clara)
        db.add(
            User(
                email="inactive.doc@hospital.org",
                full_name="Dr. Inactive User",
                password_hash=hash_password(STRONG_PASSWORD),
                role="doctor",
                department="Cardiology",
                is_active=False,
            )
        )
        db.flush()
        db.add(
            DoctorPatientAssignment(
                doctor_user_id=clara.user_id,
                subject_id=90001,
                is_active=True,
            )
        )
        db.commit()

    settings = AppSettings(
        app_env=app_env,
        api_auth_enabled=True,
        api_auth_token="",
        jwt_secret_key=TEST_JWT_SECRET,
        jwt_algorithm="HS256",
        jwt_issuer="clara-test-issuer",
        jwt_audience="clara-test-client",
        access_token_expire_minutes=access_expire_minutes,
        refresh_token_expire_days=7,
        auth_max_failed_logins=max_failed_logins,
        auth_lockout_minutes=lockout_minutes,
        allow_external_llm=False,
    )
    app = create_app(settings=settings, db_engine=engine)
    return app, engine, session_factory, settings


# ==============================================================================
# 1. Argon2id Password Hashing & Password-Strength Policy
# ==============================================================================


def test_01_argon2id_hashing_and_password_policy() -> None:
    hashed_a = hash_password(STRONG_PASSWORD)
    hashed_b = hash_password(STRONG_PASSWORD)

    assert hashed_a.startswith("$argon2id$")
    assert STRONG_PASSWORD not in hashed_a
    assert hashed_a != hashed_b  # unique random salt per hash
    assert verify_password(STRONG_PASSWORD, hashed_a) is True
    assert verify_password("WrongPassword!2026", hashed_a) is False

    weak_passwords = [
        "Short!1a",                  # too short (<12)
        "alllowercase1234!",         # missing uppercase
        "ALLUPPERCASE1234!",         # missing lowercase
        "NoDigitsHere!!AA",          # missing digit
        "NoSpecialChars1234",        # missing special char
        " LeadingSpace!123Aa",       # leading whitespace
    ]
    for weak in weak_passwords:
        with pytest.raises(PasswordPolicyError):
            validate_password_strength(weak)


# ==============================================================================
# 2. Successful Login, `/auth/me`, and Protected Clinical Routes
# ==============================================================================


def test_02_successful_login_me_and_protected_clinical_route() -> None:
    app, engine, session_factory, _settings = _build_auth_test_app()
    try:
        with TestClient(app) as client:
            # Clinical route blocked before login
            unauth_resp = client.get("/api/v1/patients")
            assert unauth_resp.status_code == 401

            # Case-insensitive email normalization during login
            login_resp = client.post(
                "/api/v1/auth/login",
                json={"email": "DR.CLARA@Hospital.Org", "password": STRONG_PASSWORD},
            )
            assert login_resp.status_code == 200
            assert login_resp.headers.get("cache-control") == "no-store"
            body = login_resp.json()
            assert body["token_type"] == "bearer"
            assert body["expires_in"] == 900
            assert body["user"]["email"] == "dr.clara@hospital.org"
            assert body["user"]["role"] == "doctor"
            assert "password_hash" not in body["user"]

            # Verify refresh token is NOT in JSON and is stored ONLY as SHA-256 hash in auth_sessions
            assert "refresh_token" not in body
            refresh_cookie = login_resp.cookies.get("clara_refresh_token")
            csrf_cookie = login_resp.cookies.get("clara_csrf_token")
            assert refresh_cookie and len(refresh_cookie) >= 32
            assert csrf_cookie == body["csrf_token"]
            with session_factory() as db:
                sess = db.get(AuthSession, body["session_id"])
                assert sess is not None
                assert sess.refresh_token_hash == hash_refresh_token(refresh_cookie)
                assert sess.refresh_token_hash != refresh_cookie
                assert sess.revoked_at is None

            auth_headers = {"Authorization": f"Bearer {body['access_token']}"}

            # /auth/me returns clinician profile
            me_resp = client.get("/api/v1/auth/me", headers=auth_headers)
            assert me_resp.status_code == 200
            me_body = me_resp.json()
            assert me_body["email"] == "dr.clara@hospital.org"
            assert me_body["full_name"] == "Dr. Clara Rivera"
            assert "password_hash" not in me_body

            # Clinical route succeeds with Bearer JWT
            patients_resp = client.get("/api/v1/patients", headers=auth_headers)
            assert patients_resp.status_code == 200
            assert len(patients_resp.json()["items"]) == 1
    finally:
        engine.dispose()


# ==============================================================================
# 3. Generic Login Failures (No Account Enumeration)
# ==============================================================================


def test_03_incorrect_password_and_unknown_account_generic_error() -> None:
    app, engine, _sf, _settings = _build_auth_test_app()
    try:
        with TestClient(app) as client:
            wrong_pw = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": "NotTheRightPassword!1"},
            )
            unknown_user = client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@hospital.org", "password": "NotTheRightPassword!1"},
            )
            inactive_user = client.post(
                "/api/v1/auth/login",
                json={"email": "inactive.doc@hospital.org", "password": STRONG_PASSWORD},
            )

            assert wrong_pw.status_code == 401
            assert unknown_user.status_code == 401
            assert inactive_user.status_code == 401
            assert wrong_pw.json()["detail"] == "Invalid email or password."
            assert unknown_user.json()["detail"] == wrong_pw.json()["detail"]
            assert inactive_user.json()["detail"] == wrong_pw.json()["detail"]
    finally:
        engine.dispose()


# ==============================================================================
# 4. JWT Expiry, Signature, Algorithm Pinning & Token Type Validation
# ==============================================================================


def test_04_jwt_expiry_signature_algorithm_and_token_type_validation() -> None:
    app, engine, _sf, settings = _build_auth_test_app()
    try:
        with TestClient(app) as client:
            login_body = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            ).json()
            user_id = str(login_body["user"]["user_id"])
            session_id = login_body["session_id"]
            now = datetime.now(timezone.utc)

            base_claims = {
                "sub": user_id,
                "sid": session_id,
                "role": "doctor",
                "type": "access",
                "iss": settings.jwt_issuer,
                "aud": settings.jwt_audience,
                "iat": int(now.timestamp()),
                "nbf": int(now.timestamp()),
                "exp": int((now + timedelta(minutes=10)).timestamp()),
                "jti": str(uuid.uuid4()),
            }

            # a) Expired token
            expired_claims = {
                **base_claims,
                "iat": int((now - timedelta(minutes=20)).timestamp()),
                "nbf": int((now - timedelta(minutes=20)).timestamp()),
                "exp": int((now - timedelta(minutes=1)).timestamp()),
            }
            expired_tok = jwt.encode(expired_claims, TEST_JWT_SECRET, algorithm="HS256")
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {expired_tok}"}).status_code == 401

            # b) Invalid signature (signed with wrong key)
            bad_sig_tok = jwt.encode(base_claims, "different-secret-key-at-least-32-chars!!", algorithm="HS256")
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {bad_sig_tok}"}).status_code == 401

            # c) Algorithm confusion (`none`)
            none_alg_tok = jwt.encode(base_claims, "", algorithm="none")
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {none_alg_tok}"}).status_code == 401

            # d) Invalid token type (`refresh` instead of `access`)
            wrong_type_claims = {**base_claims, "type": "refresh"}
            wrong_type_tok = jwt.encode(wrong_type_claims, TEST_JWT_SECRET, algorithm="HS256")
            resp_type = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_type_tok}"})
            assert resp_type.status_code == 401
            assert "token type" in resp_type.json()["detail"].lower()

            # e) Wrong audience
            wrong_aud_tok = jwt.encode({**base_claims, "aud": "other-app"}, TEST_JWT_SECRET, algorithm="HS256")
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {wrong_aud_tok}"}).status_code == 401
    finally:
        engine.dispose()


# ==============================================================================
# 5. Refresh-Token Rotation & Old Access-Token Invalidation
# ==============================================================================


def test_05_refresh_token_rotation_and_old_access_invalidation() -> None:
    app, engine, session_factory, _settings = _build_auth_test_app()
    try:
        with TestClient(app) as client:
            login_resp = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            )
            login_body = login_resp.json()
            r1_cookie = login_resp.cookies.get("clara_refresh_token")
            csrf1 = login_body["csrf_token"]

            refresh_resp = client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf1},
            )
            assert refresh_resp.status_code == 200
            rotated = refresh_resp.json()
            r2_cookie = refresh_resp.cookies.get("clara_refresh_token")
            assert rotated["session_id"] != login_body["session_id"]
            assert r2_cookie and r2_cookie != r1_cookie
            assert rotated["access_token"] != login_body["access_token"]
            assert "refresh_token" not in rotated

            # Old session marked rotated and linked to new session in the same family
            with session_factory() as db:
                old_sess = db.get(AuthSession, login_body["session_id"])
                new_sess = db.get(AuthSession, rotated["session_id"])
                assert old_sess is not None and new_sess is not None
                assert old_sess.revoked_at is not None
                assert old_sess.revocation_reason == "rotated"
                assert old_sess.replaced_by_session_id == new_sess.session_id
                assert old_sess.token_family_id == new_sess.token_family_id

            # Old access token rejected; new access token accepted
            assert client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {login_body['access_token']}"},
            ).status_code == 401
            assert client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {rotated['access_token']}"},
            ).status_code == 200
    finally:
        engine.dispose()


# ==============================================================================
# 6. Refresh-Token Replay Detection & Whole Token-Family Revocation
# ==============================================================================


def test_06_refresh_token_replay_revokes_entire_token_family() -> None:
    app, engine, session_factory, _settings = _build_auth_test_app()
    try:
        with TestClient(app) as client:
            r1_resp = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            )
            s1 = r1_resp.json()
            r1_cookie = r1_resp.cookies.get("clara_refresh_token")
            csrf1 = s1["csrf_token"]
            assert r1_cookie

            # Legitimate client rotates R1 -> (A2, R2)
            r2_resp = client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf1},
            )
            assert r2_resp.status_code == 200
            s2 = r2_resp.json()
            r2_cookie = r2_resp.cookies.get("clara_refresh_token")
            csrf2 = s2["csrf_token"]
            assert r2_cookie

            # Attacker replays already-rotated R1 cookie
            client.cookies.set("clara_refresh_token", r1_cookie, path="/api/v1/auth")
            client.cookies.set("clara_csrf_token", csrf1, path="/")
            replay_resp = client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf1},
            )
            assert replay_resp.status_code == 401
            assert "reuse" in replay_resp.json()["detail"].lower()

            # Entire token family must now be revoked (including active S2!)
            with session_factory() as db:
                s2_row = db.get(AuthSession, s2["session_id"])
                assert s2_row is not None
                assert s2_row.revoked_at is not None
                assert s2_row.revocation_reason == "refresh_token_reuse_detected"

            # Both S2 access token and S2 refresh cookie immediately fail
            assert client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {s2['access_token']}"},
            ).status_code == 401
            client.cookies.set("clara_refresh_token", r2_cookie, path="/api/v1/auth")
            client.cookies.set("clara_csrf_token", csrf2, path="/")
            assert client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": csrf2},
            ).status_code == 401
    finally:
        engine.dispose()


# ==============================================================================
# 7. Logout & Logout-All Revoke Sessions Immediately
# ==============================================================================


def test_07_logout_and_logout_all_revoke_sessions_immediately() -> None:
    app, engine, _sf, _settings = _build_auth_test_app()
    try:
        with TestClient(app) as client:
            r1 = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            )
            s1 = r1.json()
            r1_cookie = r1.cookies.get("clara_refresh_token")
            csrf1 = s1["csrf_token"]
            assert r1_cookie

            r2 = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            )
            s2 = r2.json()
            csrf2 = s2["csrf_token"]

            # Logout S1 only (using S1 Bearer + matching CSRF header)
            logout_resp = client.post(
                "/api/v1/auth/logout",
                headers={
                    "Authorization": f"Bearer {s1['access_token']}",
                    "X-CSRF-Token": csrf2,
                },
            )
            assert logout_resp.status_code == 200
            assert logout_resp.json()["revoked_sessions"] == 1

            # S1 access and refresh both fail; S2 remains active
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {s1['access_token']}"}).status_code == 401
            client.cookies.clear()
            client.cookies.set("clara_refresh_token", r1_cookie, path="/api/v1/auth")
            client.cookies.set("clara_csrf_token", csrf1, path="/")
            assert client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": csrf1}).status_code == 401
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {s2['access_token']}"}).status_code == 200

            # Open S3, then logout-all from S2
            client.cookies.clear()
            r3 = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            )
            s3 = r3.json()
            csrf3 = s3["csrf_token"]
            logout_all_resp = client.post(
                "/api/v1/auth/logout-all",
                headers={
                    "Authorization": f"Bearer {s2['access_token']}",
                    "X-CSRF-Token": csrf3,
                },
            )
            assert logout_all_resp.status_code == 200
            assert logout_all_resp.json()["revoked_sessions"] == 2

            # Both S2 and S3 immediately rejected
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {s2['access_token']}"}).status_code == 401
            assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {s3['access_token']}"}).status_code == 401
    finally:
        engine.dispose()


# ==============================================================================
# 8. Failed-Login Tracking, Temporary Account Lockout & Recovery
# ==============================================================================


def test_08_account_lockout_after_failed_attempts_and_expiry_reset() -> None:
    app, engine, session_factory, _settings = _build_auth_test_app(
        max_failed_logins=3,
        lockout_minutes=15,
    )
    try:
        with TestClient(app) as client:
            for _ in range(2):
                r = client.post(
                    "/api/v1/auth/login",
                    json={"email": "dr.clara@hospital.org", "password": "WrongPassword!999"},
                )
                assert r.status_code == 401

            # 3rd failed login triggers temporary lockout (423 Locked)
            locked_resp = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": "WrongPassword!999"},
            )
            assert locked_resp.status_code == 423
            assert "locked" in locked_resp.json()["detail"].lower()

            # Even the correct password is blocked while locked
            blocked_good = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            )
            assert blocked_good.status_code == 423

            # Simulate lockout expiration in DB -> valid password succeeds and resets counter
            with session_factory() as db:
                user = db.execute(
                    select(User).where(User.email == "dr.clara@hospital.org")
                ).scalar_one()
                user.locked_until = datetime.now(timezone.utc) - timedelta(seconds=5)
                db.commit()

            recovered = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            )
            assert recovered.status_code == 200

            with session_factory() as db:
                user = db.execute(
                    select(User).where(User.email == "dr.clara@hospital.org")
                ).scalar_one()
                assert user.failed_login_attempts == 0
                assert user.locked_until is None
    finally:
        engine.dispose()


# ==============================================================================
# 9. Inactive Account Rejection Across Login, `/me`, Clinical Routes & Refresh
# ==============================================================================


def test_09_inactive_account_rejection() -> None:
    app, engine, session_factory, _settings = _build_auth_test_app()
    try:
        with TestClient(app) as client:
            session_body = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            ).json()

            # Deactivate account mid-session
            with session_factory() as db:
                user = db.execute(
                    select(User).where(User.email == "dr.clara@hospital.org")
                ).scalar_one()
                user.is_active = False
                db.commit()

            headers = {"Authorization": f"Bearer {session_body['access_token']}"}
            assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
            assert client.get("/api/v1/patients", headers=headers).status_code == 401
            assert client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": session_body["csrf_token"]},
            ).status_code == 401
            assert client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            ).status_code == 401
    finally:
        engine.dispose()


# ==============================================================================
# 10. Password Change Policy & Other-Session Revocation
# ==============================================================================


def test_10_change_password_policy_and_other_session_revocation() -> None:
    app, engine, _sf, _settings = _build_auth_test_app()
    try:
        with TestClient(app) as client:
            s1 = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            ).json()
            s2 = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            ).json()
            h1 = {"Authorization": f"Bearer {s1['access_token']}"}
            h2 = {"Authorization": f"Bearer {s2['access_token']}"}

            # Wrong current password
            assert client.post(
                "/api/v1/auth/change-password",
                headers=h1,
                json={"current_password": "WrongPassword!999", "new_password": STRONG_PASSWORD_2},
            ).status_code == 401

            # Weak new password
            assert client.post(
                "/api/v1/auth/change-password",
                headers=h1,
                json={"current_password": STRONG_PASSWORD, "new_password": "weakpassword123"},
            ).status_code == 422

            # Reusing same password rejected
            assert client.post(
                "/api/v1/auth/change-password",
                headers=h1,
                json={"current_password": STRONG_PASSWORD, "new_password": STRONG_PASSWORD},
            ).status_code == 400

            # Valid password rotation succeeds and revokes S2
            ok = client.post(
                "/api/v1/auth/change-password",
                headers=h1,
                json={"current_password": STRONG_PASSWORD, "new_password": STRONG_PASSWORD_2},
            )
            assert ok.status_code == 200
            assert ok.json()["revoked_other_sessions"] == 1

            # S2 revoked, S1 remains valid
            assert client.get("/api/v1/auth/me", headers=h2).status_code == 401
            assert client.get("/api/v1/auth/me", headers=h1).status_code == 200

            # Old password rejected, new password succeeds
            assert client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD},
            ).status_code == 401
            assert client.post(
                "/api/v1/auth/login",
                json={"email": "dr.clara@hospital.org", "password": STRONG_PASSWORD_2},
            ).status_code == 200
    finally:
        engine.dispose()


# ==============================================================================
# 11. Production Fail-Closed Startup & Logging / Public-Config Secret Redaction
# ==============================================================================


def test_11_production_fail_closed_startup_and_secret_redaction() -> None:
    # 1. Production with API_AUTH_ENABLED=false must fail closed
    with pytest.raises(RuntimeError, match="API_AUTH_ENABLED=false"):
        create_app(
            settings=AppSettings(
                app_env="production",
                api_auth_enabled=False,
                jwt_secret_key=TEST_JWT_SECRET,
            )
        )

    # 2. Production with missing JWT secret must fail closed
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        create_app(
            settings=AppSettings(
                app_env="production",
                api_auth_enabled=True,
                jwt_secret_key="",
            )
        )

    # 3. Production with short JWT secret must fail closed
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        create_app(
            settings=AppSettings(
                app_env="production",
                api_auth_enabled=True,
                jwt_secret_key="too-short-secret",
            )
        )

    # 4. Production with placeholder JWT secret must fail closed
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        create_app(
            settings=AppSettings(
                app_env="production",
                api_auth_enabled=True,
                jwt_secret_key="change_me_generate_32_plus_char_random_secret",
            )
        )

    # 5. Unsupported JWT algorithm must fail closed even in dev
    with pytest.raises(RuntimeError, match="Unsupported JWT_ALGORITHM"):
        create_app(
            settings=AppSettings(
                app_env="development",
                jwt_algorithm="none",
            )
        )

    # 6. Production with auth enabled + strong secret starts cleanly
    prod_settings = AppSettings(
        app_env="production",
        api_auth_enabled=True,
        jwt_secret_key=TEST_JWT_SECRET,
    )
    prod_app = create_app(settings=prod_settings)
    assert prod_app is not None
    public_cfg = prod_settings.safe_public_config()
    assert TEST_JWT_SECRET not in str(public_cfg)
    assert public_cfg["jwt_auth_configured"] is True

    # 7. Log redaction strips Bearer tokens, JWTs, X-API-Key, and secrets in msg + args
    redactor = SensitiveDataRedactingFilter()
    rec = logging.LogRecord(
        name="clara.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Auth header Bearer super.secret.token X-API-Key: myapikey123 %s",
        args=("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signature123456 password=MySecret123",),
        exc_info=None,
    )
    redactor.filter(rec)
    rendered = rec.getMessage()
    assert "super.secret.token" not in rendered
    assert "myapikey123" not in rendered
    assert "signature123456" not in rendered
    assert "MySecret123" not in rendered
    assert "***REDACTED***" in rendered


# ==============================================================================
# 12. Admin CLI Provisioning, Password Reset, Deactivation & No Public Signup
# ==============================================================================


def test_12_admin_cli_provisioning_password_reset_deactivation_and_no_public_signup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts.auth.seed_local_users import run_cli

    app, engine, session_factory, _settings = _build_auth_test_app()
    try:
        # 1. Verify public registration rejects missing fields / role injection and admin endpoint requires auth
        with TestClient(app) as client:
            assert client.post("/api/v1/auth/register", json={}).status_code == 422
            assert client.post("/api/v1/auth/signup", json={}).status_code == 404
            # Unauthorized account creation via admin endpoint is rejected
            assert client.post("/api/v1/admin/users", json={}).status_code == 401

        # 2. Provision admin, doctor, and auditor accounts via secure CLI (--password-env)
        monkeypatch.setenv("CLARA_TEST_INIT_PW", STRONG_PASSWORD)
        assert (
            run_cli(
                [
                    "--email",
                    "cli.admin@hospital.org",
                    "--full-name",
                    "CLI Admin",
                    "--role",
                    "admin",
                    "--department",
                    "Clinical Informatics",
                    "--password-env",
                    "CLARA_TEST_INIT_PW",
                ],
                session_factory=session_factory,
            )
            == 0
        )
        assert (
            run_cli(
                [
                    "--email",
                    "cli.auditor@hospital.org",
                    "--full-name",
                    "CLI Auditor",
                    "--role",
                    "auditor",
                    "--password-env",
                    "CLARA_TEST_INIT_PW",
                ],
                session_factory=session_factory,
            )
            == 0
        )

        # Duplicate without --update-existing is rejected cleanly
        assert (
            run_cli(
                [
                    "--email",
                    "cli.admin@hospital.org",
                    "--full-name",
                    "Duplicate Admin",
                    "--role",
                    "admin",
                    "--password-env",
                    "CLARA_TEST_INIT_PW",
                ],
                session_factory=session_factory,
            )
            == 1
        )

        # Weak password rejected
        monkeypatch.setenv("CLARA_TEST_WEAK_PW", "weak123")
        assert (
            run_cli(
                [
                    "--email",
                    "weak.doc@hospital.org",
                    "--full-name",
                    "Weak Password Doc",
                    "--role",
                    "doctor",
                    "--password-env",
                    "CLARA_TEST_WEAK_PW",
                ],
                session_factory=session_factory,
            )
            == 2
        )

        # 3. Sign in as cli.admin, then reset password via CLI -> old session immediately revoked
        with TestClient(app) as client:
            login_resp = client.post(
                "/api/v1/auth/login",
                json={"email": "cli.admin@hospital.org", "password": STRONG_PASSWORD},
            )
            assert login_resp.status_code == 200
            old_token = login_resp.json()["access_token"]
            assert (
                client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {old_token}"},
                ).status_code
                == 200
            )

            monkeypatch.setenv("CLARA_TEST_RESET_PW", STRONG_PASSWORD_2)
            assert (
                run_cli(
                    [
                        "--email",
                        "cli.admin@hospital.org",
                        "--reset-password",
                        "--password-env",
                        "CLARA_TEST_RESET_PW",
                    ],
                    session_factory=session_factory,
                )
                == 0
            )

            # Old token and old password are now invalid; new password works
            assert (
                client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {old_token}"},
                ).status_code
                == 401
            )
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "cli.admin@hospital.org", "password": STRONG_PASSWORD},
                ).status_code
                == 401
            )
            relogin = client.post(
                "/api/v1/auth/login",
                json={"email": "cli.admin@hospital.org", "password": STRONG_PASSWORD_2},
            )
            assert relogin.status_code == 200
            new_token = relogin.json()["access_token"]

            # 4. Deactivate via CLI -> active session immediately revoked & login blocked
            assert (
                run_cli(
                    ["--email", "cli.admin@hospital.org", "--deactivate"],
                    session_factory=session_factory,
                )
                == 0
            )
            assert (
                client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {new_token}"},
                ).status_code
                == 401
            )
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "cli.admin@hospital.org", "password": STRONG_PASSWORD_2},
                ).status_code
                == 401
            )

            # 5. Re-activate via CLI -> login restored cleanly
            assert (
                run_cli(
                    ["--email", "cli.admin@hospital.org", "--activate"],
                    session_factory=session_factory,
                )
                == 0
            )
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "cli.admin@hospital.org", "password": STRONG_PASSWORD_2},
                ).status_code
                == 200
            )
    finally:
        engine.dispose()
