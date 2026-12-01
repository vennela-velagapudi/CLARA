"""CLARA Phase 5A Offline Retrieval & Answer Quality Evaluation Runner.

Usage:
    .venv\\Scripts\\python.exe scripts/evaluation/run_evaluation.py
    .venv\\Scripts\\python.exe scripts/evaluation/run_evaluation.py --skip-llm-answers

Strict guarantees:
- Read-only against local PostgreSQL (`clara_db`); verifies `clinical_embeddings` count
  is identical before and after execution (never modifies or regenerates embeddings).
- Uses ONLY local Ollama (`nomic-embed-text:latest` + `llama3.2:latest`, `ALLOW_EXTERNAL_LLM=false`).
- Full SQL-derived dataset saved ONLY to gitignored `data/evaluation/eval_dataset.json`.
- Privacy-safe, clinical-text-free benchmark results exported to:
    * `docs/evaluation/phase-5a-retrieval-results.csv`
    * `docs/evaluation/phase-5a-summary.json`
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.core.config import get_app_settings
from backend.db.models import ClinicalEmbedding
from backend.db.session import create_db_engine
from backend.llm.ollama_client import OllamaClient
from backend.retrieval.embeddings import OllamaEmbeddingProvider
from backend.retrieval.hybrid_retrieval import HybridRetrievalService
from backend.schemas.intelligence import ClinicianQuestionRequest
from backend.schemas.retrieval import HybridRetrievalRequest, RetrievalMode
from backend.services.qa_service import ClinicianQAService
from scripts.evaluation.answer_evaluator import (
    aggregate_answer_quality,
    evaluate_answer_deterministically,
)
from scripts.evaluation.dataset_builder import build_evaluation_dataset, save_local_dataset
from scripts.evaluation.metrics import aggregate_method_metrics, evaluate_retrieval_response
from scripts.evaluation.schemas import (
    EvaluationCase,
    RetrievalConfigName,
    SanitizedAnswerQualityRow,
    SanitizedRetrievalRow,
)

RETRIEVAL_CONFIGS: list[tuple[RetrievalConfigName, RetrievalMode]] = [
    ("sql_only", "sql"),
    ("vector_only", "vector"),
    ("hybrid", "hybrid"),
    ("auto_routed", "auto"),
]


def _count_embeddings(session: Session) -> int:
    return int(session.execute(select(func.count(ClinicalEmbedding.embedding_id))).scalar_one())


def _write_sanitized_csv(rows: list[SanitizedRetrievalRow], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(SanitizedRetrievalRow.model_fields.keys())
    with output_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row.model_dump(mode="json"))


def _select_stratified_answer_cases(cases: list[EvaluationCase]) -> list[EvaluationCase]:
    """Select 1 representative case from each of the 11 clinical categories."""
    selected: list[EvaluationCase] = []
    seen_categories: set[str] = set()
    for case in cases:
        if case.category not in seen_categories:
            seen_categories.add(case.category)
            selected.append(case)
    return selected


def run_offline_evaluation(
    *,
    skip_llm_answers: bool = False,
    top_k: int = 10,
    sql_limit: int = 12,
    similarity_threshold: float | None = None,
) -> dict[str, Any]:
    """Execute full Phase 5A retrieval + answer-quality benchmark locally."""
    settings = get_app_settings()
    engine = create_db_engine()
    t_start = time.perf_counter()

    with Session(engine) as session:
        pre_embedding_count = _count_embeddings(session)

        # 1. Build deterministic SQL-derived evaluation dataset (33 cases across 11 categories)
        cases = build_evaluation_dataset(session)
        local_eval_dir = PROJECT_ROOT / "data" / "evaluation"
        save_local_dataset(cases, local_eval_dir / "eval_dataset.json")

        embedding_provider = OllamaEmbeddingProvider(settings=settings)
        ollama_client = OllamaClient(settings=settings)
        retriever = HybridRetrievalService(
            session,
            settings=settings,
            embedding_provider=embedding_provider,
        )
        qa_service = ClinicianQAService(
            session,
            settings=settings,
            ollama_client=ollama_client,
            embedding_provider=embedding_provider,
        )

        # Warm up local embedding model once (not scored) so cold-load spikes don't skew only case #1
        warmup_ok = True
        try:
            embedding_provider.embed_texts(["clinical history warmup query"])
        except Exception:
            warmup_ok = False

        # 2. Compare retrieval methods across all cases
        all_rows: list[SanitizedRetrievalRow] = []
        rows_by_config: dict[RetrievalConfigName, list[SanitizedRetrievalRow]] = defaultdict(list)

        for config_name, mode in RETRIEVAL_CONFIGS:
            for case in cases:
                req = HybridRetrievalRequest(
                    question=case.question,
                    top_k=top_k,
                    sql_limit_per_domain=sql_limit,
                    retrieval_mode=mode,
                    similarity_threshold=similarity_threshold,
                    hadm_id=case.hadm_id,
                )
                resp = retriever.retrieve(case.subject_id, req)
                row = evaluate_retrieval_response(case, config_name, resp)
                all_rows.append(row)
                rows_by_config[config_name].append(row)

        # Aggregate overall metrics per retrieval config
        method_aggregates = {
            cfg: aggregate_method_metrics(cfg, rows_by_config[cfg]).model_dump(mode="json")
            for cfg, _ in RETRIEVAL_CONFIGS
        }

        # Aggregate per-category metrics for sql_only, vector_only, hybrid, auto_routed
        category_breakdown: dict[str, dict[str, Any]] = {}
        categories = sorted({c.category for c in cases})
        for cat in categories:
            category_breakdown[cat] = {}
            for cfg, _ in RETRIEVAL_CONFIGS:
                cat_rows = [r for r in rows_by_config[cfg] if r.category == cat]
                agg = aggregate_method_metrics(cfg, cat_rows)
                category_breakdown[cat][cfg] = {
                    "mean_precision_at_5": agg.mean_precision_at_5,
                    "mean_recall_at_5": agg.mean_recall_at_5,
                    "mean_mrr": agg.mean_mrr,
                    "mean_ndcg_at_5": agg.mean_ndcg_at_5,
                    "mean_evidence_coverage": agg.mean_evidence_coverage,
                    "empty_retrieval_rate_all": agg.empty_retrieval_rate_all,
                    "abstention_accuracy_unanswerable": agg.abstention_accuracy_unanswerable,
                    "mean_total_ms": agg.total_latency.mean_ms,
                }

        # 3. Answer quality evaluation (11 stratified cases, 1 per category)
        answer_cases = _select_stratified_answer_cases(cases)
        det_answer_rows: list[SanitizedAnswerQualityRow] = []
        llm_answer_rows: list[SanitizedAnswerQualityRow] = []

        # 3a. Deterministic fallback evaluation (always runs)
        for case in answer_cases:
            t0 = time.perf_counter()
            resp = qa_service.answer_question(
                case.subject_id,
                ClinicianQuestionRequest(
                    question=case.question,
                    hadm_id=case.hadm_id,
                    use_llm=False,
                    retrieval_mode="auto",
                ),
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            det_answer_rows.append(
                evaluate_answer_deterministically(case, resp, use_llm=False, end_to_end_ms=elapsed_ms)
            )

        # 3b. Local Ollama (`llama3.2:latest`) evaluation
        if not skip_llm_answers:
            for case in answer_cases:
                t0 = time.perf_counter()
                resp = qa_service.answer_question(
                    case.subject_id,
                    ClinicianQuestionRequest(
                        question=case.question,
                        hadm_id=case.hadm_id,
                        use_llm=True,
                        retrieval_mode="auto",
                    ),
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                llm_answer_rows.append(
                    evaluate_answer_deterministically(case, resp, use_llm=True, end_to_end_ms=elapsed_ms)
                )

        post_embedding_count = _count_embeddings(session)
        assert pre_embedding_count == post_embedding_count, (
            f"clinical_embeddings count changed during evaluation ({pre_embedding_count} -> {post_embedding_count})!"
        )

    elapsed_total_s = round(time.perf_counter() - t_start, 2)

    # Router mode accuracy on auto_routed
    auto_rows = rows_by_config["auto_routed"]
    router_mode_accuracy = round(
        sum(1 for r in auto_rows if r.mode_matched) / len(auto_rows), 4
    ) if auto_rows else 0.0

    summary: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_version": "MIMIC-IV Clinical Database Demo 2.2 (local structured tables only; no note/ module)",
        "embedding_model": settings.ollama_embedding_model,
        "llm_model": settings.ollama_model,
        "allow_external_llm": settings.allow_external_llm,
        "embedding_warmup_succeeded": warmup_ok,
        "embeddings_integrity": {
            "count_before": pre_embedding_count,
            "count_after": post_embedding_count,
            "unchanged": pre_embedding_count == post_embedding_count,
        },
        "benchmark_config": {
            "total_cases": len(cases),
            "categories": len(categories),
            "answerable_cases": sum(1 for c in cases if c.answerable),
            "unanswerable_cases": sum(1 for c in cases if not c.answerable),
            "distinct_patients_in_cohort": len({c.patient_slot for c in cases}),
            "top_k": top_k,
            "sql_limit_per_domain": sql_limit,
            "similarity_threshold": (
                similarity_threshold
                if similarity_threshold is not None
                else settings.hybrid_vector_similarity_threshold
            ),
            "sql_weight": settings.hybrid_sql_weight,
            "vector_weight": settings.hybrid_vector_weight,
            "overlap_bonus": settings.hybrid_overlap_bonus,
        },
        "auto_router_mode_accuracy": router_mode_accuracy,
        "method_comparison": method_aggregates,
        "category_breakdown": category_breakdown,
        "answer_quality": {
            "deterministic_fallback": {
                "aggregate": aggregate_answer_quality("deterministic_fallback", det_answer_rows).model_dump(mode="json"),
                "per_case": [r.model_dump(mode="json") for r in det_answer_rows],
            },
            "ollama_local": {
                "aggregate": aggregate_answer_quality("ollama_local", llm_answer_rows).model_dump(mode="json"),
                "per_case": [r.model_dump(mode="json") for r in llm_answer_rows],
            }
            if llm_answer_rows
            else None,
        },
        "elapsed_seconds": elapsed_total_s,
    }

    # Export sanitized, clinical-text-free CSV & JSON results
    docs_eval_dir = PROJECT_ROOT / "docs" / "evaluation"
    docs_eval_dir.mkdir(parents=True, exist_ok=True)
    _write_sanitized_csv(all_rows, docs_eval_dir / "phase-5a-retrieval-results.csv")
    (docs_eval_dir / "phase-5a-summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    # Also copy sanitized summary into local data/evaluation/
    (local_eval_dir / "phase-5a-summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    engine.dispose()
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="CLARA Phase 5A offline retrieval evaluation & benchmarking.")
    parser.add_argument("--skip-llm-answers", action="store_true", help="Skip live Ollama LLM answer evaluation.")
    parser.add_argument("--top-k", type=int, default=10, help="Top-K vector candidates per query (default 10).")
    parser.add_argument("--sql-limit", type=int, default=12, help="SQL rows per domain (default 12).")
    parser.add_argument(
        "--similarity-threshold",
        type=float,
        default=None,
        help="Optional cosine similarity threshold override (default from settings).",
    )
    args = parser.parse_args()

    summary = run_offline_evaluation(
        skip_llm_answers=args.skip_llm_answers,
        top_k=args.top_k,
        sql_limit=args.sql_limit,
        similarity_threshold=args.similarity_threshold,
    )
    # Print ONLY aggregate metrics & counts (zero clinical text)
    compact = {
        "embeddings_integrity": summary["embeddings_integrity"],
        "benchmark_config": summary["benchmark_config"],
        "auto_router_mode_accuracy": summary["auto_router_mode_accuracy"],
        "method_comparison": summary["method_comparison"],
        "answer_quality_aggregates": {
            "deterministic_fallback": summary["answer_quality"]["deterministic_fallback"]["aggregate"],
            "ollama_local": (
                summary["answer_quality"]["ollama_local"]["aggregate"]
                if summary["answer_quality"]["ollama_local"]
                else None
            ),
        },
        "elapsed_seconds": summary["elapsed_seconds"],
    }
    print(json.dumps(compact, indent=2))


if __name__ == "__main__":
    main()
