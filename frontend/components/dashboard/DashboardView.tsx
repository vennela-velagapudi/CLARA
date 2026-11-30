"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowRight,
  Cpu,
  Database,
  History,
  Search,
  Server,
  Users,
} from "lucide-react";
import {
  ApiError,
  getAppHealth,
  getDatabaseHealth,
  getLLMHealth,
  listPatients,
} from "@/lib/api/client";
import type {
  AppHealthResponse,
  DatabaseHealthResponse,
  LLMHealthResponse,
} from "@/lib/types/api";
import {
  Badge,
  Card,
  DatasetLimitationsNotice,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  StatCard,
} from "@/components/ui/Primitives";

export function DashboardView() {
  const router = useRouter();
  const [lookupId, setLookupId] = useState("");
  const [lookupError, setLookupError] = useState<string | null>(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [appHealth, setAppHealth] = useState<AppHealthResponse | null>(null);
  const [dbHealth, setDbHealth] = useState<DatabaseHealthResponse | null>(null);
  const [llmHealth, setLlmHealth] = useState<LLMHealthResponse | null>(null);
  const [totalPatients, setTotalPatients] = useState<number | null>(null);

  const [reloadToken, setReloadToken] = useState(0);

  const loadStatus = useCallback(() => {
    setReloadToken((n) => n + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setLoading(true);
      setError(null);
      try {
        const [appRes, dbRes, llmRes, patRes] = await Promise.all([
          getAppHealth(),
          getDatabaseHealth(),
          getLLMHealth(),
          listPatients({ limit: 1, offset: 0 }),
        ]);
        if (cancelled) return;
        setAppHealth(appRes);
        setDbHealth(dbRes);
        setLlmHealth(llmRes);
        setTotalPatients(patRes.pagination.total);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof ApiError
            ? err.message
            : "Unable to load CLARA system telemetry from the local FastAPI backend.",
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [reloadToken]);

  function handleDirectLookup(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = lookupId.trim();
    if (!/^\d+$/.test(trimmed) || Number(trimmed) <= 0) {
      setLookupError("Enter a valid positive numeric MIMIC-IV subject_id.");
      return;
    }
    setLookupError(null);
    router.push(`/patients/${trimmed}`);
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Clinical Longitudinal Review Dashboard"
        description="CLARA helps incoming physicians review longitudinal patient histories, laboratory trends, and evidence-grounded handoff summaries from local structured EHR records."
        actions={
          <Link
            href="/patients"
            className="inline-flex items-center gap-2 rounded-lg bg-clinical-accent px-4 py-2 text-sm font-medium text-white transition hover:bg-clinical-accent-dark"
          >
            <Users className="h-4 w-4" />
            Open Patient Directory
          </Link>
        }
      />

      <DatasetLimitationsNotice />

      {/* Direct patient lookup */}
      <Card className="p-5">
        <h2 className="text-sm font-semibold text-clinical-ink">Quick Patient Lookup</h2>
        <p className="mt-1 text-xs text-clinical-muted">
          Jump directly to a patient record by numeric <code className="font-mono">subject_id</code>, or browse the complete directory.
        </p>
        <form onSubmit={handleDirectLookup} className="mt-3 flex flex-col gap-2 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-clinical-muted" />
            <input
              type="text"
              inputMode="numeric"
              value={lookupId}
              onChange={(e) => {
                setLookupId(e.target.value);
                if (lookupError) setLookupError(null);
              }}
              placeholder="Enter numeric subject_id (e.g., from Patient Directory)"
              aria-label="Search patient by subject_id"
              className="w-full rounded-lg border border-clinical-border bg-white py-2 pr-3 pl-9 text-sm text-clinical-ink placeholder:text-clinical-muted/70 focus:border-clinical-accent focus:outline-none"
            />
          </div>
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-clinical-accent px-4 py-2 text-sm font-medium text-white transition hover:bg-clinical-accent-dark"
          >
            Open Patient
            <ArrowRight className="h-4 w-4" />
          </button>
          <Link
            href="/patients"
            className="inline-flex items-center justify-center rounded-lg border border-clinical-border bg-white px-4 py-2 text-sm font-medium text-clinical-ink transition hover:bg-clinical-subtle"
          >
            Browse All
          </Link>
        </form>
        {lookupError ? <p className="mt-2 text-xs text-clinical-danger">{lookupError}</p> : null}
      </Card>

      {/* Live backend status cards */}
      {loading ? (
        <LoadingSkeleton rows={3} />
      ) : error ? (
        <ErrorState title="Backend connection issue" message={error} onRetry={loadStatus} />
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard
              label="Patients Available"
              value={totalPatients ?? "—"}
              sublabel={appHealth?.dataset ?? "MIMIC-IV Demo 2.2"}
              icon={<Users className="h-4 w-4" />}
            />
            <StatCard
              label="Structured Tables"
              value={
                dbHealth
                  ? `${dbHealth.clinical_tables_accessible} / ${dbHealth.clinical_tables_expected}`
                  : "—"
              }
              sublabel={dbHealth?.connected ? `PostgreSQL (${dbHealth.database})` : "Database offline"}
              icon={<Database className="h-4 w-4" />}
            />
            <StatCard
              label="Local LLM Runtime"
              value={llmHealth?.reachable ? "Online" : "Fallback"}
              sublabel={
                llmHealth
                  ? `${llmHealth.configured_model} (${llmHealth.provider})`
                  : "Ollama status unavailable"
              }
              icon={<Cpu className="h-4 w-4" />}
            />
            <StatCard
              label="Retrieval Mode"
              value="SQL Only"
              sublabel={
                dbHealth?.pgvector?.vector_search_ready
                  ? "pgvector active"
                  : "pgvector unavailable · No note/ module"
              }
              icon={<Server className="h-4 w-4" />}
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-2">
            <Card className="p-5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-clinical-ink">System Verification Status</h2>
                <Badge variant={dbHealth?.connected ? "teal" : "danger"}>
                  {dbHealth?.connected ? "Backend Connected" : "Disconnected"}
                </Badge>
              </div>
              <dl className="mt-4 space-y-2.5 text-xs">
                <div className="flex items-center justify-between border-b border-clinical-border/60 pb-2">
                  <dt className="text-clinical-muted">API Version</dt>
                  <dd className="font-mono text-clinical-ink">{appHealth?.version ?? "—"}</dd>
                </div>
                <div className="flex items-center justify-between border-b border-clinical-border/60 pb-2">
                  <dt className="text-clinical-muted">Local-Only Inference</dt>
                  <dd className="font-medium text-clinical-ink">
                    {appHealth?.local_only_inference ? "Enforced (External APIs Disabled)" : "External enabled"}
                  </dd>
                </div>
                <div className="flex items-center justify-between border-b border-clinical-border/60 pb-2">
                  <dt className="text-clinical-muted">Clinical Notes Module (`note/`)</dt>
                  <dd>
                    <Badge variant="warn">Not Present in Demo 2.2</Badge>
                  </dd>
                </div>
                <div className="flex items-center justify-between border-b border-clinical-border/60 pb-2">
                  <dt className="text-clinical-muted">pgvector Extension</dt>
                  <dd>
                    <Badge variant={dbHealth?.pgvector?.enabled_in_database ? "teal" : "neutral"}>
                      {dbHealth?.pgvector?.enabled_in_database ? "Enabled" : "Not Installed (_float8 placeholder)"}
                    </Badge>
                  </dd>
                </div>
                <div className="flex items-center justify-between">
                  <dt className="text-clinical-muted">Deterministic Fallback</dt>
                  <dd className="font-medium text-clinical-ink">
                    {llmHealth?.deterministic_fallback_enabled ? "Active" : "Disabled"}
                  </dd>
                </div>
              </dl>
            </Card>

            <EmptyState
              title="No Recent Clinician Activity Tracked"
              description="This research build does not persist clinician login sessions or recent review audit feeds. Open the Patient Directory to select a de-identified patient for longitudinal review."
              icon={<History className="h-5 w-5" />}
              action={
                <Link
                  href="/patients"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-3.5 py-2 text-xs font-medium text-clinical-ink transition hover:bg-clinical-subtle"
                >
                  Browse Patient Directory
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              }
            />
          </div>
        </>
      )}
    </div>
  );
}
