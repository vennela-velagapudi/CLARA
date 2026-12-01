"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowLeft,
  Cpu,
  FileText,
  Pill,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
} from "lucide-react";
import { ApiError, getHandoffSummary } from "@/lib/api/client";
import { useOptionalAuth } from "@/lib/auth/auth-context";
import type { HandoffSummaryResponse } from "@/lib/types/api";
import {
  Badge,
  Card,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
} from "@/components/ui/Primitives";
import { EvidenceList } from "@/components/clinical/EvidenceList";
import { stripInlineSourceRefs } from "@/components/clinical/assistant-format";

function formatSubsetBadge(shownCount: number, totalRecorded?: number): string {
  if (typeof totalRecorded === "number" && totalRecorded > shownCount && shownCount > 0) {
    return `Showing ${shownCount} of ${totalRecorded.toLocaleString()}`;
  }
  return `${shownCount} ${shownCount === 1 ? "item" : "items"}`;
}

function HandoffSectionCard({
  title,
  items,
  totalRecorded,
  noticeBanner,
}: {
  title: string;
  items: string[];
  totalRecorded?: number;
  noticeBanner?: React.ReactNode;
}) {
  if (items.length === 0) return null;

  return (
    <Card className="p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-clinical-ink">{title}</h2>
        <Badge variant="neutral">{formatSubsetBadge(items.length, totalRecorded)}</Badge>
      </div>

      {noticeBanner ? <div className="mb-3">{noticeBanner}</div> : null}

      <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-clinical-ink">
        {items.map((item, idx) => (
          <li key={idx}>{stripInlineSourceRefs(item)}</li>
        ))}
      </ul>
    </Card>
  );
}

// In-memory cache scoped by (userId, subjectId, useLlm) to avoid redundant CPU LLM calls on tab revisits.
const HANDOFF_MEMORY_CACHE = new Map<string, HandoffSummaryResponse>();

export function clearHandoffMemoryCache(): void {
  HANDOFF_MEMORY_CACHE.clear();
}

export function HandoffSummaryView({ subjectId }: { subjectId: number }) {
  const auth = useOptionalAuth();
  const cacheUserKey = auth?.user?.user_id ?? "anon";
  const [useLlm, setUseLlm] = useState(true);
  const [data, setData] = useState<HandoffSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [reloadToken, setReloadToken] = useState(0);

  const loadSummary = useCallback(() => {
    HANDOFF_MEMORY_CACHE.delete(`${cacheUserKey}:${subjectId}:${useLlm ? "llm" : "det"}`);
    setReloadToken((n) => n + 1);
  }, [cacheUserKey, subjectId, useLlm]);

  useEffect(() => {
    let cancelled = false;
    const cacheKey = `${cacheUserKey}:${subjectId}:${useLlm ? "llm" : "det"}`;
    const cached = reloadToken === 0 ? HANDOFF_MEMORY_CACHE.get(cacheKey) : undefined;
    if (cached) {
      void Promise.resolve().then(() => {
        if (cancelled) return;
        setData(cached);
        setError(null);
        setLoading(false);
      });
      return () => {
        cancelled = true;
      };
    }

    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setLoading(true);
      setError(null);
      try {
        const res = await getHandoffSummary(subjectId, { use_llm: useLlm });
        if (cancelled) return;
        if (auth?.isAuthenticated) {
          HANDOFF_MEMORY_CACHE.set(cacheKey, res);
        }
        setData(res);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof ApiError
            ? err.message
            : "Unable to generate the clinical handoff summary right now.",
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [auth?.isAuthenticated, cacheUserKey, subjectId, useLlm, reloadToken]);

  const counts = data?.database_facts_summary ?? {};
  const totalProcedures =
    (counts.procedures_icd ?? 0) + (counts.icu_procedureevents ?? 0) || undefined;
  const totalTransfersAndServices =
    (counts.transfers ?? 0) + (counts.services ?? 0) || undefined;

  const hasLabs =
    (data?.summary.laboratory_history_and_changes.length ?? 0) > 0 ||
    (data?.summary.derived_observations.length ?? 0) > 0;

  return (
    <div className="space-y-5">
      <PageHeader
        title={`Handoff Summary — Patient #${subjectId}`}
        description="A concise clinical handoff summary grounded in this patient's recorded history."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-2 rounded-lg border border-clinical-border bg-white px-3 py-2 text-xs text-clinical-ink">
              <input
                type="checkbox"
                checked={useLlm}
                onChange={(e) => setUseLlm(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-clinical-border accent-clinical-accent"
              />
              Use AI summary
            </label>
            <button
              type="button"
              onClick={loadSummary}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg bg-clinical-accent px-3.5 py-2 text-xs font-medium text-white transition hover:bg-clinical-accent-dark disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Regenerate
            </button>
            <Link
              href={`/patients/${subjectId}`}
              className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-3 py-2 text-xs font-medium text-clinical-ink transition hover:bg-clinical-subtle"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Patient Profile
            </Link>
          </div>
        }
      />

      {loading ? (
        <Card className="p-5">
          <div className="mb-3 flex items-center gap-2 text-xs font-medium text-clinical-accent-dark">
            <Cpu className="h-4 w-4 animate-pulse" />
            {useLlm
              ? "Preparing clinical handoff summary..."
              : "Building structured clinical handoff summary..."}
          </div>
          <LoadingSkeleton rows={6} />
        </Card>
      ) : error ? (
        <ErrorState
          title="Unable to generate handoff summary"
          message={error}
          onRetry={loadSummary}
        />
      ) : data ? (
        <div className="space-y-4">
          {/* Compact Status Bar */}
          <Card className="p-4">
            <div className="flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex flex-wrap items-center gap-2">
                {data.generation_mode === "ollama_local" ? (
                  <Badge variant="teal">
                    <Cpu className="h-3 w-3" />
                    AI Summary
                  </Badge>
                ) : (
                  <Badge variant="warn">
                    <FileText className="h-3 w-3" />
                    Structured Summary
                  </Badge>
                )}
                <Badge variant="teal">
                  <ShieldCheck className="h-3 w-3" />
                  Evidence-grounded ({data.evidence.length}{" "}
                  {data.evidence.length === 1 ? "record" : "records"})
                </Badge>
              </div>
              <Link
                href={`/patients/${subjectId}/assistant`}
                className="text-xs font-medium text-clinical-accent-dark hover:underline"
              >
                Ask a follow-up question →
              </Link>
            </div>

            {data.fallback_reason ? (
              <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-clinical-warn-soft/70 px-3 py-2 text-xs text-amber-950">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-clinical-warn" />
                <span>
                  Showing a structured summary built directly from the patient&apos;s chart (
                  {data.fallback_reason}).
                </span>
              </div>
            ) : null}

            <p className="mt-2.5 text-[11px] leading-relaxed text-clinical-muted">
              Review key clinical details against the Supporting Evidence section below. Past
              hospital records may not reflect current medications or health status.
            </p>
          </Card>

          {/* Patient Overview */}
          <Card className="p-5">
            <h2 className="mb-2 text-sm font-semibold text-clinical-ink">Patient Overview</h2>
            <p className="text-sm leading-relaxed text-clinical-ink">
              {stripInlineSourceRefs(data.summary.patient_overview)}
            </p>
          </Card>

          {/* Hospital Stays */}
          <HandoffSectionCard
            title="Hospital Admissions"
            items={data.summary.admission_history}
            totalRecorded={counts.admissions}
          />

          {/* Diagnoses */}
          <HandoffSectionCard
            title="Diagnoses"
            items={data.summary.diagnoses_and_codes}
            totalRecorded={counts.diagnoses_icd}
          />

          {/* Past Medication Orders */}
          <HandoffSectionCard
            title="Past Medication Orders"
            items={data.summary.medication_history}
            totalRecorded={counts.prescriptions}
            noticeBanner={
              <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-clinical-warn-soft/50 px-3 py-2 text-xs text-amber-950">
                <Pill className="mt-0.5 h-3.5 w-3.5 shrink-0 text-clinical-warn" />
                <span>{data.historical_medication_disclaimer}</span>
              </div>
            }
          />

          {/* Laboratory Findings and Trends — omit if no labs or trends */}
          {hasLabs ? (
            <Card className="space-y-4 p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-clinical-ink">
                  Laboratory Findings &amp; Trends
                </h2>
                {data.summary.laboratory_history_and_changes.length > 0 ? (
                  <Badge variant="neutral">
                    {formatSubsetBadge(
                      data.summary.laboratory_history_and_changes.length,
                      counts.labevents,
                    )}
                  </Badge>
                ) : null}
              </div>

              {data.summary.laboratory_history_and_changes.length > 0 ? (
                <div>
                  <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wide text-clinical-muted">
                    Recorded Lab Results
                  </p>
                  <ul className="list-disc space-y-1.5 pl-5 text-sm leading-relaxed text-clinical-ink">
                    {data.summary.laboratory_history_and_changes.map((item, idx) => (
                      <li key={idx}>{stripInlineSourceRefs(item)}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {data.summary.derived_observations.length > 0 ? (
                <div className="rounded-xl border border-teal-200 bg-clinical-accent-soft/35 p-4">
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <h3 className="flex items-center gap-1.5 text-xs font-semibold text-clinical-accent-dark">
                      <TrendingUp className="h-3.5 w-3.5" />
                      Observed Trends
                    </h3>
                    <Badge variant="teal">Calculated trend</Badge>
                  </div>
                  <ul className="list-disc space-y-1.5 pl-4 text-sm leading-relaxed text-clinical-ink">
                    {data.summary.derived_observations.map((obs, idx) => (
                      <li key={idx}>{stripInlineSourceRefs(obs)}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </Card>
          ) : null}

          {/* ICU Stays */}
          <HandoffSectionCard
            title="ICU Stays"
            items={data.summary.icu_stays}
            totalRecorded={counts.icustays}
          />

          {/* Procedures */}
          <HandoffSectionCard
            title="Procedures"
            items={data.summary.procedures}
            totalRecorded={totalProcedures}
          />

          {/* Transfers and Care Teams */}
          <HandoffSectionCard
            title="Transfers & Care Teams"
            items={data.summary.transfers_and_services}
            totalRecorded={totalTransfersAndServices}
          />

          {/* Expandable Supporting Evidence */}
          {data.evidence.length > 0 ? (
            <section aria-label="Supporting Evidence">
              <EvidenceList
                evidence={data.evidence}
                citedReferences={data.summary.cited_references}
                title="Supporting Evidence & Source Records"
                defaultExpanded={false}
              />
            </section>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
