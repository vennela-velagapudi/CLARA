"""Comprehensive tests for public Doctor Signup and automatic 100-patient demo access.

Tests cover:
- Doctor self-registration validation (email, full_name, password strength, duplicate email).
- Strict doctor-only role enforcement (admin/auditor role injection rejected via 422).
- Argon2id password hashing (never plaintext), HttpOnly refresh cookie + CSRF, and audit logging.
- Automatic `doctor_patient_assignments` creation for all 100 demo patients without duplicates.
- Full clinical workflow access (directory, profiles, timeline, diagnoses, labs, trends,
  medications, procedures, ICU stays, transfers, services, microbiology, handoff, Q&A,
  hybrid retrieval, and isolated per-doctor chatbot).
- Existing doctor backfill idempotency while preserving admin and auditor boundaries.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.auth_crypto import hash_password
from backend.core.config import AppSettings
from backend.db.models import (
    Admission,
    AuditLog,
    Base,
    DItem,
    DLabItem,
    DIcdDiagnosis,
    DIcdProcedure,
    DiagnosisIcd,
    DoctorPatientAssignment,
    IcuStay,
    LabEvent,
    MicrobiologyEvent,
    Patient,
    Prescription,
    ProcedureIcd,
    Service,
    Transfer,
    User,
)
from backend.main import create_app
from backend.services.assignment_provisioning import (
    assign_all_demo_patients_to_doctor,
    backfill_all_doctor_assignments,
)

TEST_JWT_SECRET = "doctor-signup-demo-access-jwt-secret-key-0123456789abcdef"
STRONG_PW = "ClaraDoctor!2026#Secure"


def _build_100_patient_app(**settings_overrides: Any) -> tuple[Any, Engine, sessionmaker]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    tables = [t for name, t in Base.metadata.tables.items() if name != "clinical_embeddings"]
    Base.metadata.create_all(bind=engine, tables=tables)
    SessionLocal = sessionmaker(bind=engine, future=True)

    with SessionLocal() as db:
        # Dictionary entries
        db.add(DIcdDiagnosis(icd_code="I10", icd_version=10, long_title="Essential hypertension"))
        db.add(DIcdProcedure(icd_code="0016", icd_version=10, long_title="Bypass Coronary Artery"))
        db.add(DLabItem(itemid=50912, label="Creatinine", fluid="Blood", category="Chemistry"))
        db.add(
            DItem(
                itemid=220045,
                label="Heart Rate",
                abbreviation="HR",
                linksto="chartevents",
                category="Routine Vital Signs",
                unitname="bpm",
                param_type="Numeric",
            )
        )

        # Seed 100 synthetic demo patients (real cohort size)
        patients = [
            Patient(
                subject_id=100001 + i,
                gender="F" if i % 2 == 0 else "M",
                anchor_age=40 + (i % 45),
                anchor_year=2140,
                anchor_year_group="2014 - 2016",
            )
            for i in range(100)
        ]
        db.add_all(patients)
        db.flush()

        # Populate rich multi-domain clinical records on first patient (100001)
        sid = 100001
        hadm = 200001
        db.add(
            Admission(
                hadm_id=hadm,
                subject_id=sid,
                admittime=datetime(2140, 3, 1, 9, 0),
                dischtime=datetime(2140, 3, 5, 14, 0),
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
        db.flush()
        db.add(DiagnosisIcd(subject_id=sid, hadm_id=hadm, seq_num=1, icd_code="I10", icd_version=10))
        db.add(
            ProcedureIcd(
                subject_id=sid,
                hadm_id=hadm,
                seq_num=1,
                chartdate=datetime(2140, 3, 2).date(),
                icd_code="0016",
                icd_version=10,
            )
        )
        db.add(
            LabEvent(
                labevent_id=900001,
                subject_id=sid,
                hadm_id=hadm,
                specimen_id=800001,
                itemid=50912,
                charttime=datetime(2140, 3, 2, 7, 0),
                value="1.2",
                valuenum=1.2,
                valueuom="mg/dL",
                ref_range_lower=0.5,
                ref_range_upper=1.2,
                flag="normal",
            )
        )
        db.add(
            Prescription(
                prescription_id=910001,
                subject_id=sid,
                hadm_id=hadm,
                pharmacy_id=700001,
                starttime=datetime(2140, 3, 1, 12, 0),
                stoptime=datetime(2140, 3, 5, 10, 0),
                drug_type="MAIN",
                drug="Synthetic Lisinopril",
                dose_val_rx="10",
                dose_unit_rx="mg",
                route="PO",
                is_stoptime_before_starttime=False,
            )
        )
        db.add(
            IcuStay(
                stay_id=300001,
                subject_id=sid,
                hadm_id=hadm,
                first_careunit="MICU",
                last_careunit="MICU",
                intime=datetime(2140, 3, 1, 10, 0),
                outtime=datetime(2140, 3, 3, 10, 0),
                los=2.0,
            )
        )
        db.add(
            Transfer(
                transfer_id=400001,
                subject_id=sid,
                hadm_id=hadm,
                eventtype="admit",
                careunit="MICU",
                intime=datetime(2140, 3, 1, 9, 30),
                outtime=datetime(2140, 3, 3, 10, 0),
            )
        )
        db.add(
            Service(
                subject_id=sid,
                hadm_id=hadm,
                transfertime=datetime(2140, 3, 1, 9, 15),
                prev_service=None,
                curr_service="MED",
            )
        )
        db.add(
            MicrobiologyEvent(
                microevent_id=500001,
                subject_id=sid,
                hadm_id=hadm,
                micro_specimen_id=510001,
                chartdate=datetime(2140, 3, 2).date(),
                charttime=datetime(2140, 3, 2, 8, 0),
                spec_itemid=70012,
                spec_type_desc="BLOOD CULTURE",
                test_seq=1,
                test_itemid=90001,
                test_name="BLOOD CULTURE",
            )
        )

        # Seed existing admin and auditor accounts
        db.add_all(
            [
                User(
                    email="admin@hospital.org",
                    full_name="System Admin",
                    password_hash=hash_password(STRONG_PW),
                    role="admin",
                    department="Clinical Informatics",
                    is_active=True,
                ),
                User(
                    email="auditor@hospital.org",
                    full_name="Compliance Auditor",
                    password_hash=hash_password(STRONG_PW),
                    role="auditor",
                    department="Compliance",
                    is_active=True,
                ),
            ]
        )
        db.commit()

    defaults: dict[str, Any] = {
        "APP_ENV": "test",
        "API_AUTH_ENABLED": True,
        "JWT_SECRET_KEY": TEST_JWT_SECRET,
        "JWT_ALGORITHM": "HS256",
        "CORS_ORIGINS": "http://localhost:3000,http://127.0.0.1:3000",
        "ENABLE_DETERMINISTIC_FALLBACK": True,
        "ALLOW_EXTERNAL_LLM": False,
        "AUTO_ASSIGN_DEMO_PATIENTS_ON_SIGNUP": True,
        "RATE_LIMIT_ENABLED": True,
        "RATE_LIMIT_REGISTER_PER_HOUR": 20,
    }
    defaults.update(settings_overrides)
    app = create_app(settings=AppSettings(**defaults), db_engine=engine)
    return app, engine, SessionLocal


def test_01_public_doctor_signup_validation_hashing_duplicate_and_role_enforcement() -> None:
    app, engine, SessionLocal = _build_100_patient_app()
    try:
        with TestClient(app) as client:
            origin = {"Origin": "http://localhost:3000"}

            # 1. Invalid email rejected
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={
                        "full_name": "Dr. Bad Email",
                        "email": "not-an-email",
                        "password": STRONG_PW,
                        "department": "Internal Medicine",
                    },
                    headers=origin,
                ).status_code
                == 422
            )

            # 2. Weak password rejected
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={
                        "full_name": "Dr. Weak Pass",
                        "email": "dr.weak@hospital.org",
                        "password": "short",
                        "department": "Internal Medicine",
                    },
                    headers=origin,
                ).status_code
                == 422
            )

            # 3. Role escalation attempts (admin/auditor) rejected via extra="forbid"
            for forbidden_role in ("admin", "auditor"):
                r_escalate = client.post(
                    "/api/v1/auth/register",
                    json={
                        "full_name": "Attempted Escalation",
                        "email": f"esc.{forbidden_role}@hospital.org",
                        "password": STRONG_PW,
                        "department": "IT",
                        "role": forbidden_role,
                    },
                    headers=origin,
                )
                assert r_escalate.status_code == 422

            # 4. Valid doctor signup succeeds (201), sets HttpOnly refresh + CSRF cookies, hashes password
            reg = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Dr. Maya Patel",
                    "email": "Dr.Patel@Hospital.org",
                    "password": STRONG_PW,
                    "department": "Internal Medicine",
                },
                headers=origin,
            )
            assert reg.status_code == 201, reg.text
            body = reg.json()
            assert body["user"]["role"] == "doctor"
            assert body["user"]["is_active"] is True
            assert body["user"]["email"] == "dr.patel@hospital.org"
            assert body["user"]["department"] == "Internal Medicine"
            assert "refresh_token" not in body
            assert reg.cookies.get("clara_refresh_token")
            assert reg.cookies.get("clara_csrf_token") == body["csrf_token"]

            # Verify Argon2id storage (zero plaintext) and audit event persisted
            with SessionLocal() as db:
                db_user = db.execute(
                    select(User).where(User.email == "dr.patel@hospital.org")
                ).scalar_one()
                assert db_user.password_hash.startswith("$argon2id$")
                assert STRONG_PW not in db_user.password_hash
                reg_audit = db.execute(
                    select(AuditLog).where(AuditLog.action == "auth.register.success")
                ).scalar_one()
                assert reg_audit.actor_user_id == db_user.user_id
                assert reg_audit.details.get("assigned_patients") == 100

            # 5. Duplicate email (case-insensitive) rejected with 409
            dup = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Duplicate Doctor",
                    "email": "DR.PATEL@hospital.org",
                    "password": STRONG_PW,
                    "department": "Cardiology",
                },
                headers=origin,
            )
            assert dup.status_code == 409

            # 6. Registered doctor cannot access admin or auditor endpoints (403)
            doc_h = {"Authorization": f"Bearer {body['access_token']}"}
            assert client.get("/api/v1/admin/users", headers=doc_h).status_code == 403
            assert client.get("/api/v1/security/overview", headers=doc_h).status_code == 403
            assert client.get("/api/v1/security/audit-logs", headers=doc_h).status_code == 403

            # 7. Logout + re-login with registered credentials + invalid login rejection
            assert (
                client.post(
                    "/api/v1/auth/logout",
                    headers={**doc_h, **origin, "X-CSRF-Token": body["csrf_token"]},
                ).status_code
                == 200
            )
            assert (
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "dr.patel@hospital.org", "password": "WrongPassword!999"},
                    headers=origin,
                ).status_code
                == 401
            )
            relogin = client.post(
                "/api/v1/auth/login",
                json={"email": "dr.patel@hospital.org", "password": STRONG_PW},
                headers=origin,
            )
            assert relogin.status_code == 200
            assert relogin.json()["user"]["role"] == "doctor"
    finally:
        engine.dispose()


def test_02_automatic_assignment_of_all_100_demo_patients_full_workflow_and_chat_isolation() -> None:
    app, engine, SessionLocal = _build_100_patient_app()
    try:
        with TestClient(app) as client:
            origin = {"Origin": "http://localhost:3000"}

            # Register Doctor 1 -> automatically gets all 100 patients
            reg1 = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Dr. First",
                    "email": "doctor1@hospital.org",
                    "password": STRONG_PW,
                    "department": "Internal Medicine",
                },
                headers=origin,
            )
            assert reg1.status_code == 201
            doc1_id = reg1.json()["user"]["user_id"]
            doc1_h = {"Authorization": f"Bearer {reg1.json()['access_token']}"}

            with SessionLocal() as db:
                assigned_cnt = db.execute(
                    select(func.count(DoctorPatientAssignment.assignment_id)).where(
                        DoctorPatientAssignment.doctor_user_id == doc1_id,
                        DoctorPatientAssignment.is_active.is_(True),
                    )
                ).scalar_one()
                assert assigned_cnt == 100

            # Dashboard / Patient directory shows all 100 patients
            dir_resp = client.get("/api/v1/patients?limit=20&offset=0", headers=doc1_h)
            assert dir_resp.status_code == 200
            assert dir_resp.json()["pagination"]["total"] == 100
            assert len(dir_resp.json()["items"]) == 20

            # Verify direct profile access across first, middle, and 100th patient
            for sid in (100001, 100050, 100100):
                assert client.get(f"/api/v1/patients/{sid}", headers=doc1_h).status_code == 200

            # Verify every clinical module works for newly registered doctor on patient 100001
            for path in (
                "/api/v1/patients/100001/admissions",
                "/api/v1/patients/100001/diagnoses",
                "/api/v1/patients/100001/labs",
                "/api/v1/patients/100001/labs/history",
                "/api/v1/patients/100001/labs/recent",
                "/api/v1/patients/100001/labs/trends",
                "/api/v1/patients/100001/labs/trends/50912",
                "/api/v1/patients/100001/medications",
                "/api/v1/patients/100001/procedures",
                "/api/v1/patients/100001/icu-stays",
                "/api/v1/patients/100001/transfers",
                "/api/v1/patients/100001/services",
                "/api/v1/patients/100001/microbiology",
                "/api/v1/patients/100001/timeline",
                "/api/v1/patients/100001/handoff-summary?use_llm=false",
            ):
                resp = client.get(path, headers=doc1_h)
                assert resp.status_code == 200, f"Failed GET {path}: {resp.status_code}"

            assert (
                client.post(
                    "/api/v1/patients/100001/ask",
                    json={"question": "What medications were recorded?", "use_llm": False},
                    headers=doc1_h,
                ).status_code
                == 200
            )
            assert (
                client.post(
                    "/api/v1/patients/100001/retrieve",
                    json={"question": "diagnoses", "retrieval_mode": "sql"},
                    headers=doc1_h,
                ).status_code
                == 200
            )

            # Doctor 1 sends a private chat message on patient 100001
            c1 = client.post(
                "/api/v1/patients/100001/chat",
                json={"message": "What medications were recorded?", "use_llm": False},
                headers=doc1_h,
            )
            assert c1.status_code == 200
            doc1_session_id = c1.json()["session_id"]

            # Register Doctor 2 -> also gets all 100 patients, but CANNOT see Doctor 1's chat!
            client.cookies.clear()
            reg2 = client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Dr. Second",
                    "email": "doctor2@hospital.org",
                    "password": STRONG_PW,
                    "department": "Cardiology",
                },
                headers=origin,
            )
            assert reg2.status_code == 201
            doc2_h = {"Authorization": f"Bearer {reg2.json()['access_token']}"}
            assert (
                client.get("/api/v1/patients?limit=1", headers=doc2_h).json()["pagination"]["total"]
                == 100
            )

            doc2_hist = client.get("/api/v1/patients/100001/chat/history", headers=doc2_h)
            assert doc2_hist.status_code == 200
            assert doc2_hist.json()["message_count"] == 0
            assert doc2_hist.json()["session_id"] != doc1_session_id
            # Direct access to Doctor 1's session ID is forbidden/not found
            assert (
                client.get(
                    f"/api/v1/patients/100001/chat/sessions/{doc1_session_id}",
                    headers=doc2_h,
                ).status_code
                in {403, 404}
            )
    finally:
        engine.dispose()


def test_03_existing_doctor_backfill_idempotency_and_admin_auditor_boundaries() -> None:
    app, engine, SessionLocal = _build_100_patient_app()
    try:
        with SessionLocal() as db:
            # Seed two pre-existing doctors (one with 0 assignments, one with 15 partial assignments)
            d_empty = User(
                email="existing.empty@hospital.org",
                full_name="Dr. Existing Empty",
                password_hash=hash_password(STRONG_PW),
                role="doctor",
                department="Medicine",
                is_active=True,
            )
            d_partial = User(
                email="existing.partial@hospital.org",
                full_name="Dr. Existing Partial",
                password_hash=hash_password(STRONG_PW),
                role="doctor",
                department="Surgery",
                is_active=True,
            )
            db.add_all([d_empty, d_partial])
            db.flush()
            for i in range(15):
                db.add(
                    DoctorPatientAssignment(
                        doctor_user_id=d_partial.user_id,
                        subject_id=100001 + i,
                        is_active=True,
                    )
                )
            db.commit()
            empty_id = d_empty.user_id
            partial_id = d_partial.user_id

            # First backfill run
            res1 = backfill_all_doctor_assignments(db)
            assert res1["total_patients_in_db"] == 100
            assert res1["doctors_processed"] == 2
            assert res1["total_assignments_created"] == 185  # 100 + 85 missing

            # Re-running backfill is 100% idempotent (0 duplicates created)
            res2 = backfill_all_doctor_assignments(db)
            assert res2["total_assignments_created"] == 0

            # Duplicate-safe helper also creates 0 on repeated call
            assert assign_all_demo_patients_to_doctor(db, doctor_user_id=empty_id) == 0

            # Verify exact counts: both doctors have 100, auditor still has 0!
            auditor = db.execute(
                select(User).where(User.email == "auditor@hospital.org")
            ).scalar_one()
            for uid, expected in ((empty_id, 100), (partial_id, 100), (auditor.user_id, 0)):
                cnt = db.execute(
                    select(func.count(DoctorPatientAssignment.assignment_id)).where(
                        DoctorPatientAssignment.doctor_user_id == uid,
                        DoctorPatientAssignment.is_active.is_(True),
                    )
                ).scalar_one()
                assert cnt == expected

        # Verify live role boundaries: admin sees all 100, backfilled doctor sees all 100, auditor stays read-only/restricted
        with TestClient(app) as client:
            origin = {"Origin": "http://localhost:3000"}
            admin_t = client.post(
                "/api/v1/auth/login",
                json={"email": "admin@hospital.org", "password": STRONG_PW},
                headers=origin,
            ).json()["access_token"]
            aud_t = client.post(
                "/api/v1/auth/login",
                json={"email": "auditor@hospital.org", "password": STRONG_PW},
                headers=origin,
            ).json()["access_token"]
            doc_t = client.post(
                "/api/v1/auth/login",
                json={"email": "existing.empty@hospital.org", "password": STRONG_PW},
                headers=origin,
            ).json()["access_token"]

            assert (
                client.get(
                    "/api/v1/patients?limit=1",
                    headers={"Authorization": f"Bearer {admin_t}"},
                ).json()["pagination"]["total"]
                == 100
            )
            assert (
                client.get(
                    "/api/v1/patients?limit=1",
                    headers={"Authorization": f"Bearer {doc_t}"},
                ).json()["pagination"]["total"]
                == 100
            )
            assert (
                client.get(
                    "/api/v1/patients?limit=1",
                    headers={"Authorization": f"Bearer {aud_t}"},
                ).json()["pagination"]["total"]
                == 0
            )
            # Auditor still blocked from clinical generation & admin writes
            assert (
                client.get(
                    "/api/v1/patients/100001/handoff-summary?use_llm=false",
                    headers={"Authorization": f"Bearer {aud_t}"},
                ).status_code
                == 403
            )
            assert (
                client.post(
                    "/api/v1/admin/users",
                    json={},
                    headers={"Authorization": f"Bearer {aud_t}"},
                ).status_code
                == 403
            )
    finally:
        engine.dispose()
