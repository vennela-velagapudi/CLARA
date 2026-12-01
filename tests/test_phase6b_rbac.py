"""Phase 6B comprehensive RBAC and administrator account management test suite.

Covers:
1. Role enforcement across doctor, admin, auditor, and unauthenticated callers
2. Admin account CRUD, pagination, filtering, duplicate-email, password policy, and mass-assignment guards
3. Account lifecycle (activate/deactivate), immediate session revocation, self-protection, and last-admin safeguards
4. Immediate authoritative-DB role-change enforcement on existing access tokens and frontend role-spoofing rejection
5. Security regressions (Phase 6A refresh rotation/replay, patient isolation, production fail-closed startup)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.auth_crypto import hash_password
from backend.core.config import AppSettings
from backend.core.security import AuthContext
from backend.db.models import Admission, Base, DoctorPatientAssignment, Patient, User
from backend.main import create_app
from backend.services.admin_service import AdminAccountService

TEST_JWT_SECRET = "clara-phase6b-rbac-synthetic-signing-secret-9876543210!"
STRONG_PW = "ClaraRbac!2026#Verified"
STRONG_PW_NEW = "NewClinician!2026#Strong9"


def _build_rbac_test_app():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    with session_factory() as db:
        db.add_all(
            [
                Patient(
                    subject_id=90001,
                    gender="F",
                    anchor_age=62,
                    anchor_year=2150,
                    anchor_year_group="2014 - 2016",
                ),
                Patient(
                    subject_id=90002,
                    gender="M",
                    anchor_age=71,
                    anchor_year=2152,
                    anchor_year_group="2014 - 2016",
                ),
            ]
        )
        db.add(
            Admission(
                hadm_id=290001,
                subject_id=90001,
                admittime=datetime(2150, 3, 1, 10, 0),
                dischtime=datetime(2150, 3, 5, 14, 0),
                admission_type="URGENT",
                admission_location="EMERGENCY ROOM",
                discharge_location="HOME",
                insurance="Medicare",
                language="ENGLISH",
                race="UNKNOWN",
                hospital_expire_flag=0,
                is_edouttime_before_edregtime=False,
            )
        )
        admin1 = User(
            email="admin.one@hospital.org",
            full_name="Admin One",
            password_hash=hash_password(STRONG_PW),
            role="admin",
            department="Clinical Informatics",
            is_active=True,
        )
        admin2 = User(
            email="admin.two@hospital.org",
            full_name="Admin Two",
            password_hash=hash_password(STRONG_PW),
            role="admin",
            department="Clinical Informatics",
            is_active=True,
        )
        doc1 = User(
            email="doctor.one@hospital.org",
            full_name="Dr. Maya Patel",
            password_hash=hash_password(STRONG_PW),
            role="doctor",
            department="Internal Medicine",
            is_active=True,
        )
        aud1 = User(
            email="auditor.one@hospital.org",
            full_name="Alex Compliance",
            password_hash=hash_password(STRONG_PW),
            role="auditor",
            department="Compliance",
            is_active=True,
        )
        db.add_all([admin1, admin2, doc1, aud1])
        db.flush()
        db.add_all(
            [
                DoctorPatientAssignment(
                    doctor_user_id=doc1.user_id,
                    subject_id=90001,
                    assigned_by_user_id=admin1.user_id,
                    is_active=True,
                ),
                DoctorPatientAssignment(
                    doctor_user_id=doc1.user_id,
                    subject_id=90002,
                    assigned_by_user_id=admin1.user_id,
                    is_active=True,
                ),
                DoctorPatientAssignment(
                    doctor_user_id=aud1.user_id,
                    subject_id=90001,
                    assigned_by_user_id=admin1.user_id,
                    is_active=True,
                ),
            ]
        )
        db.commit()

    settings = AppSettings(
        app_env="test",
        api_auth_enabled=True,
        api_auth_token="",
        jwt_secret_key=TEST_JWT_SECRET,
        jwt_algorithm="HS256",
        jwt_issuer="clara-rbac-test",
        jwt_audience="clara-rbac-client",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        allow_external_llm=False,
        enable_deterministic_fallback=True,
    )
    app = create_app(settings=settings, db_engine=engine)
    return app, engine, session_factory, settings


def _login(client: TestClient, email: str, password: str = STRONG_PW) -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _headers(login_body: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_body['access_token']}"}


# ==============================================================================
# 1. Role Enforcement Across Admin, Security Metadata & Clinical Routes
# ==============================================================================


def test_01_role_enforcement_across_admin_security_and_clinical_routes() -> None:
    app, engine, _sf, _settings = _build_rbac_test_app()
    try:
        with TestClient(app) as client:
            # Unauthenticated access returns 401 across all protected routes
            assert client.get("/api/v1/admin/users").status_code == 401
            assert client.get("/api/v1/admin/overview").status_code == 401
            assert client.get("/api/v1/security/overview").status_code == 401
            assert client.get("/api/v1/patients").status_code == 401
            assert client.get("/api/v1/patients/90001/handoff-summary?use_llm=false").status_code == 401
            assert client.get("/api/v1/patients/90001/chat/history").status_code == 401

            admin_h = _headers(_login(client, "admin.one@hospital.org"))
            doctor_h = _headers(_login(client, "doctor.one@hospital.org"))
            auditor_h = _headers(_login(client, "auditor.one@hospital.org"))

            # Doctor: forbidden on all admin routes and security overview (and no ID enumeration!)
            assert client.get("/api/v1/admin/users", headers=doctor_h).status_code == 403
            assert client.get("/api/v1/admin/users/1", headers=doctor_h).status_code == 403
            assert client.get("/api/v1/admin/users/999999", headers=doctor_h).status_code == 403
            assert client.post(
                "/api/v1/admin/users",
                headers=doctor_h,
                json={
                    "email": "blocked@hospital.org",
                    "full_name": "Blocked",
                    "role": "doctor",
                    "password": STRONG_PW_NEW,
                },
            ).status_code == 403
            assert client.patch(
                "/api/v1/admin/users/1",
                headers=doctor_h,
                json={"full_name": "Nope"},
            ).status_code == 403
            assert client.post("/api/v1/admin/users/1/deactivate", headers=doctor_h).status_code == 403
            assert client.post("/api/v1/admin/users/1/activate", headers=doctor_h).status_code == 403
            assert client.post("/api/v1/admin/users/1/revoke-sessions", headers=doctor_h).status_code == 403
            assert client.get("/api/v1/admin/overview", headers=doctor_h).status_code == 403
            assert client.get("/api/v1/security/overview", headers=doctor_h).status_code == 403

            # Doctor: allowed on clinical viewing, summary generation, Q&A, and patient chat
            assert client.get("/api/v1/patients", headers=doctor_h).status_code == 200
            assert client.get("/api/v1/patients/90001", headers=doctor_h).status_code == 200
            assert client.get("/api/v1/patients/90001/summary-preview?use_llm=false", headers=doctor_h).status_code == 200
            assert client.get("/api/v1/patients/90001/handoff-summary?use_llm=false", headers=doctor_h).status_code == 200
            assert client.post(
                "/api/v1/patients/90001/ask",
                headers=doctor_h,
                json={"question": "What admissions does this patient have?", "use_llm": False, "retrieval_mode": "sql"},
            ).status_code == 200
            assert client.get("/api/v1/patients/90001/chat/history", headers=doctor_h).status_code == 200
            assert client.post(
                "/api/v1/patients/90001/chat",
                headers=doctor_h,
                json={"message": "Summarize hospital admissions.", "use_llm": False},
            ).status_code == 200
            assert client.delete("/api/v1/patients/90001/chat/history", headers=doctor_h).status_code == 200

            # Auditor: allowed on read-only security metadata and read-only clinical records
            sec_resp = client.get("/api/v1/security/overview", headers=auditor_h)
            assert sec_resp.status_code == 200
            assert sec_resp.json()["total_accounts"] == 4
            assert sec_resp.json()["patient_assignment_enforced"] is True
            assert client.get("/api/v1/patients", headers=auditor_h).status_code == 200
            assert client.get("/api/v1/patients/90001", headers=auditor_h).status_code == 200
            assert client.get("/api/v1/patients/90001/admissions", headers=auditor_h).status_code == 200
            assert client.get("/api/v1/patients/90001/labs/recent", headers=auditor_h).status_code == 200
            assert client.post(
                "/api/v1/patients/90001/retrieve",
                headers=auditor_h,
                json={"question": "admissions", "retrieval_mode": "sql"},
            ).status_code == 200

            # Auditor: forbidden on summaries, clinical Q&A, patient chat, and ALL admin routes
            assert client.get("/api/v1/patients/90001/summary-preview?use_llm=false", headers=auditor_h).status_code == 403
            assert client.get("/api/v1/patients/90001/handoff-summary?use_llm=false", headers=auditor_h).status_code == 403
            assert client.post(
                "/api/v1/patients/90001/ask",
                headers=auditor_h,
                json={"question": "What admissions does this patient have?", "use_llm": False, "retrieval_mode": "sql"},
            ).status_code == 403
            assert client.get("/api/v1/patients/90001/chat/history", headers=auditor_h).status_code == 403
            assert client.post(
                "/api/v1/patients/90001/chat",
                headers=auditor_h,
                json={"message": "Hi", "use_llm": False},
            ).status_code == 403
            assert client.delete("/api/v1/patients/90001/chat/history", headers=auditor_h).status_code == 403
            assert client.get("/api/v1/admin/users", headers=auditor_h).status_code == 403
            assert client.get("/api/v1/admin/overview", headers=auditor_h).status_code == 403
            assert client.post(
                "/api/v1/admin/users",
                headers=auditor_h,
                json={
                    "email": "auditor.write@hospital.org",
                    "full_name": "Nope",
                    "role": "doctor",
                    "password": STRONG_PW_NEW,
                },
            ).status_code == 403
            assert client.post("/api/v1/admin/users/3/deactivate", headers=auditor_h).status_code == 403

            # Admin: allowed on admin overview, security overview, and clinical routes
            assert client.get("/api/v1/admin/overview", headers=admin_h).status_code == 200
            assert client.get("/api/v1/security/overview", headers=admin_h).status_code == 200
            assert client.get("/api/v1/patients/90001/handoff-summary?use_llm=false", headers=admin_h).status_code == 200
    finally:
        engine.dispose()


# ==============================================================================
# 2. Admin Account CRUD, Filters, Pagination & Mass-Assignment Prevention
# ==============================================================================


def test_02_admin_account_crud_filters_pagination_and_mass_assignment() -> None:
    app, engine, session_factory, _settings = _build_rbac_test_app()
    try:
        with TestClient(app) as client:
            admin_h = _headers(_login(client, "admin.one@hospital.org"))

            # Create doctor, admin, and auditor accounts
            created_ids: dict[str, int] = {}
            for role, email, dept in [
                ("doctor", "new.doc@hospital.org", "Cardiology"),
                ("admin", "new.admin@hospital.org", "IT Security"),
                ("auditor", "new.auditor@hospital.org", "Risk & Audit"),
            ]:
                resp = client.post(
                    "/api/v1/admin/users",
                    headers=admin_h,
                    json={
                        "email": email.upper(),
                        "full_name": f"Created {role.title()}",
                        "role": role,
                        "department": dept,
                        "password": STRONG_PW_NEW,
                    },
                )
                assert resp.status_code == 201, resp.text
                assert resp.headers.get("cache-control") == "no-store"
                body = resp.json()
                assert body["email"] == email
                assert body["role"] == role
                assert body["department"] == dept
                assert "password_hash" not in body
                assert "password" not in body
                assert "refresh_token" not in body
                created_ids[role] = body["user_id"]

            # Verify Argon2id hash stored in DB (never plaintext)
            with session_factory() as db:
                row = db.get(User, created_ids["doctor"])
                assert row is not None
                assert row.password_hash.startswith("$argon2id$")
                assert STRONG_PW_NEW not in row.password_hash

            # Duplicate email rejected (case-insensitive)
            dup = client.post(
                "/api/v1/admin/users",
                headers=admin_h,
                json={
                    "email": "NEW.DOC@Hospital.Org",
                    "full_name": "Duplicate",
                    "role": "doctor",
                    "password": STRONG_PW_NEW,
                },
            )
            assert dup.status_code == 409

            # Weak password rejected
            weak = client.post(
                "/api/v1/admin/users",
                headers=admin_h,
                json={
                    "email": "weak.pw@hospital.org",
                    "full_name": "Weak Pw",
                    "role": "doctor",
                    "password": "alllowercase1234",
                },
            )
            assert weak.status_code == 422

            # Invalid role rejected
            bad_role = client.post(
                "/api/v1/admin/users",
                headers=admin_h,
                json={
                    "email": "super@hospital.org",
                    "full_name": "Superuser",
                    "role": "superadmin",
                    "password": STRONG_PW_NEW,
                },
            )
            assert bad_role.status_code == 422

            # Mass-assignment fields rejected on POST and PATCH
            mass_post = client.post(
                "/api/v1/admin/users",
                headers=admin_h,
                json={
                    "email": "mass@hospital.org",
                    "full_name": "Mass Assign",
                    "role": "doctor",
                    "password": STRONG_PW_NEW,
                    "user_id": 9999,
                },
            )
            assert mass_post.status_code == 422

            mass_patch = client.patch(
                f"/api/v1/admin/users/{created_ids['doctor']}",
                headers=admin_h,
                json={"password_hash": "$argon2id$fake", "is_active": False},
            )
            assert mass_patch.status_code == 422

            # Paginated listing & filters
            page1 = client.get("/api/v1/admin/users?limit=3&offset=0", headers=admin_h)
            assert page1.status_code == 200
            p1_body = page1.json()
            assert p1_body["pagination"]["total"] == 7
            assert len(p1_body["items"]) == 3
            assert p1_body["pagination"]["has_more"] is True
            assert all("password_hash" not in item for item in p1_body["items"])

            # Excessive page size rejected
            assert client.get("/api/v1/admin/users?limit=500", headers=admin_h).status_code == 422

            # Filter by role, department, search
            by_role = client.get("/api/v1/admin/users?role=auditor", headers=admin_h).json()
            assert by_role["pagination"]["total"] == 2
            by_dept = client.get("/api/v1/admin/users?department=Cardio", headers=admin_h).json()
            assert by_dept["pagination"]["total"] == 1
            by_search = client.get("/api/v1/admin/users?search=Maya", headers=admin_h).json()
            assert by_search["pagination"]["total"] == 1
            assert by_search["items"][0]["email"] == "doctor.one@hospital.org"

            # Single-user GET + 404 on unknown
            detail = client.get(f"/api/v1/admin/users/{created_ids['doctor']}", headers=admin_h)
            assert detail.status_code == 200
            assert detail.json()["email"] == "new.doc@hospital.org"
            assert client.get("/api/v1/admin/users/99999", headers=admin_h).status_code == 404

            # Update permitted profile fields + unlock_account
            with session_factory() as db:
                doc_row = db.get(User, created_ids["doctor"])
                assert doc_row is not None
                doc_row.failed_login_attempts = 5
                doc_row.locked_until = datetime.now(timezone.utc) + timedelta(minutes=10)
                db.commit()

            patched = client.patch(
                f"/api/v1/admin/users/{created_ids['doctor']}",
                headers=admin_h,
                json={
                    "full_name": "Dr. Updated Name",
                    "department": "Neurology",
                    "unlock_account": True,
                },
            )
            assert patched.status_code == 200
            pb = patched.json()
            assert pb["full_name"] == "Dr. Updated Name"
            assert pb["department"] == "Neurology"
            assert pb["failed_login_attempts"] == 0
            assert pb["is_locked"] is False

            # Overview statistics contain zero clinical patient fields
            ov = client.get("/api/v1/admin/overview", headers=admin_h).json()
            assert ov["total_accounts"] == 7
            assert ov["active_accounts"] == 7
            assert ov["inactive_accounts"] == 0
            assert ov["accounts_by_role"] == {"doctor": 2, "admin": 3, "auditor": 2}
            assert "patients" not in ov
            assert "subject_id" not in str(ov)
    finally:
        engine.dispose()


# ==============================================================================
# 3. Lifecycle, Immediate Session Revocation & Admin Safeguards
# ==============================================================================


def test_03_lifecycle_deactivation_session_revocation_and_last_admin_safeguards() -> None:
    app, engine, session_factory, settings = _build_rbac_test_app()
    try:
        with TestClient(app) as client:
            admin1 = _login(client, "admin.one@hospital.org")
            admin1_h = _headers(admin1)
            admin1_id = admin1["user"]["user_id"]

            admin2 = _login(client, "admin.two@hospital.org")
            admin2_id = admin2["user"]["user_id"]

            doc = _login(client, "doctor.one@hospital.org")
            doc_h = _headers(doc)
            doc_id = doc["user"]["user_id"]

            # 1. Revoke sessions immediately invalidates doctor's access & refresh tokens
            assert client.get("/api/v1/auth/me", headers=doc_h).status_code == 200
            rev = client.post(f"/api/v1/admin/users/{doc_id}/revoke-sessions", headers=admin1_h)
            assert rev.status_code == 200
            assert rev.json()["revoked_sessions"] == 1
            assert client.get("/api/v1/auth/me", headers=doc_h).status_code == 401
            assert client.post(
                "/api/v1/auth/refresh",
                headers={"X-CSRF-Token": doc["csrf_token"]},
            ).status_code == 401

            # 2. Doctor re-authenticates, then admin deactivates doctor -> immediate revocation + login blocked
            doc2 = _login(client, "doctor.one@hospital.org")
            doc2_h = _headers(doc2)
            deact = client.post(f"/api/v1/admin/users/{doc_id}/deactivate", headers=admin1_h)
            assert deact.status_code == 200
            assert deact.json()["revoked_sessions"] == 1
            assert deact.json()["user"]["is_active"] is False

            assert client.get("/api/v1/auth/me", headers=doc2_h).status_code == 401
            assert client.get("/api/v1/patients", headers=doc2_h).status_code == 401
            assert client.post(
                "/api/v1/auth/login",
                json={"email": "doctor.one@hospital.org", "password": STRONG_PW},
            ).status_code == 401

            # 3. Admin reactivates doctor -> login succeeds again
            act = client.post(f"/api/v1/admin/users/{doc_id}/activate", headers=admin1_h)
            assert act.status_code == 200
            assert act.json()["user"]["is_active"] is True
            assert _login(client, "doctor.one@hospital.org")["user"]["is_active"] is True

            # 4. Self-deactivation and self-demotion are blocked
            self_deact = client.post(f"/api/v1/admin/users/{admin1_id}/deactivate", headers=admin1_h)
            assert self_deact.status_code == 400
            self_demote = client.patch(
                f"/api/v1/admin/users/{admin1_id}",
                headers=admin1_h,
                json={"role": "doctor"},
            )
            assert self_demote.status_code == 400

            # 5. Deactivate admin2 so admin1 is the LAST active administrator
            deact_a2 = client.post(f"/api/v1/admin/users/{admin2_id}/deactivate", headers=admin1_h)
            assert deact_a2.status_code == 200

            # Verify last-active-admin protection in service even if invoked by another admin actor
            with session_factory() as db:
                svc = AdminAccountService(db=db, settings=settings)
                other_actor = AuthContext(authenticated=True, role="admin", auth_mode="jwt", user_id=9999)
                from fastapi import HTTPException

                with pytest.raises(HTTPException) as exc_deact:
                    svc.deactivate_user(user_id=admin1_id, actor=other_actor)
                assert exc_deact.value.status_code == 409

                from backend.schemas.admin import AdminUpdateUserRequest

                with pytest.raises(HTTPException) as exc_demote:
                    svc.update_user(
                        user_id=admin1_id,
                        payload=AdminUpdateUserRequest(role="doctor"),
                        actor=other_actor,
                    )
                assert exc_demote.value.status_code == 409
    finally:
        engine.dispose()


# ==============================================================================
# 4. Immediate Authoritative Role-Change Enforcement & Anti-Spoofing
# ==============================================================================


def test_04_immediate_role_change_and_frontend_role_spoofing_ignored() -> None:
    app, engine, _sf, _settings = _build_rbac_test_app()
    try:
        with TestClient(app) as client:
            admin_h = _headers(_login(client, "admin.one@hospital.org"))
            doc_login = _login(client, "doctor.one@hospital.org")
            doc_id = doc_login["user"]["user_id"]
            # Hold this SINGLE access token across role transitions without re-logging in
            existing_token_headers = _headers(doc_login)

            # Initially doctor: allowed on handoff/chat, denied on security overview & admin
            assert client.get("/api/v1/patients/90001/handoff-summary?use_llm=false", headers=existing_token_headers).status_code == 200
            assert client.get("/api/v1/patients/90001/chat/history", headers=existing_token_headers).status_code == 200
            assert client.get("/api/v1/security/overview", headers=existing_token_headers).status_code == 403
            assert client.get("/api/v1/admin/overview", headers=existing_token_headers).status_code == 403

            # Admin changes doctor -> auditor
            patch_aud = client.patch(
                f"/api/v1/admin/users/{doc_id}",
                headers=admin_h,
                json={"role": "auditor"},
            )
            assert patch_aud.status_code == 200

            # Existing access token reflects new `auditor` role IMMEDIATELY
            assert client.get("/api/v1/auth/me", headers=existing_token_headers).json()["role"] == "auditor"
            assert client.get("/api/v1/patients/90001/handoff-summary?use_llm=false", headers=existing_token_headers).status_code == 403
            assert client.get("/api/v1/patients/90001/chat/history", headers=existing_token_headers).status_code == 403
            assert client.get("/api/v1/security/overview", headers=existing_token_headers).status_code == 200
            assert client.get("/api/v1/admin/overview", headers=existing_token_headers).status_code == 403

            # Spoofing headers (e.g., X-Role: admin) is completely ignored
            spoof_headers = {**existing_token_headers, "X-Role": "admin", "X-User-Role": "admin"}
            assert client.get("/api/v1/admin/overview", headers=spoof_headers).status_code == 403

            # Spoofing role field in login request body is rejected by strict Pydantic schema
            spoof_login = client.post(
                "/api/v1/auth/login",
                json={"email": "auditor.one@hospital.org", "password": STRONG_PW, "role": "admin"},
            )
            assert spoof_login.status_code == 422

            # Promote auditor -> admin: existing access token IMMEDIATELY gains admin access
            assert client.patch(
                f"/api/v1/admin/users/{doc_id}",
                headers=admin_h,
                json={"role": "admin"},
            ).status_code == 200
            assert client.get("/api/v1/admin/overview", headers=existing_token_headers).status_code == 200
    finally:
        engine.dispose()


# ==============================================================================
# 5. Security Regressions (Phase 6A Rotation/Replay, Patient Isolation, Fail-Closed)
# ==============================================================================


def test_05_security_regressions_phase6a_and_patient_isolation() -> None:
    app, engine, _sf, _settings = _build_rbac_test_app()
    try:
        with TestClient(app) as client:
            # Refresh rotation & replay revocation remain intact (cookie + CSRF contract)
            r1 = client.post(
                "/api/v1/auth/login",
                json={"email": "doctor.one@hospital.org", "password": STRONG_PW},
            )
            assert r1.status_code == 200
            s1 = r1.json()
            r1_cookie = r1.cookies.get("clara_refresh_token")
            assert r1_cookie

            s2 = client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": s1["csrf_token"]})
            assert s2.status_code == 200
            s2_body = s2.json()

            # Replay s1 cookie -> entire family revoked
            client.cookies.set("clara_refresh_token", r1_cookie, path="/api/v1/auth")
            client.cookies.set("clara_csrf_token", s1["csrf_token"], path="/")
            assert client.post("/api/v1/auth/refresh", headers={"X-CSRF-Token": s1["csrf_token"]}).status_code == 401
            assert client.get("/api/v1/auth/me", headers=_headers(s2_body)).status_code == 401

            # Patient isolation intact under RBAC
            doc_h = _headers(_login(client, "doctor.one@hospital.org"))
            p1_adm = client.get("/api/v1/patients/90001/admissions", headers=doc_h).json()
            p2_adm = client.get("/api/v1/patients/90002/admissions", headers=doc_h).json()
            assert len(p1_adm["items"]) == 1
            assert p1_adm["items"][0]["subject_id"] == 90001
            assert len(p2_adm["items"]) == 0
    finally:
        engine.dispose()

    # Production fail-closed startup guard remains intact
    with pytest.raises(RuntimeError, match="API_AUTH_ENABLED=false"):
        create_app(
            settings=AppSettings(
                app_env="production",
                api_auth_enabled=False,
                jwt_secret_key=TEST_JWT_SECRET,
            )
        )
