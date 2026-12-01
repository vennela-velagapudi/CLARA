"""CLI runner for CLARA Phase 4B local clinical embedding generation & coverage reporting.

Outputs aggregate counts, progress, rates, and coverage ONLY — zero clinical text printed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import select

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.core.config import get_app_settings
from backend.core.logging import configure_logging
from backend.db.models import Patient
from backend.db.session import create_db_engine, create_session_factory
from backend.retrieval.clinical_text_builder import SUPPORTED_EMBEDDING_TABLES
from backend.retrieval.embedding_pipeline import (
    ClinicalEmbeddingPipeline,
    get_embedding_coverage,
)


def _print_coverage(session) -> None:
    report = get_embedding_coverage(session)
    print(f"\n=== CLARA Clinical Embedding Coverage ({report.embedding_model}) ===")
    print(
        f"Total: {report.total_embedded:,} / {report.total_eligible:,} "
        f"({report.total_coverage_pct:.2f}%) | Distinct patients covered: {report.distinct_patients_covered} "
        f"| Notes module available: {report.notes_module_available}"
    )
    print(f"{'Source Table':<22} {'Embedded':>10} {'Eligible':>10} {'Coverage':>10} {'Patients':>10}")
    print("-" * 66)
    for row in report.by_table:
        print(
            f"{row.source_table:<22} {row.embedded_count:>10,} {row.eligible_count:>10,} "
            f"{row.coverage_pct:>9.2f}% {row.distinct_patients:>10}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate local 768-dim Ollama embeddings into PostgreSQL pgvector (privacy-safe)."
    )
    parser.add_argument(
        "--tables",
        nargs="+",
        choices=list(SUPPORTED_EMBEDDING_TABLES),
        default=None,
        help="Optional subset of supported source tables to process.",
    )
    parser.add_argument(
        "--sample-patients",
        type=int,
        default=None,
        help="Process only the first N patients ordered by subject_id (for sample validation).",
    )
    parser.add_argument(
        "--subject-ids",
        nargs="+",
        type=int,
        default=None,
        help="Optional explicit subject_id list.",
    )
    parser.add_argument(
        "--limit-per-table",
        type=int,
        default=None,
        help="Optional max documents per source table.",
    )
    parser.add_argument("--batch-size", type=int, default=64, help="Embedding batch size (1..256).")
    parser.add_argument("--max-retries", type=int, default=3, help="Max retries per failed batch.")
    parser.add_argument("--force", action="store_true", help="Re-embed and upsert existing records.")
    parser.add_argument("--status-only", action="store_true", help="Report current coverage without embedding.")
    args = parser.parse_args()

    cfg = get_app_settings()
    configure_logging(cfg.log_level)

    engine = create_db_engine()
    session_factory = create_session_factory(engine)
    try:
        with session_factory() as session:
            if args.status_only:
                _print_coverage(session)
                return 0

            target_sids = args.subject_ids
            if args.sample_patients is not None:
                target_sids = list(
                    session.execute(
                        select(Patient.subject_id)
                        .order_by(Patient.subject_id.asc())
                        .limit(args.sample_patients)
                    ).scalars().all()
                )
                print(f"Sample scope selected: {len(target_sids)} patient(s).", flush=True)

            pipeline = ClinicalEmbeddingPipeline(
                session,
                settings=cfg,
                expected_dimension=768,
                batch_size=args.batch_size,
                max_retries=args.max_retries,
            )

            def on_progress(tbl: str, done: int, total: int) -> None:
                if total > 0 and (done == total or done % (args.batch_size * 10) == 0):
                    pct = (done / total) * 100.0
                    print(f"  [{tbl}] {done:,}/{total:,} ({pct:.1f}%)", flush=True)

            run_summary = pipeline.run(
                tables=args.tables,
                subject_ids=target_sids,
                limit_per_table=args.limit_per_table,
                force=args.force,
                progress_callback=on_progress,
            )

            print(
                f"\nRUN SUMMARY: model={run_summary.embedding_model}, dim={run_summary.embedding_dimension}, "
                f"extracted={run_summary.total_extracted:,}, skipped={run_summary.total_skipped:,}, "
                f"embedded={run_summary.total_embedded:,}, failed={run_summary.total_failed_records:,}, "
                f"elapsed={run_summary.elapsed_seconds:.2f}s",
                flush=True,
            )
            _print_coverage(session)
            return 0 if run_summary.total_failed_records == 0 else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
