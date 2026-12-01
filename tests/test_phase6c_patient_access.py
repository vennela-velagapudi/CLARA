"""Phase 6C comprehensive test suite for Patient Assignment Authorization & Chat Ownership.

Covers:
1. Assignment authorization rules (doctor, admin, auditor, unauthenticated, anti-enumeration,
   inactive clinician rejection, revoke/restore lifecycle, admin assignment listing & filters)
2. SQL-scoped patient directory pagination, totals, and gender filtering per role
3. Exhaustive unauthorized denial across ALL 22 patient-specific endpoints + body smuggling guards
4. Per-user independent chat sessions, cross-doctor & admin private chat isolation, session-ID
   guessing defense, assignment revocation blocking chat, and legacy chat session preservation
5. Database-level constraints (partial unique index on active assignments, revoked history
   preservation, composite `(session_id, subject_id, owner_user_id)` FK enforcement)
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.auth_crypto import hash_password
from backend.core.config import AppSettings
from backend.db.models import (
    Admission,
    Base,
    DLabItem,
    DoctorPatientAssignment,
    LabEvent,
    Patient,
    PatientChatMessage,
    PatientChatSession,
    Prescription,
    User,
)
from backend.main import create_app

TEST_JWT_SECRET = "clara-phase6c-patient-access-synthetic-secret-32chars!!"
STRONG_PW = "ClaraAccess!2026#Isolated"


def _build_phase6c_app():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fks(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    with session_factory() as db:
        db.add(DLabItem(itemid=50912, label="Creatinine", fluid="Blood", category="Chemistry"))
        db.add_all(
            [
                Patient(
                    subject_id=90001,
                    gender="F",
                    anchor_age=60,
                    anchor_year=2150,
                    anchor_year_group="2014 - 2016",
                ),
                Patient(
                    subject_id=90002,
                    gender="M",
                    anchor_age=68,
                    anchor_year=2151,
                    anchor_year_group="2014 - 2016",
                ),
                Patient(
                    subject_id=90003,
                    gender="M",
                    anchor_age=52,
                    anchor_year=2152,
                    anchor_year_group="2017 - 2019",
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                Admission(
                    hadm_id=390001,
                    subject_id=90001,
                    admittime=datetime(2150, 3, 1, 9, 0),
                    dischtime=datetime(2150, 3, 5, 14, 0),
                    admission_type="URGENT",
                    admission_location="EMERGENCY ROOM",
                    discharge_location="HOME",
                    insurance="Medicare",
                    language="ENGLISH",
                    race="UNKNOWN",
                    hospital_expire_flag=0,
                    is_edouttime_before_edregtime=False,
                ),
                Admission(
                    hadm_id=390002,
                    subject_id=90002,
                    admittime=datetime(2151, 5, 10, 8, 0),
                    dischtime=datetime(2151, 5, 13, 12, 0),
                    admission_type="ELECTIVE",
                    admission_location="PHYSICIAN REFERRAL",
                    discharge_location="HOME",
                    insurance="Private",
                    language="ENGLISH",
                    race="UNKNOWN",
                    hospital_expire_flag=0,
                    is_edouttime_before_edregtime=False,
                ),
            ]
        )
        db.flush()
        db.add(
            LabEvent(
                labevent_id=99001,
                subject_id=90001,
                hadm_id=390001,
                specimen_id=88001,
                itemid=50912,
                charttime=datetime(2150, 3, 2, 7, 0),
                value="1.4",
                valuenum=1.4,
                valueuom="mg/dL",
                ref_range_lower=0.5,
                ref_range_upper=1.2,
                flag="abnormal",
            )
        )
        db.add(
            Prescription(
                prescription_id=77001,
                subject_id=90001,
                hadm_id=390001,
                pharmacy_id=66001,
                starttime=datetime(2150, 3, 1, 12, 0),
                stoptime=datetime(2150, 3, 5, 10, 0),
                drug_type="MAIN",
                drug="Synthetic Medication Alpha",
                ndc="00093005801",
                route="PO",
            )
        )

        # Pre-existing legacy chat session (unowned, must remain preserved and inaccessible)
        legacy_session = PatientChatSession(
            subject_id=90001,
            owner_user_id=None,
            is_legacy=True,
        )
        db.add(legacy_session)
        db.flush()
        db.add(
            PatientChatMessage(
                session_id=legacy_session.session_id,
                subject_id=90001,
                owner_user_id=None,
                role="user",
                content="Legacy pre-auth clinical question preserved in DB",
            )
        )

        # Clinician accounts
        admin_u = User(
            email="admin@hospital.org",
            full_name="System Admin",
            password_hash=hash_password(STRONG_PW),
            role="admin",
            department="Clinical Informatics",
            is_active=True,
        )
        doc_a = User(
            email="doctor.a@hospital.org",
            full_name="Dr. Alice Chen",
            password_hash=hash_password(STRONG_PW),
            role="doctor",
            department="Internal Medicine",
            is_active=True,
        )
        doc_b = User(
            email="doctor.b@hospital.org",
            full_name="Dr. Brian Morales",
            password_hash=hash_password(STRONG_PW),
            role="doctor",
            department="Cardiology",
            is_active=True,
        )
        inactive_doc = User(
            email="inactive.doc@hospital.org",
            full_name="Dr. Inactive",
            password_hash=hash_password(STRONG_PW),
            role="doctor",
            department="ICU",
            is_active=False,
        )
        auditor_u = User(
            email="auditor@hospital.org",
            full_name="Casey Auditor",
            password_hash=hash_password(STRONG_PW),
            role="auditor",
            department="Compliance",
            is_active=True,
        )
        db.add_all([admin_u, doc_a, doc_b, inactive_doc, auditor_u])
        db.commit()

        ids = {
            "admin": admin_u.user_id,
            "doc_a": doc_a.user_id,
            "doc_b": doc_b.user_id,
            "inactive_doc": inactive_doc.user_id,
            "auditor": auditor_u.user_id,
            "legacy_session_id": legacy_session.session_id,
        }

    settings = AppSettings(
        app_env="test",
        api_auth_enabled=True,
        api_auth_token="",
        jwt_secret_key=TEST_JWT_SECRET,
        jwt_algorithm="HS256",
        jwt_issuer="clara-phase6c-test",
        jwt_audience="clara-phase6c-client",
        access_token_expire_minutes=15,
        refresh_token_expire_days=7,
        allow_external_llm=False,
        enable_deterministic_fallback=True,
    )
    app = create_app(settings=settings, db_engine=engine)
    return app, engine, session_factory, ids


def _login(client: TestClient, email: str) -> dict:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _headers(login_data: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {login_data['access_token']}"}


# ==============================================================================
# 1. Assignment Authorization & Admin Assignment Management Lifecycle
# ==============================================================================


def test_01_assignment_authorization_and_admin_assignment_lifecycle() -> None:
    app, engine, session_factory, ids = _build_phase6c_app()
    try:
        with TestClient(app) as client:
            # Unauthenticated access returns 401
            assert client.get("/api/v1/patients/90001").status_code == 401
            assert client.get("/api/v1/admin/assignments").status_code == 401

            admin_h = _headers(_login(client, "admin@hospital.org"))
            doc_a_h = _headers(_login(client, "doctor.a@hospital.org"))
            doc_b_h = _headers(_login(client, "doctor.b@hospital.org"))
            aud_h = _headers(_login(client, "auditor@hospital.org"))

            # Before assignment: doctor denied with identical 403 on real & nonexistent patients
            unassigned_real = client.get("/api/v1/patients/90001", headers=doc_a_h)
            unassigned_missing = client.get("/api/v1/patients/999999", headers=doc_a_h)
            assert unassigned_real.status_code == 403
            assert unassigned_missing.status_code == 403
            assert unassigned_real.json()["detail"] == unassigned_missing.json()["detail"]

            # Doctor and Auditor cannot create or inspect admin assignments
            assert client.post(
                "/api/v1/admin/assignments",
                headers=doc_a_h,
                json={"doctor_user_id": ids["doc_a"], "subject_id": 90001},
            ).status_code == 403
            assert client.get("/api/v1/admin/assignments", headers=doc_a_h).status_code == 403
            assert client.post(
                "/api/v1/admin/assignments",
                headers=aud_h,
                json={"doctor_user_id": ids["auditor"], "subject_id": 90001},
            ).status_code == 403

            # Admin cannot assign to inactive account or admin account
            assert client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["inactive_doc"], "subject_id": 90001},
            ).status_code == 400
            assert client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["admin"], "subject_id": 90001},
            ).status_code == 400

            # Admin assigns 90001 -> Doctor A, 90002 -> Doctor B, 90001 -> Auditor
            a_doc_a = client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["doc_a"], "subject_id": 90001},
            )
            assert a_doc_a.status_code == 201, a_doc_a.text
            assign_a_id = a_doc_a.json()["assignment_id"]
            assert a_doc_a.json()["assigned_by_user_id"] == ids["admin"]

            assert client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["doc_b"], "subject_id": 90002},
            ).status_code == 201
            assert client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["auditor"], "subject_id": 90001},
            ).status_code == 201

            # Duplicate active assignment rejected with 409
            assert client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["doc_a"], "subject_id": 90001},
            ).status_code == 409

            # Access matrix verified
            assert client.get("/api/v1/patients/90001", headers=doc_a_h).status_code == 200
            assert client.get("/api/v1/patients/90002", headers=doc_a_h).status_code == 403
            assert client.get("/api/v1/patients/90002", headers=doc_b_h).status_code == 200
            assert client.get("/api/v1/patients/90001", headers=doc_b_h).status_code == 403
            assert client.get("/api/v1/patients/90001", headers=admin_h).status_code == 200
            assert client.get("/api/v1/patients/90002", headers=admin_h).status_code == 200
            assert client.get("/api/v1/patients/90003", headers=admin_h).status_code == 200

            # Auditor accesses assigned 90001 read-only, denied unassigned 90002 and clinical writes
            assert client.get("/api/v1/patients/90001", headers=aud_h).status_code == 200
            assert client.get("/api/v1/patients/90002", headers=aud_h).status_code == 403
            assert client.get("/api/v1/patients/90001/handoff-summary?use_llm=false", headers=aud_h).status_code == 403
            assert client.get("/api/v1/patients/90001/chat/history", headers=aud_h).status_code == 403

            # Revoke Doctor A's assignment -> history preserved & access immediately blocked
            rev = client.delete(f"/api/v1/admin/assignments/{assign_a_id}", headers=admin_h)
            assert rev.status_code == 200
            assert rev.json()["assignment"]["is_active"] is False
            assert rev.json()["assignment"]["revoked_at"] is not None
            assert client.get("/api/v1/patients/90001", headers=doc_a_h).status_code == 403

            # Verify historical row still exists in DB
            with session_factory() as db:
                row = db.get(DoctorPatientAssignment, assign_a_id)
                assert row is not None and row.is_active is False and row.revoked_at is not None

            # Filters on GET /admin/assignments & /admin/users/{id}/assignments
            revoked_list = client.get("/api/v1/admin/assignments?is_active=false", headers=admin_h).json()
            assert revoked_list["pagination"]["total"] == 1
            user_assigns = client.get(f"/api/v1/admin/users/{ids['doc_a']}/assignments", headers=admin_h).json()
            assert user_assigns["pagination"]["total"] == 1

            # Restore assignment -> access restored immediately
            restored = client.post(f"/api/v1/admin/assignments/{assign_a_id}/restore", headers=admin_h)
            assert restored.status_code == 200
            assert restored.json()["assignment"]["is_active"] is True
            assert client.get("/api/v1/patients/90001", headers=doc_a_h).status_code == 200

            # Conflicting restore prevented (revoke A1, create A2 active, try restoring A1 -> 409)
            assert client.delete(f"/api/v1/admin/assignments/{assign_a_id}", headers=admin_h).status_code == 200
            assert client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["doc_a"], "subject_id": 90001},
            ).status_code == 201
            assert client.post(f"/api/v1/admin/assignments/{assign_a_id}/restore", headers=admin_h).status_code == 409
    finally:
        engine.dispose()


# ==============================================================================
# 2. SQL-Scoped Patient Directory Pagination & Filters
# ==============================================================================


def test_02_scoped_patient_directory_sql_pagination_and_filters() -> None:
    app, engine, _sf, ids = _build_phase6c_app()
    try:
        with TestClient(app) as client:
            admin_h = _headers(_login(client, "admin@hospital.org"))
            doc_a_h = _headers(_login(client, "doctor.a@hospital.org"))
            doc_b_h = _headers(_login(client, "doctor.b@hospital.org"))
            aud_h = _headers(_login(client, "auditor@hospital.org"))

            # Assign 90001 (F) and 90003 (M) to Doctor A; 90001 (F) to Auditor; none to Doctor B
            assert client.post("/api/v1/admin/assignments", headers=admin_h, json={"doctor_user_id": ids["doc_a"], "subject_id": 90001}).status_code == 201
            assert client.post("/api/v1/admin/assignments", headers=admin_h, json={"doctor_user_id": ids["doc_a"], "subject_id": 90003}).status_code == 201
            assert client.post("/api/v1/admin/assignments", headers=admin_h, json={"doctor_user_id": ids["auditor"], "subject_id": 90001}).status_code == 201

            # Admin sees all 3 patients
            admin_dir = client.get("/api/v1/patients", headers=admin_h).json()
            assert admin_dir["pagination"]["total"] == 3

            # Doctor B sees 0 patients
            doc_b_dir = client.get("/api/v1/patients", headers=doc_b_h).json()
            assert doc_b_dir["pagination"]["total"] == 0
            assert doc_b_dir["items"] == []

            # Doctor A sees ONLY 90001 and 90003 with accurate SQL pagination & gender filtering
            p1 = client.get("/api/v1/patients?limit=1&offset=0", headers=doc_a_h).json()
            assert p1["pagination"]["total"] == 2
            assert p1["pagination"]["has_more"] is True
            assert [it["subject_id"] for it in p1["items"]] == [90001]

            p2 = client.get("/api/v1/patients?limit=1&offset=1", headers=doc_a_h).json()
            assert p2["pagination"]["total"] == 2
            assert p2["pagination"]["has_more"] is False
            assert [it["subject_id"] for it in p2["items"]] == [90003]

            # Filtering gender=M for Doctor A returns ONLY assigned 90003 (never unassigned 90002)
            male_only = client.get("/api/v1/patients?gender=M", headers=doc_a_h).json()
            assert male_only["pagination"]["total"] == 1
            assert [it["subject_id"] for it in male_only["items"]] == [90003]

            # Auditor sees ONLY assigned 90001
            aud_dir = client.get("/api/v1/patients", headers=aud_h).json()
            assert aud_dir["pagination"]["total"] == 1
            assert [it["subject_id"] for it in aud_dir["items"]] == [90001]
    finally:
        engine.dispose()


# ==============================================================================
# 3. Exhaustive Endpoint Coverage Against Unauthorized Patient Access
# ==============================================================================


def test_03_every_patient_specific_endpoint_blocks_unauthorized_doctor() -> None:
    app, engine, _sf, ids = _build_phase6c_app()
    try:
        with TestClient(app) as client:
            admin_h = _headers(_login(client, "admin@hospital.org"))
            doc_b_h = _headers(_login(client, "doctor.b@hospital.org"))

            # Assign ONLY 90002 to Doctor B (90001 is unauthorized)
            assert client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["doc_b"], "subject_id": 90002},
            ).status_code == 201

            get_endpoints = [
                "/api/v1/patients/90001",
                "/api/v1/patients/90001/admissions",
                "/api/v1/patients/90001/diagnoses",
                "/api/v1/patients/90001/labs",
                "/api/v1/patients/90001/medications",
                "/api/v1/patients/90001/procedures",
                "/api/v1/patients/90001/timeline",
                "/api/v1/patients/90001/icu-stays",
                "/api/v1/patients/90001/transfers",
                "/api/v1/patients/90001/services",
                "/api/v1/patients/90001/microbiology",
                "/api/v1/patients/90001/summary-preview?use_llm=false",
                "/api/v1/patients/90001/handoff-summary?use_llm=false",
                "/api/v1/patients/90001/labs/history",
                "/api/v1/patients/90001/labs/recent",
                "/api/v1/patients/90001/labs/trends",
                "/api/v1/patients/90001/labs/trends/50912",
                "/api/v1/patients/90001/chat/history",
                f"/api/v1/patients/90001/chat/sessions/{ids['legacy_session_id']}",
            ]
            for url in get_endpoints:
                resp = client.get(url, headers=doc_b_h)
                assert resp.status_code == 403, f"Expected 403 on GET {url}, got {resp.status_code}"

            post_endpoints = [
                ("/api/v1/patients/90001/ask", {"question": "What admissions?", "use_llm": False, "retrieval_mode": "sql"}),
                ("/api/v1/patients/90001/retrieve", {"question": "admissions", "retrieval_mode": "sql"}),
                ("/api/v1/patients/90001/chat", {"message": "What admissions?", "use_llm": False}),
            ]
            for url, payload in post_endpoints:
                resp = client.post(url, headers=doc_b_h, json=payload)
                assert resp.status_code == 403, f"Expected 403 on POST {url}, got {resp.status_code}"

            del_resp = client.delete("/api/v1/patients/90001/chat/history", headers=doc_b_h)
            assert del_resp.status_code == 403

            # Smuggling subject_id / session_id inside request body for authorized patient 90002 -> 422
            assert client.post(
                "/api/v1/patients/90002/ask",
                headers=doc_b_h,
                json={"question": "What admissions?", "subject_id": 90001, "use_llm": False},
            ).status_code == 422
            assert client.post(
                "/api/v1/patients/90002/retrieve",
                headers=doc_b_h,
                json={"question": "admissions", "subject_id": 90001},
            ).status_code == 422
            assert client.post(
                "/api/v1/patients/90002/chat",
                headers=doc_b_h,
                json={"message": "What admissions?", "session_id": ids["legacy_session_id"], "subject_id": 90001},
            ).status_code == 422
    finally:
        engine.dispose()


# ==============================================================================
# 4. Per-User Chat Ownership, Isolation, Admin Privacy & Legacy Safeguard
# ==============================================================================


def test_04_per_user_chat_ownership_isolation_admin_privacy_and_legacy_safeguard() -> None:
    app, engine, session_factory, ids = _build_phase6c_app()
    try:
        with TestClient(app) as client:
            admin_h = _headers(_login(client, "admin@hospital.org"))
            doc_a_h = _headers(_login(client, "doctor.a@hospital.org"))
            doc_b_h = _headers(_login(client, "doctor.b@hospital.org"))

            # Assign the SAME patient 90001 to BOTH Doctor A and Doctor B
            a_resp = client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["doc_a"], "subject_id": 90001},
            )
            assert a_resp.status_code == 201
            assign_a_id = a_resp.json()["assignment_id"]
            assert client.post(
                "/api/v1/admin/assignments",
                headers=admin_h,
                json={"doctor_user_id": ids["doc_b"], "subject_id": 90001},
            ).status_code == 201

            # Each clinician gets a completely separate session ID (and none gets the legacy session)
            hist_a = client.get("/api/v1/patients/90001/chat/history", headers=doc_a_h).json()
            hist_b = client.get("/api/v1/patients/90001/chat/history", headers=doc_b_h).json()
            hist_admin = client.get("/api/v1/patients/90001/chat/history", headers=admin_h).json()

            sess_a = hist_a["session_id"]
            sess_b = hist_b["session_id"]
            sess_admin = hist_admin["session_id"]
            sess_legacy = ids["legacy_session_id"]

            assert len({sess_a, sess_b, sess_admin, sess_legacy}) == 4
            assert hist_a["owner_user_id"] == ids["doc_a"]
            assert hist_b["owner_user_id"] == ids["doc_b"]
            assert hist_admin["owner_user_id"] == ids["admin"]
            assert hist_a["message_count"] == 0
            assert hist_b["message_count"] == 0

            # Doctor A sends a message; Doctor B sends a different message
            t_a = client.post(
                "/api/v1/patients/90001/chat",
                headers=doc_a_h,
                json={"message": "DoctorA private question about admissions", "use_llm": False},
            )
            assert t_a.status_code == 200
            assert t_a.json()["session_id"] == sess_a

            t_b = client.post(
                "/api/v1/patients/90001/chat",
                headers=doc_b_h,
                json={"message": "DoctorB private question about medications", "use_llm": False},
            )
            assert t_b.status_code == 200
            assert t_b.json()["session_id"] == sess_b

            # Histories are completely isolated between Doctor A, Doctor B, and Admin
            h_a_after = client.get("/api/v1/patients/90001/chat/history", headers=doc_a_h).json()
            h_b_after = client.get("/api/v1/patients/90001/chat/history", headers=doc_b_h).json()
            h_admin_after = client.get("/api/v1/patients/90001/chat/history", headers=admin_h).json()

            assert h_a_after["message_count"] == 2
            assert h_b_after["message_count"] == 2
            assert h_admin_after["message_count"] == 0
            assert "DoctorB" not in json.dumps(h_a_after)
            assert "DoctorA" not in json.dumps(h_b_after)
            assert "Legacy pre-auth" not in json.dumps(h_a_after)
            assert "Legacy pre-auth" not in json.dumps(h_b_after)
            assert "Legacy pre-auth" not in json.dumps(h_admin_after)

            # Guessing session IDs: Doctor B & Admin CANNOT read Doctor A's session; nobody reads legacy
            assert client.get(f"/api/v1/patients/90001/chat/sessions/{sess_a}", headers=doc_a_h).status_code == 200
            assert client.get(f"/api/v1/patients/90001/chat/sessions/{sess_a}", headers=doc_b_h).status_code == 404
            assert client.get(f"/api/v1/patients/90001/chat/sessions/{sess_a}", headers=admin_h).status_code == 404
            assert client.get(f"/api/v1/patients/90001/chat/sessions/{sess_legacy}", headers=doc_a_h).status_code == 404
            assert client.get(f"/api/v1/patients/90001/chat/sessions/{sess_legacy}", headers=admin_h).status_code == 404

            # Clearing Doctor A's chat deletes ONLY Doctor A's messages (Doctor B and legacy untouched)
            cleared = client.delete("/api/v1/patients/90001/chat/history", headers=doc_a_h)
            assert cleared.status_code == 200
            assert cleared.json()["cleared_messages_count"] == 2
            assert client.get("/api/v1/patients/90001/chat/history", headers=doc_a_h).json()["message_count"] == 0
            assert client.get("/api/v1/patients/90001/chat/history", headers=doc_b_h).json()["message_count"] == 2

            # Revoking Doctor A's assignment immediately blocks Doctor A's chat while Doctor B remains unaffected
            assert client.delete(f"/api/v1/admin/assignments/{assign_a_id}", headers=admin_h).status_code == 200
            assert client.get("/api/v1/patients/90001/chat/history", headers=doc_a_h).status_code == 403
            assert client.post(
                "/api/v1/patients/90001/chat",
                headers=doc_a_h,
                json={"message": "Should be blocked", "use_llm": False},
            ).status_code == 403
            assert client.delete("/api/v1/patients/90001/chat/history", headers=doc_a_h).status_code == 403
            assert client.get("/api/v1/patients/90001/chat/history", headers=doc_b_h).status_code == 200

            # Verify legacy session & its message remain 100% intact in the database
            with session_factory() as db:
                leg = db.get(PatientChatSession, sess_legacy)
                assert leg is not None and leg.is_legacy is True and leg.owner_user_id is None
                leg_msgs = db.execute(
                    select(PatientChatMessage).where(PatientChatMessage.session_id == sess_legacy)
                ).scalars().all()
                assert len(leg_msgs) == 1
                assert "Legacy pre-auth" in leg_msgs[0].content
    finally:
        engine.dispose()


# ==============================================================================
# 5. Database-Level Integrity Constraints (Partial Unique & Composite Ownership FK)
# ==============================================================================


def test_05_database_constraints_active_uniqueness_and_composite_chat_fks() -> None:
    _app, engine, session_factory, ids = _build_phase6c_app()
    try:
        with session_factory() as db:
            # 1. Partial unique index rejects duplicate active assignments
            a1 = DoctorPatientAssignment(
                doctor_user_id=ids["doc_a"],
                subject_id=90001,
                assigned_by_user_id=ids["admin"],
                is_active=True,
            )
            db.add(a1)
            db.commit()

            dup = DoctorPatientAssignment(
                doctor_user_id=ids["doc_a"],
                subject_id=90001,
                assigned_by_user_id=ids["admin"],
                is_active=True,
            )
            db.add(dup)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            # 2. Revoking preserves history and allows a new active assignment
            a1_row = db.execute(
                select(DoctorPatientAssignment).where(
                    DoctorPatientAssignment.doctor_user_id == ids["doc_a"],
                    DoctorPatientAssignment.subject_id == 90001,
                )
            ).scalar_one()
            a1_row.is_active = False
            a1_row.revoked_at = datetime.now(timezone.utc)
            db.commit()

            a2 = DoctorPatientAssignment(
                doctor_user_id=ids["doc_a"],
                subject_id=90001,
                assigned_by_user_id=ids["admin"],
                is_active=True,
            )
            db.add(a2)
            db.commit()

            all_rows = db.execute(
                select(DoctorPatientAssignment).where(
                    DoctorPatientAssignment.doctor_user_id == ids["doc_a"],
                    DoctorPatientAssignment.subject_id == 90001,
                )
            ).scalars().all()
            assert len(all_rows) == 2

            # 3. Composite FK prevents writing Doctor B's message into Doctor A's chat session
            sess_a = PatientChatSession(
                subject_id=90001,
                owner_user_id=ids["doc_a"],
                is_legacy=False,
            )
            db.add(sess_a)
            db.commit()

            bad_owner_msg = PatientChatMessage(
                session_id=sess_a.session_id,
                subject_id=90001,
                owner_user_id=ids["doc_b"],
                role="user",
                content="Illegal cross-clinician DB write",
            )
            db.add(bad_owner_msg)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()

            # 4. Composite FK prevents writing Patient 90002's message into Patient 90001's session
            bad_patient_msg = PatientChatMessage(
                session_id=sess_a.session_id,
                subject_id=90002,
                owner_user_id=ids["doc_a"],
                role="user",
                content="Illegal cross-patient DB write",
            )
            db.add(bad_patient_msg)
            with pytest.raises(IntegrityError):
                db.commit()
            db.rollback()
    finally:
        engine.dispose()
