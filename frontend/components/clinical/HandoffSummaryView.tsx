"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowLeft,
  Cpu,
  Database,
  FileWarning,
  Info,
  Pill,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { ApiError, getHandoffSummary } from "@/lib/api/client";
import type { HandoffSummaryResponse } from "@/lib/types/api";
import {
  Badge,
  Card,
  DatasetLimitationsNotice,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
} from "@/components/ui/Primitives";
import { EvidenceList } from "@/components/clinical/EvidenceList";

function SummaryBulletSection({
  title,
  items,
  emptyLabel,
  badgeText,
}: {
  title: string;
  items: string[];
  emptyLabel: string;
  badgeText?: string;
}) {
  return (
    <Card className="p-4 sm:p-5">
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-clinical-ink">{title}</h2>
        <Badge variant="neutral">{badgeText ?? `${items.length} item(s)`}</Badge>
      </div>
      {items.length === 0 ? (
        <p className="text-xs italic text-clinical-muted">{emptyLabel}</p>
      ) : (
        <ul className="list-disc space-y-1.5 pl-4 text-xs leading-relaxed text-clinical-ink">
          {items.map((item, idx) => (
            <li key={idx}>{item}</li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function HandoffSummaryView({ subjectId }: { subjectId: number }) {
  const [useLlm, setUseLlm] = useState(true);
  const [data, setData] = useState<HandoffSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [reloadToken, setReloadToken] = useState(0);

  const loadSummary = useCallback(() => {
    setReloadToken((n) => n + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setLoading(true);
      setError(null);
      try {
        const res = await getHandoffSummary(subjectId, { use_llm: useLlm });
        if (cancelled) return;
        setData(res);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof ApiError
            ? err.message
            : "Failed to generate clinical handoff summary.",
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [subjectId, useLlm, reloadToken]);

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Longitudinal Handoff Summary — Patient ${subjectId}`}
        description="Doctor-transition clinical briefing grounded exclusively in patient-scoped PostgreSQL structured records, with local Ollama synthesis and deterministic fallback."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-2 rounded-lg border border-clinical-border bg-white px-3 py-2 text-xs text-clinical-ink">
              <input
                type="checkbox"
                checked={useLlm}
                onChange={(e) => setUseLlm(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-clinical-border accent-clinical-accent"
              />
              Use local Ollama synthesis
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
              ? "Retrieving structured SQL evidence and synthesizing handoff via local Ollama..."
              : "Building deterministic structured SQL handoff summary..."}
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
        <>
          {/* Provenance & Generation Mode Header */}
          <Card className="p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2">
                {data.generation_mode === "ollama_local" ? (
                  <Badge variant="teal">
                    <Cpu className="h-3 w-3" />
                    Local Ollama Synthesis
                  </Badge>
                ) : (
                  <Badge variant="warn">
                    <Database className="h-3 w-3" />
                    Deterministic SQL Fallback
                  </Badge>
                )}
                {data.model_used ? <Badge variant="outline">Model: {data.model_used}</Badge> : null}
                <Badge variant="neutral">
                  Notes module: {data.notes_module_available ? "Available" : "Unavailable"}
                </Badge>
                <Badge variant="teal">
                  <ShieldCheck className="h-3 w-3" />
                  Evidence-grounded ({data.evidence.length} DB records)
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
              <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-clinical-warn-soft/70 px-3.5 py-2.5 text-xs text-amber-950">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-clinical-warn" />
                <div>
                  <span className="font-semibold">Deterministic fallback active:</span>{" "}
                  {data.fallback_reason}
                </div>
              </div>
            ) : null}

            <div className="mt-3 flex items-start gap-2 rounded-lg border border-clinical-border bg-clinical-subtle/70 px-3.5 py-2.5 text-xs text-clinical-muted">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-clinical-accent" />
              <p>
                <span className="font-semibold text-clinical-ink">Clinical Review Notice:</span>{" "}
                Generated summaries assist longitudinal chart review and are not independently
                verified clinical decisions. Verify every statement against the traceable database
                evidence below.
              </p>
            </div>
          </Card>

          {/* Historical Medication Disclaimer */}
          <Card className="border-amber-200 bg-clinical-warn-soft/50 p-4">
            <div className="flex items-start gap-2.5 text-xs text-amber-950">
              <Pill className="mt-0.5 h-4 w-4 shrink-0 text-clinical-warn" />
              <div>
                <p className="font-semibold text-clinical-warn">
                  Historical Medication Order Disclaimer
                </p>
                <p className="mt-0.5 leading-relaxed">{data.historical_medication_disclaimer}</p>
              </div>
            </div>
          </Card>

          {/* Patient Overview */}
          <Card className="p-5">
            <h2 className="text-sm font-semibold text-clinical-ink">Patient Overview</h2>
            <p className="mt-2 text-sm leading-relaxed text-clinical-ink">
              {data.summary.patient_overview}
            </p>
            {Object.keys(data.database_facts_summary).length > 0 ? (
              <div className="mt-4 border-t border-clinical-border pt-3">
                <p className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-clinical-muted">
                  Direct Database Record Coverage
                </p>
                <div className="flex flex-wrap gap-2">
                  {Object.entries(data.database_facts_summary).map(([key, count]) => (
                    <Badge key={key} variant="outline">
                      {key.replaceAll("_", " ")}: {count}
                    </Badge>
                  ))}
                </div>
              </div>
            ) : null}
          </Card>

          {/* Structured 9-Domain Grid */}
          <div className="grid gap-4 lg:grid-cols-2">
            <SummaryBulletSection
              title="Admission History"
              items={data.summary.admission_history}
              emptyLabel="No admissions recorded in hosp_admissions."
            />
            <SummaryBulletSection
              title="Diagnoses & ICD Codes"
              items={data.summary.diagnoses_and_codes}
              emptyLabel="No ICD diagnoses recorded."
            />
            <SummaryBulletSection
              title="Historical Medication Orders"
              items={data.summary.medication_history}
              emptyLabel="No historical prescriptions recorded."
            />
            <SummaryBulletSection
              title="Laboratory History & Changes"
              items={data.summary.laboratory_history_and_changes}
              emptyLabel="No structured laboratory changes recorded."
            />
            <SummaryBulletSection
              title="Procedures (Hospital & ICU)"
              items={data.summary.procedures}
              emptyLabel="No coded or ICU procedures recorded."
            />
            <SummaryBulletSection
              title="ICU Stays"
              items={data.summary.icu_stays}
              emptyLabel="No ICU stays recorded in icu_icustays."
            />
            <SummaryBulletSection
              title="Transfers & Hospital Services"
              items={data.summary.transfers_and_services}
              emptyLabel="No ward transfers or hospital service changes recorded."
            />
            <Card className="border-teal-200 bg-clinical-accent-soft/40 p-4 sm:p-5">
              <div className="mb-2.5 flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-clinical-accent-dark">
                  Derived Longitudinal Observations
                </h2>
                <Badge variant="teal">Derived (non-source)</Badge>
              </div>
              {data.summary.derived_observations.length === 0 ? (
                <p className="text-xs italic text-clinical-muted">
                  No additional derived observations computed.
                </p>
              ) : (
                <ul className="list-disc space-y-1.5 pl-4 text-xs leading-relaxed text-clinical-ink">
                  {data.summary.derived_observations.map((obs, idx) => (
                    <li key={idx}>{obs}</li>
                  ))}
                </ul>
              )}
            </Card>
          </div>

          {/* Missing / Unavailable Information */}
          <Card className="border-amber-200/90 bg-white p-4 sm:p-5">
            <div className="mb-2.5 flex items-center gap-2">
              <FileWarning className="h-4 w-4 text-clinical-warn" />
              <h2 className="text-sm font-semibold text-clinical-ink">
                Missing or Unavailable Information
              </h2>
            </div>
            <ul className="list-disc space-y-1.5 pl-4 text-xs leading-relaxed text-clinical-muted">
              {data.summary.missing_or_unavailable_information.map((msg, idx) => (
                <li key={idx}>{msg}</li>
              ))}
            </ul>
            {data.dataset_limitations.length > 0 ? (
              <div className="mt-3 border-t border-clinical-border pt-3">
                <p className="text-[11px] font-semibold uppercase tracking-wide text-clinical-muted">
                  Dataset Limitations
                </p>
                <ul className="mt-1 list-disc space-y-1 pl-4 text-xs text-clinical-muted">
                  {data.dataset_limitations.map((lim, idx) => (
                    <li key={idx}>{lim}</li>
                  ))}
                </ul>
              </div>
            ) : null}
          </Card>

          {/* Expandable Evidence Provenance */}
          <EvidenceList
            evidence={data.evidence}
            citedReferences={data.summary.cited_references}
            title="Traceable Database Evidence for Handoff Summary"
            defaultExpanded={false}
          />
        </>
      ) : null}

      <DatasetLimitationsNotice compact />
    </div>
  );
}
