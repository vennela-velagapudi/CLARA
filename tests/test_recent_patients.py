"""Backend tests for personalized, persistent per-doctor recently opened patients.

Verifies:
1. Opening a patient creates a persistent `doctor_recent_patients` entry.
2. Reopening the same patient updates `last_opened_at` in place without duplicates.
3. Recent patients are returned sorted descending by `last_opened_at`.
4. Only the latest 6 unique patients are returned by default (configurable via `limit`).
5. Recent activity persists across logout and fresh login.
6. Different doctors maintain strictly isolated recent-patient lists.
7. One doctor cannot read or modify another doctor's recent activity.
8. Unauthorized/unassigned or revoked patients cannot be accessed or recorded.
9. Existing patient-specific clinical routes continue working cleanly.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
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
    Base,
    DoctorPatientAssignment,
    DoctorRecentPatient,
    IcuStay,
    Patient,
    User,
)
from backend.main import create_app
from backend.services.recent_patient_service import RecentPatientService

TEST_JWT_SECRET = "recent-patients-test-jwt-secret-key-0123456789abcdef0123"
STRONG_PW = "ClaraDoctor!2026#Secure"


def _build_recent_test_app() -> tuple[Any, Engine, sessionmaker, dict[str, int]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    tables = [t for name, t in Base.metadata.tables.items() if name != "clinical_embeddings"]
    Base.metadata.create_all(bind=engine, tables=tables)
    SessionLocal = sessionmaker(bind=engine, future=True)

    ids: dict[str, int] = {}
    with SessionLocal() as db:
        # Seed 10 patients (100001..100010); 100010 will remain unassigned to Doctor A
        for i in range(10):
            sid = 100001 + i
            db.add(
                Patient(
                    subject_id=sid,
                    gender="F" if i % 2 == 0 else "M",
                    anchor_age=45 + i,
                    anchor_year=2140,
                    anchor_year_group="2014 - 2016",
                )
            )
        db.flush()

        # Add sample admission & ICU stay to 100001 for enriched count verification
        db.add(
            Admission(
                hadm_id=200001,
                subject_id=100001,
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
        db.add(
            IcuStay(
                stay_id=300001,
                subject_id=100001,
                hadm_id=200001,
                first_careunit="MICU",
                last_careunit="MICU",
                intime=datetime(2140, 3, 1, 10, 0),
                outtime=datetime(2140, 3, 3, 10, 0),
                los=2.0,
            )
        )

        pw_hash = hash_password(STRONG_PW)
        doc_a = User(
            email="dr.alice@hospital.org",
            full_name="Dr. Alice Chen",
            password_hash=pw_hash,
            role="doctor",
            department="Internal Medicine",
            is_active=True,
        )
        doc_b = User(
            email="dr.bob@hospital.org",
            full_name="Dr. Bob Rivera",
            password_hash=pw_hash,
            role="doctor",
            department="Cardiology",
            is_active=True,
        )
        db.add_all([doc_a, doc_b])
        db.flush()
        ids["doc_a"] = doc_a.user_id
        ids["doc_b"] = doc_b.user_id

        # Assign 100001..100009 to Doctor A (100010 is NOT assigned to Doctor A)
        for sid in range(100001, 100010):
            db.add(DoctorPatientAssignment(doctor_user_id=doc_a.user_id, subject_id=sid, is_active=True))

        # Assign 100001, 100008, 100010 to Doctor B
        for sid in (100001, 100008, 100010):
            db.add(DoctorPatientAssignment(doctor_user_id=doc_b.user_id, subject_id=sid, is_active=True))

        db.commit()

    settings = AppSettings(
        api_auth_enabled=True,
        jwt_secret_key=TEST_JWT_SECRET,
        rate_limit_enabled=False,
    )
    app = create_app(settings=settings, db_engine=engine)
    return app, engine, SessionLocal, ids


def _login(client: TestClient, email: str) -> tuple[dict[str, str], str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    headers = {"Authorization": f"Bearer {data['access_token']}"}
    return headers, data["csrf_token"]


def test_open_reopen_sort_limit_and_logout_persistence() -> None:
    app, _, SessionLocal, ids = _build_recent_test_app()
    with TestClient(app) as client:
        headers_a, csrf_a = _login(client, "dr.alice@hospital.org")

        # 0. Brand-new doctor starts with empty recent patients
        empty = client.get("/api/v1/patients/recent", headers=headers_a)
        assert empty.status_code == 200
        assert empty.json() == {"items": [], "total": 0}

        # 1. Opening a patient via GET /patients/{id} creates a recent activity entry
        r1 = client.get("/api/v1/patients/100001", headers=headers_a)
        assert r1.status_code == 200
        recent_after_1 = client.get("/api/v1/patients/recent", headers=headers_a).json()
        assert recent_after_1["total"] == 1
        assert recent_after_1["items"][0]["subject_id"] == 100001
        assert recent_after_1["items"][0]["admission_count"] == 1
        assert recent_after_1["items"][0]["icu_stay_count"] == 1

        # 2. Record 8 unique patients with deterministic ascending timestamps
        base_time = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        with SessionLocal() as db:
            svc = RecentPatientService(db)
            for idx, sid in enumerate(range(100001, 100009)):
                svc.record_patient_open(
                    doctor_user_id=ids["doc_a"],
                    subject_id=sid,
                    opened_at=base_time + timedelta(minutes=idx * 5),
                )

        # 3 & 4. Sorted descending by last_opened_at, capped at 6 unique patients
        top6 = client.get("/api/v1/patients/recent", headers=headers_a).json()
        assert top6["total"] == 6
        assert [p["subject_id"] for p in top6["items"]] == [
            100008,
            100007,
            100006,
            100005,
            100004,
            100003,
        ]

        # 2 (reopen). Reopening 100001 via POST /patients/100001/open updates timestamp & moves to top without duplicating
        reopen = client.post("/api/v1/patients/100001/open", headers=headers_a)
        assert reopen.status_code == 200
        assert reopen.json()["subject_id"] == 100001

        with SessionLocal() as db:
            row_count = db.execute(
                select(func.count(DoctorRecentPatient.activity_id)).where(
                    DoctorRecentPatient.doctor_user_id == ids["doc_a"],
                    DoctorRecentPatient.subject_id == 100001,
                )
            ).scalar_one()
            assert row_count == 1

        top6_after_reopen = client.get("/api/v1/patients/recent", headers=headers_a).json()
        assert top6_after_reopen["total"] == 6
        assert [p["subject_id"] for p in top6_after_reopen["items"]] == [
            100001,
            100008,
            100007,
            100006,
            100005,
            100004,
        ]

        # 5. Persists across logout and fresh login
        logout_resp = client.post(
            "/api/v1/auth/logout",
            headers={**headers_a, "X-CSRF-Token": csrf_a},
        )
        assert logout_resp.status_code == 200

        fresh_headers_a, _ = _login(client, "dr.alice@hospital.org")
        persisted = client.get("/api/v1/patients/recent", headers=fresh_headers_a).json()
        assert [p["subject_id"] for p in persisted["items"]] == [
            100001,
            100008,
            100007,
            100006,
            100005,
            100004,
        ]


def test_cross_doctor_isolation_and_authorization_enforcement() -> None:
    app, _, SessionLocal, ids = _build_recent_test_app()
    with TestClient(app) as client:
        headers_a, _ = _login(client, "dr.alice@hospital.org")
        headers_b, _ = _login(client, "dr.bob@hospital.org")

        # Doctor A opens 100002 & 100003
        assert client.get("/api/v1/patients/100002", headers=headers_a).status_code == 200
        assert client.post("/api/v1/patients/100003/open", headers=headers_a).status_code == 200

        # Doctor B opens 100010 (which Doctor A is NOT assigned to)
        assert client.get("/api/v1/patients/100010", headers=headers_b).status_code == 200

        # 6 & 7. Each doctor sees ONLY their own recent patients, ignoring any spoofed query params
        recent_a = client.get(
            f"/api/v1/patients/recent?doctor_user_id={ids['doc_b']}",
            headers=headers_a,
        ).json()
        recent_b = client.get(
            f"/api/v1/patients/recent?doctor_user_id={ids['doc_a']}",
            headers=headers_b,
        ).json()

        assert {p["subject_id"] for p in recent_a["items"]} == {100002, 100003}
        assert [p["subject_id"] for p in recent_b["items"]] == [100010]

        # 8. Unauthorized patient cannot be opened or recorded by Doctor A
        assert client.get("/api/v1/patients/100010", headers=headers_a).status_code == 403
        assert client.post("/api/v1/patients/100010/open", headers=headers_a).status_code == 403

        with SessionLocal() as db:
            unauth_rows = db.execute(
                select(func.count(DoctorRecentPatient.activity_id)).where(
                    DoctorRecentPatient.doctor_user_id == ids["doc_a"],
                    DoctorRecentPatient.subject_id == 100010,
                )
            ).scalar_one()
            assert unauth_rows == 0

        # Revoking Doctor A's assignment to 100002 excludes it from Doctor A's recent list
        with SessionLocal() as db:
            assignment = db.execute(
                select(DoctorPatientAssignment).where(
                    DoctorPatientAssignment.doctor_user_id == ids["doc_a"],
                    DoctorPatientAssignment.subject_id == 100002,
                )
            ).scalar_one()
            assignment.is_active = False
            db.commit()

        recent_a_after_revoke = client.get("/api/v1/patients/recent", headers=headers_a).json()
        assert [p["subject_id"] for p in recent_a_after_revoke["items"]] == [100003]

        # 11. Patient-specific clinical routes continue working normally
        assert client.get("/api/v1/patients/100001/admissions", headers=headers_a).status_code == 200
        assert client.get("/api/v1/patients/100001/timeline", headers=headers_a).status_code == 200
