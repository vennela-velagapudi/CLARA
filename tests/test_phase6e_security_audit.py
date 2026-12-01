"""Comprehensive Phase 6E tests for tamper-evident audit logging, shared rate limiting,
security headers, request correlation, and privacy sanitization.

All tests use synthetic in-memory or temp-file SQLite databases (zero real patient records).
"""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.auth_crypto import hash_password
from backend.core.config import AppSettings
from backend.core.exceptions import AuditWriteError, RateLimitExceededError, RateLimitStoreError
from backend.core.rate_limit import SharedRateLimiter
from backend.db.models import Admission, AuditLog, Base, Patient, Prescription, User
from backend.main import create_app
from backend.retrieval.audit_repository import GENESIS_HASH, AuditRepository
from backend.services.audit_service import AuditService, sanitize_audit_details

TEST_JWT_SECRET = "phase6e-security-audit-test-secret-key-9876543210-abcdef"
STRONG_PW = "ClaraPhase6E#Audit2026!"
STRONG_PW_2 = "ClaraPhase6E#Rotated2026!"


def _make_settings(**overrides: Any) -> AppSettings:
    defaults: dict[str, Any] = {
        "APP_ENV": "test",
        "API_AUTH_ENABLED": True,
        "JWT_SECRET_KEY": TEST_JWT_SECRET,
        "JWT_ALGORITHM": "HS256",
        "ACCESS_TOKEN_EXPIRE_MINUTES": 15,
        "REFRESH_TOKEN_EXPIRE_DAYS": 7,
        "AUTH_MAX_FAILED_LOGINS": 3,
        "AUTH_LOCKOUT_MINUTES": 15,
        "CORS_ORIGINS": "http://localhost:3000,http://127.0.0.1:3000",
        "ENABLE_DETERMINISTIC_FALLBACK": True,
        "ALLOW_EXTERNAL_LLM": False,
        "AUDIT_FAIL_CLOSED_CRITICAL": True,
        "RATE_LIMIT_ENABLED": True,
        "RATE_LIMIT_FAIL_CLOSED": True,
        "RATE_LIMIT_LOGIN_PER_MINUTE": 20,
        "RATE_LIMIT_LOGIN_IP_PER_MINUTE": 100,
        "RATE_LIMIT_REFRESH_PER_MINUTE": 30,
        "RATE_LIMIT_PASSWORD_CHANGE_PER_HOUR": 10,
        "RATE_LIMIT_ADMIN_WRITE_PER_MINUTE": 60,
        "RATE_LIMIT_CLINICAL_AI_PER_MINUTE": 30,
        "RATE_LIMIT_RETRIEVAL_PER_MINUTE": 60,
    }
    defaults.update(overrides)
    return AppSettings(**defaults)


def _create_sqlite_engine(db_path: Path | None = None) -> Engine:
    if db_path is None:
        engine = create_engine(
            "sqlite+pysqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )
    else:
        engine = create_engine(
            f"sqlite+pysqlite:///{db_path}",
            connect_args={"check_same_thread": False, "timeout": 30},
            future=True,
        )
    tables = [t for name, t in Base.metadata.tables.items() if name != "clinical_embeddings"]
    Base.metadata.create_all(bind=engine, tables=tables)
    return engine


def _seed_synthetic_data(engine: Engine) -> dict[str, int]:
    SessionLocal = sessionmaker(bind=engine, future=True)
    with SessionLocal() as db:
        admin = User(
            email="admin@clara.org",
            full_name="Dr. Admin Lead",
            password_hash=hash_password(STRONG_PW),
            role="admin",
            department="Clinical Governance",
            is_active=True,
        )
        doctor_a = User(
            email="doctor.a@clara.org",
            full_name="Dr. Alpha Attending",
            password_hash=hash_password(STRONG_PW),
            role="doctor",
            department="Internal Medicine",
            is_active=True,
        )
        doctor_b = User(
            email="doctor.b@clara.org",
            full_name="Dr. Beta Attending",
            password_hash=hash_password(STRONG_PW),
            role="doctor",
            department="Cardiology",
            is_active=True,
        )
        auditor = User(
            email="auditor@clara.org",
            full_name="Security Auditor",
            password_hash=hash_password(STRONG_PW),
            role="auditor",
            department="Compliance",
            is_active=True,
        )
        db.add_all([admin, doctor_a, doctor_b, auditor])
        db.add_all(
            [
                Patient(
                    subject_id=70001,
                    gender="F",
                    anchor_age=61,
                    anchor_year=2140,
                    anchor_year_group="2014 - 2016",
                ),
                Patient(
                    subject_id=70002,
                    gender="M",
                    anchor_age=54,
                    anchor_year=2141,
                    anchor_year_group="2014 - 2016",
                ),
            ]
        )
        db.flush()
        db.add(
            Admission(
                hadm_id=80001,
                subject_id=70001,
                admittime=datetime(2140, 3, 1, 10, 0, tzinfo=timezone.utc),
                dischtime=datetime(2140, 3, 4, 14, 0, tzinfo=timezone.utc),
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
        db.add(
            Prescription(
                prescription_id=700010,
                subject_id=70001,
                hadm_id=80001,
                pharmacy_id=555001,
                starttime=datetime(2140, 3, 1, 12, 0),
                drug_type="MAIN",
                drug="Synthetic BetaBlocker",
                dose_val_rx="25",
                dose_unit_rx="mg",
                route="PO",
                is_stoptime_before_starttime=False,
            )
        )
        db.commit()
        return {
            "admin_id": admin.user_id,
            "doctor_a_id": doctor_a.user_id,
            "doctor_b_id": doctor_b.user_id,
            "auditor_id": auditor.user_id,
        }


def _login(client: TestClient, email: str, password: str = STRONG_PW) -> dict[str, Any]:
    resp = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"Origin": "http://localhost:3000"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def env() -> Generator[tuple[TestClient, Engine, dict[str, int]], None, None]:
    engine = _create_sqlite_engine()
    ids = _seed_synthetic_data(engine)
    app = create_app(settings=_make_settings(), db_engine=engine)
    with TestClient(app) as client:
        yield client, engine, ids
    engine.dispose()


# ---------------------------------------------------------------------------
# 1. Tamper-evident hash chain, tampering detection & concurrency
# ---------------------------------------------------------------------------


def test_01_audit_hash_chain_verification_and_tampering_detection() -> None:
    engine = _create_sqlite_engine()
    settings = _make_settings()
    SessionLocal = sessionmaker(bind=engine, future=True)

    with SessionLocal() as db:
        service = AuditService(db=db, settings=settings)
        e1 = service.record_event(
            action="auth.login.success",
            resource_type="auth_session",
            resource_id="sess-1",
            outcome="success",
            http_status=200,
            request_id="req-chain-001",
            details={"reason": "initial"},
        )
        e2 = service.record_event(
            action="clinical.patient.viewed",
            resource_type="patient",
            resource_id="70001",
            subject_id=70001,
            outcome="success",
            http_status=200,
            request_id="req-chain-002",
        )
        e3 = service.record_event(
            action="auth.logout.success",
            resource_type="auth_session",
            resource_id="sess-1",
            outcome="success",
            http_status=200,
            request_id="req-chain-003",
        )
        assert e1 is not None and e2 is not None and e3 is not None
        assert e1.previous_hash == GENESIS_HASH
        assert e2.previous_hash == e1.event_hash
        assert e3.previous_hash == e2.event_hash

        ok = service.verify_chain()
        assert ok.valid is True
        assert ok.checked_count == 3
        assert ok.latest_event_id == e3.event_id
        assert ok.latest_event_hash == e3.event_hash
        assert ok.first_invalid_id is None
        assert "superuser" in ok.chain_limitation_note.lower()

        # Tamper with event 2's payload directly via SQL
        db.execute(
            text("UPDATE audit_logs SET outcome = 'denied' WHERE id = :row_id"),
            {"row_id": e2.id},
        )
        db.commit()

        tampered = service.verify_chain()
        assert tampered.valid is False
        assert tampered.first_invalid_id == e2.id
        assert tampered.first_invalid_event_id == e2.event_id
        assert tampered.failure_reason == "event_hash_mismatch"

        # Restore event 2 outcome, then tamper with event 3's previous_hash link
        db.execute(
            text("UPDATE audit_logs SET outcome = 'success' WHERE id = :row_id"),
            {"row_id": e2.id},
        )
        db.execute(
            text("UPDATE audit_logs SET previous_hash = :bad WHERE id = :row_id"),
            {"bad": "f" * 64, "row_id": e3.id},
        )
        db.commit()

        broken_link = service.verify_chain()
        assert broken_link.valid is False
        assert broken_link.first_invalid_id == e3.id
        assert broken_link.failure_reason == "previous_hash_mismatch"

        # Restore link, then delete middle row e2 -> event 3 previous_hash breaks
        db.execute(
            text("UPDATE audit_logs SET previous_hash = :good WHERE id = :row_id"),
            {"good": e2.event_hash, "row_id": e3.id},
        )
        db.execute(text("DELETE FROM audit_logs WHERE id = :row_id"), {"row_id": e2.id})
        db.commit()

        deleted_mid = service.verify_chain()
        assert deleted_mid.valid is False
        assert deleted_mid.first_invalid_id == e3.id
        assert deleted_mid.failure_reason == "previous_hash_mismatch"

    engine.dispose()


def test_02_concurrent_audit_inserts_produce_valid_linear_chain(tmp_path: Path) -> None:
    engine = _create_sqlite_engine(tmp_path / "concurrent_audit.db")
    settings = _make_settings()
    SessionLocal = sessionmaker(bind=engine, future=True)

    def _write_one(idx: int) -> str:
        with SessionLocal() as db:
            row = AuditService(db=db, settings=settings).record_event(
                action="clinical.patient.viewed",
                resource_type="patient",
                resource_id=str(70000 + idx),
                subject_id=70000 + idx,
                outcome="success",
                http_status=200,
                request_id=f"req-concurrent-{idx:03d}",
                details={"seq": idx},
                critical=True,
            )
            assert row is not None
            return row.event_hash

    with ThreadPoolExecutor(max_workers=6) as pool:
        hashes = list(pool.map(_write_one, range(24)))

    assert len(set(hashes)) == 24
    with SessionLocal() as db:
        result = AuditService(db=db, settings=settings).verify_chain()
        assert result.valid is True
        assert result.checked_count == 24

    engine.dispose()


# ---------------------------------------------------------------------------
# 2. Strict sanitization & fail-closed critical audit policy
# ---------------------------------------------------------------------------


def test_03_sanitization_strips_secrets_and_clinical_content() -> None:
    dirty = {
        "reason": "invalid_credentials",
        "password": "SuperSecretPassword123!",
        "refresh_token": "raw-refresh-secret",
        "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.signature1234567",
        "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.eyJ1IjoxfQ.abcdef12345",
        "cookie": "clara_refresh_token=secret",
        "prompt": "Patient chest pain history",
        "question": "What labs were abnormal?",
        "answer": "Creatinine 2.4 mg/dL",
        "clinical_note": "Free text clinical note",
        "diagnosis": "Acute kidney injury",
        "medication": "Metoprolol 25 mg",
        "client_tag_a": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.signature1234567",
        "client_tag_b": "Bearer abcdef1234567890",
        "safe_count": 3,
    }
    cleaned = sanitize_audit_details(dirty)
    assert cleaned["reason"] == "invalid_credentials"
    assert cleaned["safe_count"] == 3
    assert cleaned["client_tag_a"] == "[REDACTED]"
    assert cleaned["client_tag_b"] == "[REDACTED]"
    serialized = json.dumps(cleaned).lower()
    for forbidden in (
        "supersecretpassword",
        "raw-refresh-secret",
        "clara_refresh_token",
        "chest pain",
        "creatinine",
        "acute kidney",
        "metoprolol",
        "eyjhbg",
    ):
        assert forbidden not in serialized


def test_04_fail_closed_policy_on_critical_audit_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = _create_sqlite_engine()
    ids = _seed_synthetic_data(engine)
    assert ids["admin_id"] > 0

    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("Simulated audit storage outage")

    monkeypatch.setattr(AuditRepository, "append_event", _boom)

    SessionLocal = sessionmaker(bind=engine, future=True)
    with SessionLocal() as db:
        svc = AuditService(db=db, settings=_make_settings(AUDIT_FAIL_CLOSED_CRITICAL=True))
        with pytest.raises(AuditWriteError):
            svc.record_event(
                action="auth.login.success",
                resource_type="auth_session",
                outcome="success",
                critical=True,
            )
        # Non-critical event degrades gracefully
        assert (
            svc.record_event(
                action="clinical.patient.viewed",
                resource_type="patient",
                outcome="success",
                critical=False,
            )
            is None
        )

    # End-to-end HTTP check: critical login audit failure returns HTTP 503 + request_id
    app = create_app(settings=_make_settings(AUDIT_FAIL_CLOSED_CRITICAL=True), db_engine=engine)
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@clara.org", "password": STRONG_PW},
            headers={"Origin": "http://localhost:3000", "X-Request-ID": "req-failclosed-01"},
        )
        assert resp.status_code == 503
        body = resp.json()
        assert body["error"] == "audit_unavailable"
        assert body["request_id"] == "req-failclosed-01"
        assert resp.headers["X-Request-ID"] == "req-failclosed-01"

    engine.dispose()


# ---------------------------------------------------------------------------
# 3. Read-only Audit API RBAC, filtering, pagination & complete event coverage
# ---------------------------------------------------------------------------


def test_05_audit_api_rbac_filtering_immutability_and_full_event_coverage(
    env: tuple[TestClient, Engine, dict[str, int]],
) -> None:
    client, engine, ids = env

    # Verify AuditRepository exposes zero update/delete methods
    repo_methods = [m.lower() for m in dir(AuditRepository) if not m.startswith("_")]
    assert not any("update" in m or "delete" in m or "remove" in m for m in repo_methods)

    # 1. Unauthenticated -> 401
    assert client.get("/api/v1/security/audit-logs").status_code == 401
    assert client.get("/api/v1/security/audit-logs/verify").status_code == 401

    # 2. Failed login + lockout events for doctor_b
    for _ in range(2):
        r = client.post(
            "/api/v1/auth/login",
            json={"email": "doctor.b@clara.org", "password": "WrongPassword99!"},
            headers={"Origin": "http://localhost:3000"},
        )
        assert r.status_code == 401
    r_lock = client.post(
        "/api/v1/auth/login",
        json={"email": "doctor.b@clara.org", "password": "WrongPassword99!"},
        headers={"Origin": "http://localhost:3000"},
    )
    assert r_lock.status_code == 423

    # 3. Admin signs in, unlocks doctor_b, assigns 70001 to doctor_a, checks overview
    admin_login = _login(client, "admin@clara.org")
    admin_h = _auth_header(admin_login["access_token"])
    assert (
        client.patch(
            f"/api/v1/admin/users/{ids['doctor_b_id']}",
            json={"unlock_account": True},
            headers=admin_h,
        ).status_code
        == 200
    )
    assign_resp = client.post(
        "/api/v1/admin/assignments",
        json={"doctor_user_id": ids["doctor_a_id"], "subject_id": 70001},
        headers=admin_h,
    )
    assert assign_resp.status_code == 201
    assignment_id = assign_resp.json()["assignment_id"]
    assert client.delete(f"/api/v1/admin/assignments/{assignment_id}", headers=admin_h).status_code == 200
    assert (
        client.post(f"/api/v1/admin/assignments/{assignment_id}/restore", headers=admin_h).status_code
        == 200
    )

    # Create + role-change + deactivate + activate a temporary clinician account
    created_u = client.post(
        "/api/v1/admin/users",
        json={
            "email": "temp.clinician@clara.org",
            "full_name": "Dr. Temp Clinician",
            "role": "doctor",
            "password": STRONG_PW,
        },
        headers=admin_h,
    )
    assert created_u.status_code == 201
    temp_uid = created_u.json()["user_id"]
    assert (
        client.patch(
            f"/api/v1/admin/users/{temp_uid}",
            json={"role": "auditor"},
            headers=admin_h,
        ).status_code
        == 200
    )
    assert client.post(f"/api/v1/admin/users/{temp_uid}/deactivate", headers=admin_h).status_code == 200
    assert client.post(f"/api/v1/admin/users/{temp_uid}/activate", headers=admin_h).status_code == 200

    # 4. Doctor A signs in -> refresh rotation + replay detection + password change + denials + clinical access
    doc_login = _login(client, "doctor.a@clara.org")
    doc_h = _auth_header(doc_login["access_token"])
    csrf_1 = doc_login["csrf_token"]
    old_refresh_cookie = client.cookies.get("clara_refresh_token")
    assert old_refresh_cookie

    # Rotate refresh token once
    ref_ok = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "http://localhost:3000", "X-CSRF-Token": csrf_1},
    )
    assert ref_ok.status_code == 200
    doc_h = _auth_header(ref_ok.json()["access_token"])

    # Doctor tries audit logs -> 403 (triggers authz.rbac.denied)
    assert client.get("/api/v1/security/audit-logs", headers=doc_h).status_code == 403
    assert client.get("/api/v1/security/audit-logs/verify", headers=doc_h).status_code == 403

    # Doctor tries unassigned patient 70002 -> 403 (triggers authz.patient_access.denied)
    assert client.get("/api/v1/patients/70002", headers=doc_h).status_code == 403

    # Doctor accesses assigned patient 70001 clinical endpoints
    assert (
        client.get(
            "/api/v1/patients/70001",
            headers={**doc_h, "X-Request-ID": "req-clin-view-01"},
        ).status_code
        == 200
    )
    assert (
        client.get("/api/v1/patients/70001/handoff-summary?use_llm=false", headers=doc_h).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/patients/70001/ask",
            json={"question": "What medications were prescribed?", "use_llm": False},
            headers=doc_h,
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/v1/patients/70001/retrieve",
            json={"question": "medications", "retrieval_mode": "sql"},
            headers=doc_h,
        ).status_code
        == 200
    )
    assert client.get("/api/v1/patients/70001/chat/history", headers=doc_h).status_code == 200
    assert (
        client.post(
            "/api/v1/patients/70001/chat",
            json={"message": "What medications were prescribed?", "use_llm": False},
            headers=doc_h,
        ).status_code
        == 200
    )
    assert client.delete("/api/v1/patients/70001/chat/history", headers=doc_h).status_code == 200

    # Password change + logout
    assert (
        client.post(
            "/api/v1/auth/change-password",
            json={"current_password": STRONG_PW, "new_password": STRONG_PW_2},
            headers=doc_h,
        ).status_code
        == 200
    )

    # Trigger refresh replay using the old rotated cookie
    client.cookies.set("clara_refresh_token", old_refresh_cookie, path="/api/v1/auth")
    csrf_2 = ref_ok.json()["csrf_token"]
    ref_replay = client.post(
        "/api/v1/auth/refresh",
        headers={"Origin": "http://localhost:3000", "X-CSRF-Token": csrf_2},
    )
    assert ref_replay.status_code == 401

    # 5. Auditor signs in -> CAN read security overview, audit logs, and verify hash chain; CANNOT mutate
    aud_login = _login(client, "auditor@clara.org")
    aud_h = _auth_header(aud_login["access_token"])
    assert client.get("/api/v1/security/overview", headers=aud_h).status_code == 200

    # Zero mutation endpoints exist on /api/v1/security/audit-logs
    assert client.delete("/api/v1/security/audit-logs", headers=aud_h).status_code == 405
    assert client.patch("/api/v1/security/audit-logs", headers=aud_h).status_code == 405

    # Limit > 100 rejected
    assert client.get("/api/v1/security/audit-logs?limit=101", headers=aud_h).status_code == 422

    # Filtered lookup by request_id
    filtered = client.get(
        "/api/v1/security/audit-logs?request_id=req-clin-view-01",
        headers=aud_h,
    )
    assert filtered.status_code == 200
    f_items = filtered.json()["items"]
    assert len(f_items) == 1
    assert f_items[0]["action"] == "clinical.patient.viewed"
    assert f_items[0]["subject_id"] == 70001
    assert f_items[0]["request_id"] == "req-clin-view-01"

    # Full chain verification via API
    verify_resp = client.get("/api/v1/security/audit-logs/verify", headers=aud_h)
    assert verify_resp.status_code == 200
    v_body = verify_resp.json()
    assert v_body["valid"] is True
    assert v_body["checked_count"] >= 20

    # Inspect all persisted events: check required actions, zero duplicates per (request_id, action), zero sensitive leaks
    SessionLocal = sessionmaker(bind=engine, future=True)
    with SessionLocal() as db:
        rows = db.execute(select(AuditLog).order_by(AuditLog.id.asc())).scalars().all()
        actions = {r.action for r in rows}
        expected_actions = {
            "auth.login.failure",
            "auth.login.locked",
            "auth.login.success",
            "auth.refresh.success",
            "auth.refresh.replay_detected",
            "auth.password.change.success",
            "authz.rbac.denied",
            "authz.patient_access.denied",
            "admin.user.created",
            "admin.user.updated",
            "admin.user.role_changed",
            "admin.user.deactivated",
            "admin.user.activated",
            "admin.assignment.created",
            "admin.assignment.revoked",
            "admin.assignment.restored",
            "security.overview.viewed",
            "security.audit_logs.viewed",
            "security.audit_chain.verified",
            "clinical.patient.viewed",
            "clinical.summary.generated",
            "clinical.qa.requested",
            "clinical.retrieval.requested",
            "clinical.chat.accessed",
            "clinical.chat.message_sent",
            "clinical.chat.cleared",
        }
        missing = expected_actions - actions
        assert not missing, f"Missing expected audit actions: {missing}"

        # Zero duplicate (request_id, action) pairs
        seen_pairs: set[tuple[str | None, str]] = set()
        for r in rows:
            pair = (r.request_id, r.action)
            assert pair not in seen_pairs, f"Duplicate audit event detected for {pair}"
            seen_pairs.add(pair)
            blob = json.dumps(r.details).lower()
            assert STRONG_PW.lower() not in blob
            assert STRONG_PW_2.lower() not in blob
            assert "synthetic betablocker" not in blob
            assert "what medications were prescribed" not in blob


# ---------------------------------------------------------------------------
# 4. Shared PostgreSQL/SQL-backed Rate Limiting
# ---------------------------------------------------------------------------


def test_06_login_rate_limiting_per_account_and_per_ip_isolation() -> None:
    engine = _create_sqlite_engine()
    _seed_synthetic_data(engine)
    settings = _make_settings(
        RATE_LIMIT_LOGIN_PER_MINUTE=2,
        RATE_LIMIT_LOGIN_IP_PER_MINUTE=5,
        AUTH_MAX_FAILED_LOGINS=10,
    )
    app = create_app(settings=settings, db_engine=engine)
    with TestClient(app) as client:
        # Account A hits its 2/min per-account limit on attempt #3
        for _ in range(2):
            r = client.post(
                "/api/v1/auth/login",
                json={"email": "doctor.a@clara.org", "password": "WrongPassword1!"},
                headers={"Origin": "http://localhost:3000"},
            )
            assert r.status_code == 401
            assert "X-RateLimit-Limit" in r.headers

        r_blocked = client.post(
            "/api/v1/auth/login",
            json={"email": "doctor.a@clara.org", "password": STRONG_PW},
            headers={"Origin": "http://localhost:3000", "X-Request-ID": "req-rl-login-01"},
        )
        assert r_blocked.status_code == 429
        assert int(r_blocked.headers["Retry-After"]) >= 1
        assert r_blocked.headers["X-RateLimit-Remaining"] == "0"
        assert r_blocked.json()["error"] == "rate_limit_exceeded"
        assert r_blocked.json()["request_id"] == "req-rl-login-01"

        # Account B from the SAME hospital IP can still log in cleanly!
        r_b = client.post(
            "/api/v1/auth/login",
            json={"email": "doctor.b@clara.org", "password": STRONG_PW},
            headers={"Origin": "http://localhost:3000"},
        )
        assert r_b.status_code == 200

        # Volumetric flood from same IP hits the per-IP burst ceiling (5/min)
        # Already consumed 4 IP hits (3 on doctor.a + 1 on doctor.b); 5th passes, 6th -> 429
        r5 = client.post(
            "/api/v1/auth/login",
            json={"email": "auditor@clara.org", "password": STRONG_PW},
            headers={"Origin": "http://localhost:3000"},
        )
        assert r5.status_code == 200
        r6 = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@clara.org", "password": STRONG_PW},
            headers={"Origin": "http://localhost:3000"},
        )
        assert r6.status_code == 429
        assert int(r6.headers["Retry-After"]) >= 1

    engine.dispose()


def test_07_authenticated_user_rate_limit_isolation() -> None:
    engine = _create_sqlite_engine()
    ids = _seed_synthetic_data(engine)
    settings = _make_settings(RATE_LIMIT_CLINICAL_AI_PER_MINUTE=2)
    app = create_app(settings=settings, db_engine=engine)

    with TestClient(app) as client:
        admin_h = _auth_header(_login(client, "admin@clara.org")["access_token"])
        # Assign patient 70001 to both doctor A and doctor B
        for uid in (ids["doctor_a_id"], ids["doctor_b_id"]):
            assert (
                client.post(
                    "/api/v1/admin/assignments",
                    json={"doctor_user_id": uid, "subject_id": 70001},
                    headers=admin_h,
                ).status_code
                == 201
            )

        doc_a_h = _auth_header(_login(client, "doctor.a@clara.org")["access_token"])
        doc_b_h = _auth_header(_login(client, "doctor.b@clara.org")["access_token"])

        # Doctor A consumes quota of 2 -> 3rd request returns 429
        assert (
            client.get("/api/v1/patients/70001/handoff-summary?use_llm=false", headers=doc_a_h).status_code
            == 200
        )
        assert (
            client.get("/api/v1/patients/70001/handoff-summary?use_llm=false", headers=doc_a_h).status_code
            == 200
        )
        blocked = client.get(
            "/api/v1/patients/70001/handoff-summary?use_llm=false",
            headers=doc_a_h,
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) >= 1

        # Doctor B on the SAME IP is unaffected!
        ok_b = client.get(
            "/api/v1/patients/70001/handoff-summary?use_llm=false",
            headers=doc_b_h,
        )
        assert ok_b.status_code == 200

    engine.dispose()


def test_08_rate_limit_window_expiry_concurrency_and_store_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = _create_sqlite_engine(tmp_path / "rl_concurrency.db")
    SessionLocal = sessionmaker(bind=engine, future=True)

    # 1. Deterministic window expiry & reset
    clock = [datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)]
    with SessionLocal() as db:
        limiter = SharedRateLimiter(db=db, settings=_make_settings(), now_fn=lambda: clock[0])
        d1 = limiter.check_and_consume(
            bucket_key="unit:expiry", limit=2, window_seconds=60, scope_label="unit"
        )
        assert d1.remaining == 1
        d2 = limiter.check_and_consume(
            bucket_key="unit:expiry", limit=2, window_seconds=60, scope_label="unit"
        )
        assert d2.remaining == 0
        with pytest.raises(RateLimitExceededError) as exc_info:
            limiter.check_and_consume(
                bucket_key="unit:expiry", limit=2, window_seconds=60, scope_label="unit"
            )
        assert exc_info.value.retry_after_seconds == 60

        # Advance clock past 60s window -> resets cleanly
        clock[0] = clock[0] + timedelta(seconds=61)
        d3 = limiter.check_and_consume(
            bucket_key="unit:expiry", limit=2, window_seconds=60, scope_label="unit"
        )
        assert d3.current_count == 1
        assert d3.remaining == 1

    # 2. Concurrent burst test: limit=3 across 8 threads -> strictly 3 allowed, 5 rejected
    def _burst(_i: int) -> bool:
        with SessionLocal() as db:
            lim = SharedRateLimiter(db=db, settings=_make_settings())
            try:
                lim.check_and_consume(
                    bucket_key="unit:burst",
                    limit=3,
                    window_seconds=60,
                    scope_label="unit_burst",
                )
                return True
            except RateLimitExceededError:
                return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(_burst, range(8)))
    assert sum(outcomes) == 3
    assert outcomes.count(False) == 5

    # 3. Shared-store failure behavior: fail-closed (503) vs fail-open
    def _store_down(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("Simulated DB pool outage")

    monkeypatch.setattr(SharedRateLimiter, "_increment_bucket", _store_down)
    with SessionLocal() as db:
        fail_closed = SharedRateLimiter(db=db, settings=_make_settings(RATE_LIMIT_FAIL_CLOSED=True))
        with pytest.raises(RateLimitStoreError):
            fail_closed.check_and_consume(
                bucket_key="unit:down", limit=5, window_seconds=60, scope_label="unit_down"
            )

        fail_open = SharedRateLimiter(db=db, settings=_make_settings(RATE_LIMIT_FAIL_CLOSED=False))
        res = fail_open.check_and_consume(
            bucket_key="unit:down", limit=5, window_seconds=60, scope_label="unit_down"
        )
        assert res.allowed is True

    engine.dispose()


# ---------------------------------------------------------------------------
# 5. Security headers, conditional HSTS, Cache-Control, CORS & CSRF regression
# ---------------------------------------------------------------------------


def test_09_security_headers_request_id_and_conditional_hsts() -> None:
    engine = _create_sqlite_engine()
    _seed_synthetic_data(engine)

    # Local dev HTTP: HSTS must NOT be emitted
    dev_app = create_app(settings=_make_settings(APP_ENV="development"), db_engine=engine)
    with TestClient(dev_app) as client:
        r_health = client.get("/health", headers={"X-Request-ID": "req-hdr-check-01"})
        assert r_health.status_code == 200
        assert r_health.headers["X-Request-ID"] == "req-hdr-check-01"
        assert r_health.headers["X-Content-Type-Options"] == "nosniff"
        assert r_health.headers["X-Frame-Options"] == "DENY"
        assert r_health.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert "camera=()" in r_health.headers["Permissions-Policy"]
        assert "default-src 'none'" in r_health.headers["Content-Security-Policy"]
        assert "Strict-Transport-Security" not in r_health.headers

        # Sensitive clinical/auth routes include Cache-Control: no-store
        r_unauth = client.get("/api/v1/patients/70001")
        assert r_unauth.status_code == 401
        assert r_unauth.headers["Cache-Control"] == "no-store"
        assert r_unauth.headers["Pragma"] == "no-cache"
        assert "request_id" in r_unauth.json()
        assert r_unauth.json()["request_id"] == r_unauth.headers["X-Request-ID"]

        # CORS preflight + exposed headers regression
        preflight = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type,X-CSRF-Token,X-Request-ID",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "http://localhost:3000"
        assert preflight.headers.get("access-control-allow-credentials") == "true"

    # Production HTTPS: HSTS MUST be emitted (and NOT on plain HTTP)
    prod_settings = _make_settings(
        APP_ENV="production",
        API_AUTH_ENABLED=True,
        AUTH_COOKIE_SECURE=True,
    )
    prod_app = create_app(settings=prod_settings, db_engine=engine)
    with TestClient(prod_app) as prod_client:
        r_http = prod_client.get("/health")
        assert r_http.status_code == 200
        assert "Strict-Transport-Security" not in r_http.headers

        r_https = prod_client.get("/health", headers={"X-Forwarded-Proto": "https"})
        assert r_https.status_code == 200
        assert "max-age=31536000" in r_https.headers["Strict-Transport-Security"]

    engine.dispose()
