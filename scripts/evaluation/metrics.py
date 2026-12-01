"""Deterministic IR ranking, coverage, isolation, and latency metrics (Phase 5A)."""

from __future__ import annotations

import math
from statistics import mean

from backend.schemas.retrieval import HybridRetrievalResponse, RankedEvidenceItem
from scripts.evaluation.schemas import (
    EvaluationCase,
    LatencyStats,
    MethodAggregateMetrics,
    RetrievalConfigName,
    SanitizedRetrievalRow,
)


def compute_precision_at_k(
    retrieved_keys: list[tuple[str, str]],
    relevant_keys: set[tuple[str, str]],
    k: int = 5,
) -> float:
    """Fraction of top-k retrieved items present in `relevant_keys` (0.0 if empty)."""
    top_k = retrieved_keys[:k]
    if not top_k:
        return 0.0
    hits = sum(1 for key in top_k if key in relevant_keys)
    return round(hits / len(top_k), 6)


def compute_recall_at_k(
    retrieved_keys: list[tuple[str, str]],
    relevant_keys: set[tuple[str, str]],
    k: int = 5,
) -> float:
    """Fraction of `relevant_keys` recovered within top-k retrieved items (deduplicated)."""
    if not relevant_keys:
        return 0.0
    top_k_unique = set(retrieved_keys[:k])
    hits = len(top_k_unique.intersection(relevant_keys))
    return round(hits / len(relevant_keys), 6)


def compute_mrr(
    retrieved_keys: list[tuple[str, str]],
    relevant_keys: set[tuple[str, str]],
) -> float:
    """Reciprocal rank of the first relevant item in `retrieved_keys` (0.0 if none)."""
    for idx, key in enumerate(retrieved_keys, start=1):
        if key in relevant_keys:
            return round(1.0 / idx, 6)
    return 0.0


def compute_ndcg_at_k(
    retrieved_keys: list[tuple[str, str]],
    relevant_keys: set[tuple[str, str]],
    k: int = 5,
) -> float:
    """Normalized Discounted Cumulative Gain at k with binary relevance."""
    if not relevant_keys:
        return 0.0
    top_k = retrieved_keys[:k]
    seen: set[tuple[str, str]] = set()
    dcg = 0.0
    for idx, key in enumerate(top_k):
        rel = 1.0 if (key in relevant_keys and key not in seen) else 0.0
        seen.add(key)
        if rel > 0.0:
            dcg += rel / math.log2(idx + 2)

    ideal_hits = min(k, len(relevant_keys))
    idcg = sum(1.0 / math.log2(idx + 2) for idx in range(ideal_hits))
    if idcg == 0.0:
        return 0.0
    return round(dcg / idcg, 6)


def compute_evidence_coverage(
    retrieved_tables: set[str],
    expected_tables: list[str],
) -> float:
    """Fraction of expected source tables covered by retrieved evidence."""
    if not expected_tables:
        return 1.0
    exp_set = set(expected_tables)
    return round(len(retrieved_tables.intersection(exp_set)) / len(exp_set), 6)


def compute_duplicate_rate(items: list[RankedEvidenceItem]) -> float:
    """Fraction of duplicate `(source_table, source_record_id)` keys in `items`."""
    if not items:
        return 0.0
    keys = [(it.source_table, it.source_record_id) for it in items]
    dup_count = len(keys) - len(set(keys))
    return round(dup_count / len(keys), 6)


def count_patient_isolation_violations(
    expected_subject_id: int,
    response: HybridRetrievalResponse,
) -> int:
    """Count any record across SQL, vector, or fused lists belonging to a foreign patient."""
    violations = 0
    if response.subject_id != expected_subject_id:
        violations += 1
    for bucket in (response.sql_results, response.vector_results, response.fused_evidence):
        for item in bucket:
            if item.subject_id != expected_subject_id:
                violations += 1
    return violations


def evaluate_retrieval_response(
    case: EvaluationCase,
    config: RetrievalConfigName,
    response: HybridRetrievalResponse,
) -> SanitizedRetrievalRow:
    """Score one `HybridRetrievalResponse` deterministically without exporting clinical text."""
    fused = response.fused_evidence
    retrieved_keys = [(ev.source_table, ev.source_record_id) for ev in fused]
    retrieved_tables = {ev.source_table for ev in fused}
    relevant_keys = {g.canonical_key() for g in case.ground_truth_records}

    meta = response.retrieval_metadata
    timing = response.timing
    dup_rate = compute_duplicate_rate(fused)
    iso_violations = count_patient_isolation_violations(case.subject_id, response)
    is_empty = len(fused) == 0

    if case.answerable and relevant_keys:
        p5 = compute_precision_at_k(retrieved_keys, relevant_keys, k=5)
        r5 = compute_recall_at_k(retrieved_keys, relevant_keys, k=5)
        mrr = compute_mrr(retrieved_keys, relevant_keys)
        ndcg5 = compute_ndcg_at_k(retrieved_keys, relevant_keys, k=5)
        cov = compute_evidence_coverage(retrieved_tables, case.expected_source_tables)
        abstention_ok = None
    else:
        p5 = None
        r5 = None
        mrr = None
        ndcg5 = None
        cov = None
        # For unanswerable clinical-note cases, correct abstention means mode="none" or zero evidence
        abstention_ok = (response.retrieval_mode == "none") or is_empty

    return SanitizedRetrievalRow(
        case_id=case.case_id,
        category=case.category,
        patient_slot=case.patient_slot,
        config=config,
        answerable=case.answerable,
        expected_mode=case.expected_retrieval_mode,
        executed_mode=response.retrieval_mode,
        mode_matched=(response.retrieval_mode == case.expected_retrieval_mode),
        query_intent=meta.query_intent,
        ground_truth_count=len(relevant_keys),
        sql_result_count=meta.sql_result_count,
        vector_result_count=meta.vector_result_count,
        fused_result_count=meta.fused_result_count,
        deduplicated_overlap_count=meta.deduplicated_overlap_count,
        precision_at_5=p5,
        recall_at_5=r5,
        mrr=mrr,
        ndcg_at_5=ndcg5,
        evidence_coverage=cov,
        duplicate_evidence_rate=dup_rate,
        empty_retrieval=is_empty,
        abstention_correct=abstention_ok,
        patient_isolation_violations=iso_violations,
        vector_fallback_triggered=meta.vector_fallback_reason is not None,
        sql_ms=timing.sql_ms,
        vector_embed_ms=timing.vector_embed_ms,
        vector_search_ms=timing.vector_search_ms,
        vector_total_ms=timing.vector_total_ms,
        fusion_ms=timing.fusion_ms,
        total_ms=timing.total_ms,
    )


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(ordered[lo], 2)
    frac = idx - lo
    return round(ordered[lo] + frac * (ordered[hi] - ordered[lo]), 2)


def _latency_stats(values: list[float]) -> LatencyStats:
    if not values:
        return LatencyStats(mean_ms=0.0, p50_ms=0.0, p95_ms=0.0)
    return LatencyStats(
        mean_ms=round(mean(values), 2),
        p50_ms=_percentile(values, 50.0),
        p95_ms=_percentile(values, 95.0),
    )


def aggregate_method_metrics(
    config: RetrievalConfigName,
    rows: list[SanitizedRetrievalRow],
) -> MethodAggregateMetrics:
    """Compute macro-averaged IR metrics, safety rates, and latency distributions."""
    ans_rows = [r for r in rows if r.answerable and r.precision_at_5 is not None]
    unans_rows = [r for r in rows if not r.answerable]

    def _avg(vals: list[float]) -> float:
        return round(mean(vals), 4) if vals else 0.0

    return MethodAggregateMetrics(
        config=config,
        total_cases=len(rows),
        answerable_cases=len(ans_rows),
        unanswerable_cases=len(unans_rows),
        mean_precision_at_5=_avg([r.precision_at_5 for r in ans_rows if r.precision_at_5 is not None]),
        mean_recall_at_5=_avg([r.recall_at_5 for r in ans_rows if r.recall_at_5 is not None]),
        mean_mrr=_avg([r.mrr for r in ans_rows if r.mrr is not None]),
        mean_ndcg_at_5=_avg([r.ndcg_at_5 for r in ans_rows if r.ndcg_at_5 is not None]),
        mean_evidence_coverage=_avg([r.evidence_coverage for r in ans_rows if r.evidence_coverage is not None]),
        mean_duplicate_evidence_rate=_avg([r.duplicate_evidence_rate for r in rows]),
        empty_retrieval_rate_answerable=_avg([1.0 if r.empty_retrieval else 0.0 for r in ans_rows]),
        empty_retrieval_rate_all=_avg([1.0 if r.empty_retrieval else 0.0 for r in rows]),
        abstention_accuracy_unanswerable=_avg(
            [1.0 if r.abstention_correct else 0.0 for r in unans_rows]
        ),
        total_patient_isolation_violations=sum(r.patient_isolation_violations for r in rows),
        vector_fallback_count=sum(1 for r in rows if r.vector_fallback_triggered),
        sql_latency=_latency_stats([r.sql_ms for r in rows]),
        vector_embed_latency=_latency_stats([r.vector_embed_ms for r in rows]),
        vector_search_latency=_latency_stats([r.vector_search_ms for r in rows]),
        vector_total_latency=_latency_stats([r.vector_total_ms for r in rows]),
        fusion_latency=_latency_stats([r.fusion_ms for r in rows]),
        total_latency=_latency_stats([r.total_ms for r in rows]),
    )
