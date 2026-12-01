"""Automated Pytest suite for CLARA Phase 3A Backend, API, and Local Ollama Integration.

Covers:
- FastAPI startup & health endpoints (/health, /api/v1/health/database, /api/v1/health/llm)
- Patient-scoped clinical retrieval across all required endpoints
- Pagination & invalid parameter / patient ID error handling (404, 422)
- Strict patient-level data isolation across distinct subject_id values
- Mocked Ollama availability, unavailability, timeout, and structured JSON validation
- Deterministic fallback behavior and reference grounding
- Optional API authentication guardrail and local-only URL enforcement
- Replaceable embedding provider & honest pgvector status reporting

Zero patient-level clinical text or credentials are logged or hardcoded.
"""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from backend.api.deps import get_ollama_client
from backend.core.config import AppSettings
from backend.core.exceptions import LLMServiceError
from backend.db.session import check_db_connection, create_db_engine
from backend.llm.ollama_client import OllamaClient
from backend.main import create_app
from backend.retrieval.embeddings import OllamaEmbeddingProvider
from backend.schemas.summary import StructuredClinicalSummary


@pytest.fixture(scope="module")
def live_client():
    engine = create_db_engine()
    try:
        check_db_connection(engine)
    except OperationalError as exc:
        engine.dispose()
        pytest.skip(f"Local PostgreSQL unavailable: {type(exc).__name__}")

    settings = AppSettings(api_auth_enabled=False, allow_external_llm=False)
    app = create_app(settings=settings, db_engine=engine)
    with TestClient(app) as client:
        yield client
    engine.dispose()


@pytest.fixture(scope="module")
def sample_subject_ids(live_client: TestClient) -> tuple[int, int]:
    resp = live_client.get("/api/v1/patients", params={"limit": 2, "offset": 0})
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 2
    return int(items[0]["subject_id"]), int(items[1]["subject_id"])


# ----------------------------------------------------------------------
# 1. Startup & Health Checks
# ----------------------------------------------------------------------


def test_app_startup_and_root_health(live_client: TestClient) -> None:
    resp = live_client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["dataset"] == "MIMIC-IV Clinical Database Demo 2.2"
    assert body["notes_module_available"] is False
    assert body["local_only_inference"] is True
    assert body["external_llm_enabled"] is False


def test_database_health_endpoint(live_client: TestClient) -> None:
    resp = live_client.get("/api/v1/health/database")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["connected"] is True
    assert body["clinical_tables_expected"] == 22
    assert body["clinical_tables_accessible"] == 22
    assert body["pgvector"] is not None
    # Honest pgvector check: if not enabled, vector_search_ready must be False
    if not body["pgvector"]["enabled_in_database"]:
        assert body["pgvector"]["vector_search_ready"] is False


# ----------------------------------------------------------------------
# 2. Patient Listing, Pagination, & Invalid IDs
# ----------------------------------------------------------------------


def test_patient_listing_and_pagination(live_client: TestClient) -> None:
    page1 = live_client.get("/api/v1/patients", params={"limit": 5, "offset": 0})
    assert page1.status_code == 200
    b1 = page1.json()
    assert b1["pagination"]["total"] == 100
    assert b1["pagination"]["limit"] == 5
    assert b1["pagination"]["offset"] == 0
    assert b1["pagination"]["has_more"] is True
    assert len(b1["items"]) == 5

    page2 = live_client.get("/api/v1/patients", params={"limit": 5, "offset": 5})
    assert page2.status_code == 200
    b2 = page2.json()
    ids1 = {row["subject_id"] for row in b1["items"]}
    ids2 = {row["subject_id"] for row in b2["items"]}
    assert ids1.isdisjoint(ids2)

    # Invalid pagination bounds -> 422
    bad_limit = live_client.get("/api/v1/patients", params={"limit": 0})
    assert bad_limit.status_code == 422
    bad_offset = live_client.get("/api/v1/patients", params={"offset": -1})
    assert bad_offset.status_code == 422


def test_invalid_patient_ids_return_safe_404_and_422(live_client: TestClient) -> None:
    not_found = live_client.get("/api/v1/patients/999999999")
    assert not_found.status_code == 404
    assert not_found.json()["error"] == "patient_not_found"

    neg_id = live_client.get("/api/v1/patients/-1")
    assert neg_id.status_code == 422
    assert neg_id.json()["error"] == "validation_error"

    non_int = live_client.get("/api/v1/patients/not-an-int")
    assert non_int.status_code == 422
    assert "Traceback" not in non_int.text


# ----------------------------------------------------------------------
# 3. Patient-Scoped Clinical Domain Endpoints & Isolation
# ----------------------------------------------------------------------


def test_patient_detail_and_clinical_domain_endpoints(
    live_client: TestClient,
    sample_subject_ids: tuple[int, int],
) -> None:
    sid, _ = sample_subject_ids

    detail_resp = live_client.get(f"/api/v1/patients/{sid}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["subject_id"] == sid
    assert detail["notes_module_available"] is False
    assert detail["domain_counts"]["admissions"] >= 1

    # Admissions
    adm_resp = live_client.get(f"/api/v1/patients/{sid}/admissions", params={"limit": 20})
    assert adm_resp.status_code == 200
    adms = adm_resp.json()["items"]
    assert len(adms) >= 1
    assert all(a["subject_id"] == sid for a in adms)
    assert all(a["source_reference"].startswith("admissions:") for a in adms)

    # Diagnoses (joined with long_title, string icd_code)
    dx_resp = live_client.get(f"/api/v1/patients/{sid}/diagnoses", params={"limit": 20})
    assert dx_resp.status_code == 200
    for d in dx_resp.json()["items"]:
        assert d["subject_id"] == sid
        assert isinstance(d["icd_code"], str)
        assert isinstance(d["long_title"], str) and len(d["long_title"]) > 0

    # Labs
    lab_resp = live_client.get(f"/api/v1/patients/{sid}/labs", params={"limit": 20})
    assert lab_resp.status_code == 200
    for lb in lab_resp.json()["items"]:
        assert lb["subject_id"] == sid
        assert lb["source_reference"].startswith("labevents:")

    # Medications
    med_resp = live_client.get(f"/api/v1/patients/{sid}/medications", params={"limit": 20})
    assert med_resp.status_code == 200
    for m in med_resp.json()["items"]:
        assert m["subject_id"] == sid
        assert m["ndc"] is None or isinstance(m["ndc"], str)
        assert m["gsn"] is None or isinstance(m["gsn"], str)

    # Procedures
    proc_resp = live_client.get(f"/api/v1/patients/{sid}/procedures", params={"limit": 20})
    assert proc_resp.status_code == 200
    for pr in proc_resp.json()["items"]:
        assert pr["subject_id"] == sid
        assert pr["procedure_source"] in ("procedures_icd", "icu_procedureevents")

    # Timeline (chronological order)
    tl_resp = live_client.get(f"/api/v1/patients/{sid}/timeline", params={"limit": 25})
    assert tl_resp.status_code == 200
    tl_items = tl_resp.json()["items"]
    assert len(tl_items) >= 1
    assert all(ev["subject_id"] == sid for ev in tl_items)
    timestamps = [ev["event_time"] for ev in tl_items]
    assert timestamps == sorted(timestamps, reverse=True)

    # Additional clinical domains
    for sub in ("icu-stays", "transfers", "services", "microbiology"):
        sub_resp = live_client.get(f"/api/v1/patients/{sid}/{sub}", params={"limit": 10})
        assert sub_resp.status_code == 200
        assert all(item["subject_id"] == sid for item in sub_resp.json()["items"])


def test_strict_patient_isolation_across_endpoints(
    live_client: TestClient,
    sample_subject_ids: tuple[int, int],
) -> None:
    sid_a, sid_b = sample_subject_ids
    assert sid_a != sid_b

    for endpoint in (
        "admissions",
        "diagnoses",
        "labs",
        "medications",
        "procedures",
        "timeline",
        "transfers",
        "services",
        "microbiology",
    ):
        resp_a = live_client.get(f"/api/v1/patients/{sid_a}/{endpoint}", params={"limit": 50})
        assert resp_a.status_code == 200
        items_a = resp_a.json()["items"]
        assert all(item["subject_id"] == sid_a for item in items_a)
        assert all(item["subject_id"] != sid_b for item in items_a)


# ----------------------------------------------------------------------
# 4. Ollama Client & LLM Health / Response Validation / Fallback (Mocked)
# ----------------------------------------------------------------------


def test_ollama_blocks_non_local_url_when_external_disabled() -> None:
    bad_settings = AppSettings(
        ollama_base_url="https://api.example.com",
        allow_external_llm=False,
    )
    with pytest.raises(LLMServiceError) as exc_info:
        OllamaClient(settings=bad_settings)
    assert exc_info.value.code == "external_llm_blocked"


def test_ollama_health_available_degraded_and_unavailable() -> None:
    cfg = AppSettings(
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.2:latest",
        ollama_embedding_model="nomic-embed-text:latest",
    )

    # Healthy mock
    healthy_transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            json={
                "models": [
                    {"name": "llama3.2:latest"},
                    {"name": "nomic-embed-text:latest"},
                ]
            },
        )
    )
    client_ok = OllamaClient(settings=cfg, http_client=httpx.Client(transport=healthy_transport))
    h_ok = client_ok.check_health()
    assert h_ok.status == "healthy"
    assert h_ok.reachable is True
    assert h_ok.configured_model_available is True
    assert h_ok.configured_embedding_model_available is True

    # Degraded mock (service up, configured model missing)
    degraded_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"models": [{"name": "other-model:latest"}]})
    )
    client_deg = OllamaClient(settings=cfg, http_client=httpx.Client(transport=degraded_transport))
    h_deg = client_deg.check_health()
    assert h_deg.status == "degraded"
    assert h_deg.reachable is True
    assert h_deg.configured_model_available is False

    # Unavailable mock (connection error)
    def raise_connect(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    client_down = OllamaClient(
        settings=cfg,
        http_client=httpx.Client(transport=httpx.MockTransport(raise_connect)),
    )
    h_down = client_down.check_health()
    assert h_down.status == "unavailable"
    assert h_down.reachable is False


def test_ollama_structured_generation_validation_and_timeout() -> None:
    cfg = AppSettings(
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.2:latest",
    )

    valid_payload = {
        "overview": "Structured clinical overview grounded in evidence.",
        "key_admissions": ["Admission entry"],
        "key_diagnoses": ["Diagnosis entry"],
        "key_medications": ["Medication entry"],
        "key_laboratory_findings": ["Lab entry"],
        "key_procedures_and_icu": [],
        "documented_missing_information": ["No note/ module in MIMIC-IV Demo 2.2."],
        "source_references": ["patients:10000032"],
    }
    ok_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"message": {"content": json.dumps(valid_payload)}})
    )
    ok_client = OllamaClient(settings=cfg, http_client=httpx.Client(transport=ok_transport))
    parsed = ok_client.generate_structured(
        system_prompt="sys",
        user_prompt="user",
        response_model=StructuredClinicalSummary,
    )
    assert parsed.overview == valid_payload["overview"]

    # Invalid JSON schema -> raises LLMServiceError(llm_schema_validation_failed)
    bad_schema_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"message": {"content": json.dumps({"wrong": 123})}})
    )
    bad_client = OllamaClient(settings=cfg, http_client=httpx.Client(transport=bad_schema_transport))
    with pytest.raises(LLMServiceError) as exc_info:
        bad_client.generate_structured(
            system_prompt="sys",
            user_prompt="user",
            response_model=StructuredClinicalSummary,
        )
    assert exc_info.value.code == "llm_schema_validation_failed"

    # Timeout -> raises LLMServiceError(llm_timeout)
    def raise_timeout(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    timeout_client = OllamaClient(
        settings=cfg,
        http_client=httpx.Client(transport=httpx.MockTransport(raise_timeout)),
    )
    with pytest.raises(LLMServiceError) as t_exc:
        timeout_client.generate_structured(
            system_prompt="sys",
            user_prompt="user",
            response_model=StructuredClinicalSummary,
        )
    assert t_exc.value.code == "llm_timeout"


def test_summary_preview_endpoint_with_mocked_ollama_and_fallback(
    live_client: TestClient,
    sample_subject_ids: tuple[int, int],
) -> None:
    sid, _ = sample_subject_ids
    cfg = AppSettings(
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.2:latest",
        enable_deterministic_fallback=True,
    )

    # 1. Mocked healthy Ollama response with one valid ref + one hallucinated ref
    mock_summary = {
        "overview": "Concise grounded handoff summary.",
        "key_admissions": ["Documented admission"],
        "key_diagnoses": ["Documented diagnosis"],
        "key_medications": ["Documented medication"],
        "key_laboratory_findings": ["Documented lab"],
        "key_procedures_and_icu": [],
        "documented_missing_information": ["No note/ module available."],
        "source_references": [f"patients:{sid}", "fabricated_table:999"],
    }
    ok_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"message": {"content": json.dumps(mock_summary)}})
    )
    live_client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=cfg,
        http_client=httpx.Client(transport=ok_transport),
    )
    try:
        resp_ok = live_client.get(f"/api/v1/patients/{sid}/summary-preview")
        assert resp_ok.status_code == 200
        body = resp_ok.json()
        assert body["generation_mode"] == "ollama_local"
        assert body["notes_module_available"] is False
        assert f"patients:{sid}" in body["summary"]["source_references"]
        # Hallucinated reference must be stripped!
        assert "fabricated_table:999" not in body["summary"]["source_references"]
    finally:
        live_client.app.dependency_overrides.pop(get_ollama_client, None)

    # 2. Mocked unreachable Ollama -> deterministic fallback succeeds cleanly
    def raise_down(_req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    live_client.app.dependency_overrides[get_ollama_client] = lambda: OllamaClient(
        settings=cfg,
        http_client=httpx.Client(transport=httpx.MockTransport(raise_down)),
    )
    try:
        resp_fb = live_client.get(f"/api/v1/patients/{sid}/summary-preview")
        assert resp_fb.status_code == 200
        fb_body = resp_fb.json()
        assert fb_body["generation_mode"] == "deterministic_fallback"
        assert fb_body["fallback_reason"] is not None
        assert len(fb_body["verified_references"]) >= 1
    finally:
        live_client.app.dependency_overrides.pop(get_ollama_client, None)


def test_local_embedding_provider_mock_and_optional_api_auth() -> None:
    cfg = AppSettings(
        ollama_base_url="http://127.0.0.1:11434",
        ollama_embedding_model="nomic-embed-text:latest",
    )
    emb_transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"embeddings": [[0.1, 0.2, 0.3]]})
    )
    provider = OllamaEmbeddingProvider(
        settings=cfg,
        http_client=httpx.Client(transport=emb_transport),
    )
    vecs = provider.embed_texts(["synthetic test phrase"])
    assert len(vecs) == 1
    assert vecs[0] == [0.1, 0.2, 0.3]

    # Auth enforcement test when API_AUTH_ENABLED=true
    auth_settings = AppSettings(
        api_auth_enabled=True,
        api_auth_token="test-local-token-xyz",
    )
    auth_app = create_app(settings=auth_settings)
    with TestClient(auth_app) as auth_client:
        unauth = auth_client.get("/api/v1/patients")
        assert unauth.status_code == 401
        wrong = auth_client.get("/api/v1/patients", headers={"X-API-Key": "wrong"})
        assert wrong.status_code == 401
        ok_key = auth_client.get("/api/v1/patients", params={"limit": 1}, headers={"X-API-Key": "test-local-token-xyz"})
        assert ok_key.status_code == 200
        ok_bearer = auth_client.get(
            "/api/v1/patients",
            params={"limit": 1},
            headers={"Authorization": "Bearer test-local-token-xyz"},
        )
        assert ok_bearer.status_code == 200


def test_database_error_handler_exposes_safe_dev_diagnostics_only_in_dev() -> None:
    from sqlalchemy.exc import OperationalError

    from backend.api.deps import get_db_session_dep

    def broken_session():
        raise OperationalError("SELECT 1", {}, RuntimeError("connection refused"))

    # Development mode includes safe non-credential dev_detail and hint
    dev_app = create_app(settings=AppSettings(app_env="development"))
    dev_app.dependency_overrides[get_db_session_dep] = broken_session
    with TestClient(dev_app) as dev_client:
        resp = dev_client.get("/api/v1/patients")
        assert resp.status_code == 503
        body = resp.json()
        assert body["error"] == "database_error"
        assert "dev_detail" in body and "OperationalError" in body["dev_detail"]
        assert "hint" in body and "pg_isready" in body["hint"]
        assert "password" not in body["dev_detail"].lower()

    # Production mode omits dev_detail and hint (and requires auth enabled + strong JWT secret)
    from backend.core.security import AuthContext, require_clinical_access

    prod_app = create_app(
        settings=AppSettings(
            app_env="production",
            api_auth_enabled=True,
            jwt_secret_key="synthetic-prod-error-handler-test-secret-32chars!",
        )
    )
    prod_app.dependency_overrides[get_db_session_dep] = broken_session
    prod_app.dependency_overrides[require_clinical_access] = lambda: AuthContext(
        authenticated=True,
        role="admin",
        auth_mode="jwt",
        user_id=1,
    )
    with TestClient(prod_app) as prod_client:
        resp = prod_client.get("/api/v1/patients")
        assert resp.status_code == 503
        body = resp.json()
        assert body["error"] == "database_error"
        assert "dev_detail" not in body
        assert "hint" not in body
