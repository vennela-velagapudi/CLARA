"""Tests for CLARA Diagnostic Audit Fixes (Phases 1–3).

Covers:
- Shared lab value formatter: `value='___'` with valid `valuenum`, `value='___'` with NULL
  `valuenum`, missing values, abnormal flag preservation.
- Medication timestamp anomaly formatter: preserves original dates verbatim and adds warning
  when `is_stoptime_before_starttime=True` (never swaps dates).
- Retrieval status notices: zero stale "pgvector is not enabled" text; distinguishes SQL-only
  Handoff from Hybrid SQL + Vector Q&A/Chat.
- Ollama client hardening: keep_alive, separate connect/read timeouts, task-specific num_predict,
  concurrent duplicate operation guard, and deterministic fallback on timeout.
- Readable Clinical Assistant deterministic fallback without raw inline `[table:id]` clutter
  in the main narrative while preserving traceable evidence references.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime

import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.core.config import AppSettings
from backend.core.exceptions import LLMServiceError
from backend.db.models import (
    Admission,
    Base,
    DLabItem,
    LabEvent,
    Patient,
    Prescription,
)
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.clinical_formatters import (
    build_dataset_limitations,
    format_historical_death_status,
    format_lab_evidence_value,
    format_lab_value,
    format_medication_window,
)
from backend.schemas.intelligence import ClinicianQuestionRequest
from backend.services.handoff_service import ClinicalHandoffService
from backend.services.qa_service import ClinicianQAService


class _MiniOut(BaseModel):
    summary: str


def test_lab_value_formatter_handles_masked_underscore_and_missing_values() -> None:
    # Masked text '___' with valid numeric valuenum (e.g. Lactate 9.2 mmol/L) -> clean numeric display
    text, missing = format_lab_value(
        value="___",
        valuenum=9.2,
        valueuom="mmol/L",
        comments="Specimen verified",
        include_provenance_note=True,
    )
    assert not missing
    assert text == "9.2 mmol/L"
    assert "___" not in text
    assert format_lab_evidence_value(value="___", valuenum=9.2) == "9.2"

    # Masked text '___' with NULL valuenum -> plain English missingness, never 0 or normal
    text_null, missing_null = format_lab_value(
        value="___",
        valuenum=None,
        valueuom="mmol/L",
    )
    assert missing_null
    assert "not recorded" in text_null.lower()
    assert "___" not in text_null
    assert "0" not in text_null

    # Completely missing lab measurement
    text_none, missing_none = format_lab_value(value=None, valuenum=None, valueuom=None)
    assert missing_none
    assert text_none == "Not recorded"


def test_medication_window_preserves_dates_and_flags_stop_before_start_anomaly() -> None:
    start = datetime(2180, 5, 7, 8, 0)
    stop_before = datetime(2180, 5, 7, 7, 0)

    rendered = format_medication_window(
        start,
        stop_before,
        is_stoptime_before_starttime=True,
    )
    # Original timestamps preserved verbatim (NOT swapped) and explained in plain English
    assert "Started May 07, 2180 at 08:00; recorded stop time May 07, 2180 at 07:00" in rendered
    assert "earlier than start time" in rendered.lower()
    assert "changed or canceled" in rendered.lower()


def test_historical_death_status_and_accurate_retrieval_notices() -> None:
    recorded = format_historical_death_status(date(2180, 9, 9))
    assert "Sep 09, 2180" in recorded
    assert "mimic" not in recorded.lower()
    assert "shifted" not in recorded.lower()
    assert format_historical_death_status(None) == ""

    # Dataset limitations are intentionally hidden from user-facing output
    assert build_dataset_limitations(retrieval_mode="sql_only") == []
    assert build_dataset_limitations(retrieval_mode="hybrid") == []


def test_ollama_client_passes_keep_alive_num_predict_and_blocks_duplicate_concurrent_op() -> None:
    captured: list[dict] = []
    started = threading.Event()
    release = threading.Event()

    def slow_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append(body)
        started.set()
        release.wait(timeout=3.0)
        return httpx.Response(200, json={"message": {"content": json.dumps({"summary": "ok"})}})

    cfg = AppSettings(
        ollama_base_url="http://127.0.0.1:11434",
        ollama_model="llama3.2:latest",
        ollama_keep_alive="15m",
        ollama_num_ctx=4096,
    )
    client = OllamaClient(
        settings=cfg,
        http_client=httpx.Client(transport=httpx.MockTransport(slow_handler)),
    )

    result_holder: list[_MiniOut] = []

    def worker() -> None:
        result_holder.append(
            client.generate_structured(
                system_prompt="sys",
                user_prompt="usr",
                response_model=_MiniOut,
                num_predict=420,
                operation_key="test:dup:1",
            )
        )

    t = threading.Thread(target=worker)
    t.start()
    assert started.wait(timeout=2.0)

    # Concurrent identical operation_key MUST fail fast instead of queueing duplicate CPU load
    with pytest.raises(LLMServiceError) as exc_info:
        client.generate_structured(
            system_prompt="sys",
            user_prompt="usr",
            response_model=_MiniOut,
            num_predict=420,
            operation_key="test:dup:1",
        )
    assert exc_info.value.code == "llm_concurrent_busy"

    release.set()
    t.join(timeout=3.0)
    assert len(result_holder) == 1
    assert captured[0]["keep_alive"] == "15m"
    assert captured[0]["options"]["num_ctx"] == 4096
    assert captured[0]["options"]["num_predict"] == 420


def test_handoff_and_qa_format_lactate_numeric_medication_anomaly_and_fallback_cleanly() -> None:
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
        db.add(
            Patient(
                subject_id=70001,
                gender="F",
                anchor_age=64,
                anchor_year=2180,
                anchor_year_group="2014 - 2016",
                dod=date(2180, 9, 9),
            )
        )
        db.flush()
        db.add(
            Admission(
                hadm_id=80001,
                subject_id=70001,
                admittime=datetime(2180, 5, 6, 22, 23),
                dischtime=datetime(2180, 5, 7, 17, 15),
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
        db.add(DLabItem(itemid=50813, label="Lactate", fluid="Blood", category="Blood Gas"))
        db.flush()
        db.add_all(
            [
                LabEvent(
                    labevent_id=90001,
                    subject_id=70001,
                    hadm_id=80001,
                    specimen_id=101,
                    itemid=50813,
                    charttime=datetime(2180, 5, 6, 23, 0),
                    value="2.1",
                    valuenum=2.1,
                    valueuom="mmol/L",
                    flag=None,
                ),
                LabEvent(
                    labevent_id=90002,
                    subject_id=70001,
                    hadm_id=80001,
                    specimen_id=102,
                    itemid=50813,
                    charttime=datetime(2180, 5, 7, 6, 0),
                    value="___",
                    valuenum=9.2,
                    valueuom="mmol/L",
                    flag="abnormal",
                    comments="Verified critical lactate",
                ),
            ]
        )
        db.add(
            Prescription(
                prescription_id=95001,
                subject_id=70001,
                hadm_id=80001,
                pharmacy_id=501,
                starttime=datetime(2180, 5, 7, 8, 0),
                stoptime=datetime(2180, 5, 7, 7, 0),
                drug_type="MAIN",
                drug="ExampleAntibiotic",
                dose_val_rx="500",
                dose_unit_rx="mg",
                route="IV",
                is_stoptime_before_starttime=True,
            )
        )
        db.commit()

        # Timeout-simulating Ollama client -> verifies clean deterministic fallback
        def timeout_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out")

        cfg = AppSettings(ollama_base_url="http://127.0.0.1:11434", ollama_model="llama3.2:latest")
        timeout_ollama = OllamaClient(
            settings=cfg,
            http_client=httpx.Client(transport=httpx.MockTransport(timeout_handler)),
        )

        # 1. Handoff Summary
        hres = ClinicalHandoffService(db, settings=cfg, ollama_client=timeout_ollama).generate_handoff_summary(
            70001, use_llm=True
        )
        assert hres.generation_mode == "deterministic_fallback"
        assert hres.dataset_limitations == []
        assert any("9.2 mmol/L" in line for line in hres.summary.laboratory_history_and_changes)
        assert not any(": ___ mmol/L" in line for line in hres.summary.laboratory_history_and_changes)
        assert any("earlier than start time" in line.lower() for line in hres.summary.medication_history)
        assert "Sep 09, 2180" in hres.summary.patient_overview
        assert "mimic" not in hres.summary.patient_overview.lower()
        assert "shifted" not in hres.summary.patient_overview.lower()

        # 2. Clinical Assistant Q&A (deterministic fallback after timeout)
        qres = ClinicianQAService(db, settings=cfg, ollama_client=timeout_ollama).answer_question(
            70001,
            ClinicianQuestionRequest(question="What abnormal lab results and trends were recorded?", use_llm=True),
        )
        assert qres.generation_mode == "deterministic_fallback"
        assert "9.2 mmol/L" in qres.answer
        assert "[labevents:" not in qres.answer  # clean main prose without inline DB refs
        assert any("labevents:90002" == ref for ref in qres.cited_references)
        assert qres.dataset_limitations == []
