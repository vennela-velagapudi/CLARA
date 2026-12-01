"use client";

import React from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Database,
  FlaskConical,
  HeartPulse,
  RefreshCw,
  Shield,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import type {
  AppHealthResponse,
  AuditChainVerificationResponse,
  AuditLogItemResponse,
  DatabaseHealthResponse,
  EmbeddingCoverageResponse,
  LLMHealthResponse,
  SecurityAccountOverviewResponse,
} from "@/lib/types/api";
import {
  Badge,
  Card,
  ErrorState,
  LoadingSkeleton,
  StatCard,
} from "@/components/ui/Primitives";

export type ServiceStatusKind = "Online" | "Degraded" | "Offline" | "Not Configured";

export function statusBadgeVariant(
  status: ServiceStatusKind,
): "teal" | "warn" | "danger" | "neutral" {
  switch (status) {
    case "Online":
      return "teal";
    case "Degraded":
      return "warn";
    case "Offline":
      return "danger";
    case "Not Configured":
      return "neutral";
  }
}

export interface DerivedRetrievalStatuses {
  sqlStatus: ServiceStatusKind;
  vectorStatus: ServiceStatusKind;
  hybridStatus: ServiceStatusKind;
  llmStatus: ServiceStatusKind;
  embeddingModelStatus: ServiceStatusKind;
  pgvectorStatus: ServiceStatusKind;
  dbStatus: ServiceStatusKind;
  backendStatus: ServiceStatusKind;
  hybridSummary: string;
}

export function deriveOperationalStatuses(params: {
  appHealth: AppHealthResponse | null;
  dbHealth: DatabaseHealthResponse | null;
  llmHealth: LLMHealthResponse | null;
  embHealth: EmbeddingCoverageResponse | null;
}): DerivedRetrievalStatuses {
  const { appHealth, dbHealth, llmHealth, embHealth } = params;

  const backendStatus: ServiceStatusKind =
    appHealth && (appHealth.status === "ok" || appHealth.status === "healthy")
      ? "Online"
      : appHealth
        ? "Degraded"
        : "Offline";

  const dbStatus: ServiceStatusKind = !dbHealth || !dbHealth.connected
    ? "Offline"
    : dbHealth.clinical_tables_accessible === dbHealth.clinical_tables_expected
      ? "Online"
      : "Degraded";

  const pgvectorStatus: ServiceStatusKind = !dbHealth || !dbHealth.connected
    ? "Offline"
    : dbHealth.pgvector?.vector_search_ready
      ? "Online"
      : dbHealth.pgvector?.enabled_in_database
        ? "Degraded"
        : "Not Configured";

  const llmStatus: ServiceStatusKind = !llmHealth || !llmHealth.reachable
    ? "Offline"
    : llmHealth.configured_model_available
      ? "Online"
      : "Degraded";

  const embeddingModelStatus: ServiceStatusKind = !llmHealth || !llmHealth.reachable
    ? "Offline"
    : llmHealth.configured_embedding_model_available
      ? "Online"
      : "Degraded";

  const sqlStatus: ServiceStatusKind = dbStatus;

  const hasEmbeddings = Boolean(embHealth && embHealth.total_embedded > 0);
  let vectorStatus: ServiceStatusKind;
  if (!dbHealth || !dbHealth.connected) {
    vectorStatus = "Offline";
  } else if (!dbHealth.pgvector?.vector_search_ready || !hasEmbeddings) {
    vectorStatus = "Not Configured";
  } else if (embeddingModelStatus === "Online") {
    vectorStatus = "Online";
  } else {
    vectorStatus = "Degraded";
  }

  let hybridStatus: ServiceStatusKind;
  let hybridSummary: string;
  if (sqlStatus === "Offline") {
    hybridStatus = "Offline";
    hybridSummary = "Unavailable while PostgreSQL is unreachable.";
  } else if (sqlStatus === "Online" && vectorStatus === "Online") {
    hybridStatus = "Online";
    hybridSummary =
      "SQL structured queries and pgvector semantic search are both active with weighted hybrid fusion.";
  } else if (sqlStatus === "Online" || sqlStatus === "Degraded") {
    hybridStatus = "Degraded";
    hybridSummary =
      "Structured SQL retrieval is active; semantic vector search is degraded or offline so queries fall back to SQL.";
  } else {
    hybridStatus = "Offline";
    hybridSummary = "Retrieval unavailable.";
  }

  return {
    sqlStatus,
    vectorStatus,
    hybridStatus,
    llmStatus,
    embeddingModelStatus,
    pgvectorStatus,
    dbStatus,
    backendStatus,
    hybridSummary,
  };
}

function outcomeVariant(outcome: string): "teal" | "warn" | "danger" | "neutral" {
  const normalized = outcome.toLowerCase();
  if (normalized === "success") return "teal";
  if (normalized === "denied") return "danger";
  if (normalized === "failure") return "warn";
  return "neutral";
}

function formatTimestamp(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

/* -------------------------------------------------------------------------- */
/* E. System Health Section                                                   */
/* -------------------------------------------------------------------------- */

export function AdminSystemHealthPanel({
  appHealth,
  dbHealth,
  llmHealth,
  embHealth,
  healthError,
  refreshing,
  onRefresh,
}: {
  appHealth: AppHealthResponse | null;
  dbHealth: DatabaseHealthResponse | null;
  llmHealth: LLMHealthResponse | null;
  embHealth: EmbeddingCoverageResponse | null;
  healthError: string | null;
  refreshing: boolean;
  onRefresh: () => void;
}) {
  const derived = deriveOperationalStatuses({ appHealth, dbHealth, llmHealth, embHealth });
  const ollamaRuntimeStatus: ServiceStatusKind = llmHealth?.reachable ? "Online" : "Offline";
  const apiConnectivityStatus: ServiceStatusKind = appHealth ? "Online" : "Offline";

  const rows: Array<{
    name: string;
    status: ServiceStatusKind;
    detail: string;
  }> = [
    {
      name: "FastAPI Backend Service",
      status: derived.backendStatus,
      detail: appHealth
        ? `${appHealth.service} v${appHealth.version} · Environment: ${appHealth.environment}`
        : "Unable to reach /health endpoint.",
    },
    {
      name: "Frontend / API Connectivity",
      status: apiConnectivityStatus,
      detail: appHealth
        ? "Authenticated browser session communicating with local FastAPI backend."
        : "Backend API unreachable from frontend client.",
    },
    {
      name: "PostgreSQL Database",
      status: derived.dbStatus,
      detail: dbHealth?.connected
        ? `Database ${dbHealth.database ?? "—"} · ${dbHealth.clinical_tables_accessible}/${dbHealth.clinical_tables_expected} clinical tables accessible${dbHealth.server_version ? ` · ${dbHealth.server_version.split(" on ")[0]}` : ""}`
        : dbHealth?.detail ?? "PostgreSQL connection unavailable.",
    },
    {
      name: "pgvector Extension",
      status: derived.pgvectorStatus,
      detail: dbHealth?.pgvector
        ? `${dbHealth.pgvector.enabled_in_database ? `Enabled (v${dbHealth.pgvector.enabled_version ?? "unknown"})` : "Disabled"} · Column: ${dbHealth.pgvector.clinical_embeddings_vector_column_type ?? "none"} · ${dbHealth.pgvector.status_note}`
        : "pgvector metadata unavailable.",
    },
    {
      name: "Ollama Local Runtime",
      status: ollamaRuntimeStatus,
      detail: llmHealth
        ? `Provider: ${llmHealth.provider} · Endpoint: ${llmHealth.base_url} · ${llmHealth.available_models.length} model(s) installed`
        : "Unable to query /api/v1/health/llm.",
    },
    {
      name: "Local LLM Model",
      status: derived.llmStatus,
      detail: llmHealth
        ? `Configured: ${llmHealth.configured_model} · ${llmHealth.configured_model_available ? "Installed and ready" : llmHealth.reachable ? "Model not found in local Ollama" : "Ollama offline"}`
        : "Model status unavailable.",
    },
    {
      name: "Local Embedding Model",
      status: derived.embeddingModelStatus,
      detail: llmHealth
        ? `Configured: ${llmHealth.configured_embedding_model} · ${llmHealth.configured_embedding_model_available ? "Installed and ready" : llmHealth.reachable ? "Embedding model not found in local Ollama" : "Ollama offline"}`
        : "Embedding model status unavailable.",
    },
  ];

  return (
    <div className="space-y-5">
      {healthError ? (
        <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
          {healthError}
        </div>
      ) : null}

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Backend API"
          value={derived.backendStatus}
          sublabel={appHealth ? `v${appHealth.version}` : "Unavailable"}
          icon={<HeartPulse className="h-4 w-4" />}
        />
        <StatCard
          label="PostgreSQL"
          value={derived.dbStatus}
          sublabel={
            dbHealth?.connected
              ? `${dbHealth.clinical_tables_accessible}/${dbHealth.clinical_tables_expected} tables`
              : "Disconnected"
          }
          icon={<Database className="h-4 w-4" />}
        />
        <StatCard
          label="pgvector"
          value={derived.pgvectorStatus}
          sublabel={dbHealth?.pgvector?.clinical_embeddings_vector_column_type ?? "Not enabled"}
        />
        <StatCard
          label="Local Ollama"
          value={ollamaRuntimeStatus}
          sublabel={llmHealth?.configured_model ?? "Unavailable"}
          icon={<Cpu className="h-4 w-4" />}
        />
      </div>

      <Card className="p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-clinical-ink">Live Service &amp; Runtime Checks</h2>
            <p className="mt-0.5 text-xs text-clinical-muted">
              Every status below is computed directly from live backend health endpoints.
            </p>
          </div>
          <button
            type="button"
            onClick={onRefresh}
            disabled={refreshing}
            className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-3 py-1.5 text-xs font-medium text-clinical-ink hover:bg-clinical-subtle disabled:opacity-50"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            {refreshing ? "Checking..." : "Re-run Health Checks"}
          </button>
        </div>

        <div className="mt-4 divide-y divide-clinical-border">
          {rows.map((row) => (
            <div
              key={row.name}
              className="flex flex-col gap-2 py-3 sm:flex-row sm:items-center sm:justify-between"
            >
              <div className="min-w-0">
                <p className="text-sm font-medium text-clinical-ink">{row.name}</p>
                <p className="mt-0.5 text-xs text-clinical-muted">{row.detail}</p>
              </div>
              <div className="shrink-0">
                <Badge variant={statusBadgeVariant(row.status)}>{row.status}</Badge>
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* F. AI & Retrieval Configuration Section                                    */
/* -------------------------------------------------------------------------- */

export function AdminAiRetrievalPanel({
  appHealth,
  dbHealth,
  llmHealth,
  embHealth,
}: {
  appHealth: AppHealthResponse | null;
  dbHealth: DatabaseHealthResponse | null;
  llmHealth: LLMHealthResponse | null;
  embHealth: EmbeddingCoverageResponse | null;
}) {
  const derived = deriveOperationalStatuses({ appHealth, dbHealth, llmHealth, embHealth });

  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="SQL Retrieval"
          value={derived.sqlStatus}
          sublabel="Structured patient-scoped queries"
        />
        <StatCard
          label="Vector Retrieval"
          value={derived.vectorStatus}
          sublabel={
            embHealth
              ? `${embHealth.total_embedded.toLocaleString()} vectors (${embHealth.embedding_dimension}-dim)`
              : "pgvector HNSW index"
          }
        />
        <StatCard
          label="Hybrid Retrieval"
          value={derived.hybridStatus}
          sublabel="SQL + Vector weighted fusion"
        />
        <StatCard
          label="Deterministic Fallback"
          value={llmHealth?.deterministic_fallback_enabled ? "Enabled" : "Disabled"}
          sublabel="Evidence-backed fallback when LLM is offline"
        />
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-clinical-ink">Live Retrieval Pipeline Status</h2>
          <p className="mt-1 text-xs text-clinical-muted">{derived.hybridSummary}</p>

          <dl className="mt-4 divide-y divide-clinical-border text-xs">
            <div className="flex items-center justify-between py-2.5">
              <dt className="text-clinical-muted">Structured SQL Retrieval</dt>
              <dd>
                <Badge variant={statusBadgeVariant(derived.sqlStatus)}>{derived.sqlStatus}</Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between py-2.5">
              <dt className="text-clinical-muted">pgvector Semantic Search</dt>
              <dd>
                <Badge variant={statusBadgeVariant(derived.vectorStatus)}>
                  {derived.vectorStatus}
                </Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between py-2.5">
              <dt className="text-clinical-muted">Hybrid SQL + Vector Fusion</dt>
              <dd>
                <Badge variant={statusBadgeVariant(derived.hybridStatus)}>
                  {derived.hybridStatus}
                </Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between py-2.5">
              <dt className="text-clinical-muted">Deterministic Fallback</dt>
              <dd>
                <Badge variant={llmHealth?.deterministic_fallback_enabled ? "teal" : "warn"}>
                  {llmHealth?.deterministic_fallback_enabled ? "Enabled" : "Disabled"}
                </Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between py-2.5">
              <dt className="text-clinical-muted">Local-Only Inference Policy</dt>
              <dd>
                <Badge
                  variant={
                    appHealth?.local_only_inference && !appHealth.external_llm_enabled
                      ? "teal"
                      : "warn"
                  }
                >
                  {appHealth?.local_only_inference && !appHealth.external_llm_enabled
                    ? "Enforced (No External APIs)"
                    : "External Enabled"}
                </Badge>
              </dd>
            </div>
          </dl>
        </Card>

        <Card className="p-5">
          <h2 className="text-sm font-semibold text-clinical-ink">Configured Local Models &amp; Index</h2>
          <p className="mt-1 text-xs text-clinical-muted">
            Active local model bindings reported by the backend health endpoints.
          </p>

          <dl className="mt-4 divide-y divide-clinical-border text-xs">
            <div className="flex items-center justify-between gap-2 py-2.5">
              <dt className="text-clinical-muted">LLM Generation Model</dt>
              <dd className="flex items-center gap-2 font-mono text-clinical-ink">
                <span>{llmHealth?.configured_model ?? "—"}</span>
                <Badge variant={statusBadgeVariant(derived.llmStatus)}>{derived.llmStatus}</Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2 py-2.5">
              <dt className="text-clinical-muted">Embedding Model</dt>
              <dd className="flex items-center gap-2 font-mono text-clinical-ink">
                <span>{embHealth?.embedding_model ?? llmHealth?.configured_embedding_model ?? "—"}</span>
                <Badge variant={statusBadgeVariant(derived.embeddingModelStatus)}>
                  {derived.embeddingModelStatus}
                </Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2 py-2.5">
              <dt className="text-clinical-muted">Vector Dimensions</dt>
              <dd className="font-mono text-clinical-ink">
                {embHealth ? `${embHealth.embedding_dimension} dimensions` : "—"}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2 py-2.5">
              <dt className="text-clinical-muted">Embedded Clinical Records</dt>
              <dd className="font-mono text-clinical-ink">
                {embHealth
                  ? `${embHealth.total_embedded.toLocaleString()} / ${embHealth.total_eligible.toLocaleString()} (${embHealth.total_coverage_pct.toFixed(1)}%)`
                  : "—"}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-2 py-2.5">
              <dt className="text-clinical-muted">Distinct Patients Indexed</dt>
              <dd className="font-mono text-clinical-ink">
                {embHealth ? embHealth.distinct_patients_covered : "—"}
              </dd>
            </div>
          </dl>
        </Card>
      </div>

      <Card className="p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-clinical-ink">
            Retrieval Architecture &amp; Recorded Engineering Evaluation
          </h2>
          <Badge variant="neutral">Offline Evaluation · Not Clinical Validation</Badge>
        </div>
        <p className="mt-1.5 text-xs leading-relaxed text-clinical-muted">
          CLARA routes clinician questions across 10 patient-scoped query intents combining exact
          PostgreSQL clinical tables with cosine-distance pgvector HNSW embeddings and weighted
          hybrid fusion. Every retrieval query is strictly scoped to the authorized target{" "}
          <code className="font-mono">subject_id</code> (and <code className="font-mono">hadm_id</code>{" "}
          when specified), preventing cross-patient leakage and returning verified source references
          even if the local LLM falls back to deterministic mode.
        </p>
      </Card>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* G. Security & Audit Section                                                */
/* -------------------------------------------------------------------------- */

export interface SecurityAuditSummaryCounts {
  totalEvents: number | null;
  failedLogins: number | null;
  deniedAccess: number | null;
  rateLimitEvents: number | null;
}

export function AdminSecurityAuditPanel({
  overview,
  summaryCounts,
  auditItems,
  auditTotal,
  auditLoading,
  auditError,
  outcomeFilter,
  actionFilter,
  onOutcomeFilterChange,
  onActionFilterChange,
  onRefreshAudit,
  verification,
  verifying,
  verifyError,
  onVerifyChain,
}: {
  overview: SecurityAccountOverviewResponse;
  summaryCounts: SecurityAuditSummaryCounts;
  auditItems: AuditLogItemResponse[];
  auditTotal: number;
  auditLoading: boolean;
  auditError: string | null;
  outcomeFilter: string;
  actionFilter: string;
  onOutcomeFilterChange: (value: string) => void;
  onActionFilterChange: (value: string) => void;
  onRefreshAudit: () => void;
  verification: AuditChainVerificationResponse | null;
  verifying: boolean;
  verifyError: string | null;
  onVerifyChain: () => void;
}) {
  return (
    <div className="space-y-5">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Recorded Audit Events"
          value={summaryCounts.totalEvents ?? auditTotal}
          sublabel="Append-only hash-chained log"
          icon={<Shield className="h-4 w-4" />}
        />
        <StatCard
          label="Failed Login Events"
          value={summaryCounts.failedLogins ?? "—"}
          sublabel={`${overview.locked_accounts} account(s) currently locked`}
        />
        <StatCard
          label="Access Denied (RBAC)"
          value={summaryCounts.deniedAccess ?? "—"}
          sublabel="Unauthorized route or patient attempts"
        />
        <StatCard
          label="Rate-Limit Triggers"
          value={summaryCounts.rateLimitEvents ?? "—"}
          sublabel={`${overview.active_sessions} active clinician session(s)`}
          icon={<ShieldCheck className="h-4 w-4" />}
        />
      </div>

      <Card className="p-5">
        <h2 className="text-sm font-semibold text-clinical-ink">Authorization &amp; Security Controls</h2>
        <dl className="mt-3 grid gap-3 text-xs sm:grid-cols-2 lg:grid-cols-4">
          <div className="flex items-center justify-between rounded-lg border border-clinical-border px-3 py-2.5">
            <dt className="text-clinical-muted">API Authentication</dt>
            <dd>
              <Badge variant={overview.auth_enabled ? "teal" : "warn"}>
                {overview.auth_enabled ? "Enforced" : "Local Dev Mode"}
              </Badge>
            </dd>
          </div>
          <div className="flex items-center justify-between rounded-lg border border-clinical-border px-3 py-2.5">
            <dt className="text-clinical-muted">JWT Signing</dt>
            <dd>
              <Badge variant={overview.jwt_configured ? "teal" : "danger"}>
                {overview.jwt_configured ? "Configured" : "Not Configured"}
              </Badge>
            </dd>
          </div>
          <div className="flex items-center justify-between rounded-lg border border-clinical-border px-3 py-2.5">
            <dt className="text-clinical-muted">RBAC Enforcement</dt>
            <dd>
              <Badge variant={overview.rbac_enforced ? "teal" : "warn"}>
                {overview.rbac_enforced ? "Enforced" : "Disabled"}
              </Badge>
            </dd>
          </div>
          <div className="flex items-center justify-between rounded-lg border border-clinical-border px-3 py-2.5">
            <dt className="text-clinical-muted">Patient Assignment Scope</dt>
            <dd>
              <Badge variant={overview.patient_assignment_enforced ? "teal" : "warn"}>
                {overview.patient_assignment_enforced ? "Enforced" : "Pending"}
              </Badge>
            </dd>
          </div>
        </dl>
      </Card>

      <Card className="space-y-4 p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-clinical-ink">
              Tamper-Evident Security Audit Trail
            </h2>
            <p className="mt-0.5 text-xs text-clinical-muted">
              Read-only SHA-256 hash-chained audit events ({auditTotal} matching). Zero patient
              clinical payloads or credentials are logged.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onRefreshAudit}
              disabled={auditLoading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-3 py-1.5 text-xs font-medium text-clinical-ink hover:bg-clinical-subtle disabled:opacity-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
            <button
              type="button"
              onClick={onVerifyChain}
              disabled={verifying}
              className="inline-flex items-center gap-1.5 rounded-lg bg-clinical-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-clinical-accent-dark disabled:opacity-50"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {verifying ? "Verifying Chain..." : "Verify Hash Chain"}
            </button>
          </div>
        </div>

        {verifyError ? (
          <div
            role="alert"
            className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800"
          >
            {verifyError}
          </div>
        ) : null}

        {verification ? (
          <div
            role="status"
            className={`rounded-lg border px-4 py-3 text-xs ${
              verification.valid
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : "border-rose-200 bg-rose-50 text-rose-900"
            }`}
          >
            <div className="flex items-center gap-2 font-semibold">
              {verification.valid ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              ) : (
                <ShieldAlert className="h-4 w-4 text-rose-600" />
              )}
              <span>
                {verification.valid
                  ? `Hash Chain Verified Intact (${verification.checked_count} events checked)`
                  : `Hash Chain Integrity Failure at Event #${verification.first_invalid_id ?? "unknown"} (${verification.failure_reason ?? "mismatch"})`}
              </span>
            </div>
            {verification.latest_event_hash ? (
              <p className="mt-1 font-mono text-[11px] opacity-85">
                Latest hash: {verification.latest_event_hash.slice(0, 24)}...
              </p>
            ) : null}
            <p className="mt-1 opacity-80">{verification.chain_limitation_note}</p>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-clinical-muted">
            <span>Outcome:</span>
            <select
              aria-label="Filter audit logs by outcome"
              value={outcomeFilter}
              onChange={(e) => onOutcomeFilterChange(e.target.value)}
              className="rounded-md border border-clinical-border bg-white px-2.5 py-1 text-xs text-clinical-ink"
            >
              <option value="">All outcomes</option>
              <option value="success">Success</option>
              <option value="failure">Failure</option>
              <option value="denied">Denied</option>
            </select>
          </label>

          <label className="flex items-center gap-2 text-xs text-clinical-muted">
            <span>Action:</span>
            <input
              type="text"
              aria-label="Filter audit logs by exact action"
              placeholder="e.g. auth.login.failure"
              value={actionFilter}
              onChange={(e) => onActionFilterChange(e.target.value)}
              className="rounded-md border border-clinical-border bg-white px-2.5 py-1 text-xs text-clinical-ink"
            />
          </label>
        </div>

        {auditLoading ? (
          <LoadingSkeleton rows={3} />
        ) : auditError ? (
          <ErrorState
            title="Unable to load audit log events"
            message={auditError}
            onRetry={onRefreshAudit}
          />
        ) : auditItems.length === 0 ? (
          <p className="rounded-lg border border-dashed border-clinical-border p-4 text-center text-xs text-clinical-muted">
            No security audit events match the current filter.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border text-[11px] uppercase tracking-wider text-clinical-muted">
                  <th className="py-2 pr-3">Occurred</th>
                  <th className="py-2 pr-3">Action</th>
                  <th className="py-2 pr-3">Outcome</th>
                  <th className="py-2 pr-3">Actor</th>
                  <th className="py-2 pr-3">Resource</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2">Hash Prefix</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {auditItems.map((ev) => (
                  <tr key={ev.event_id} className="hover:bg-clinical-subtle/40">
                    <td className="whitespace-nowrap py-2 pr-3 text-clinical-muted">
                      {formatTimestamp(ev.occurred_at)}
                    </td>
                    <td className="whitespace-nowrap py-2 pr-3 font-mono font-medium text-clinical-ink">
                      {ev.action}
                    </td>
                    <td className="whitespace-nowrap py-2 pr-3">
                      <Badge variant={outcomeVariant(ev.outcome)}>{ev.outcome}</Badge>
                    </td>
                    <td className="whitespace-nowrap py-2 pr-3 text-clinical-muted">
                      {ev.actor_user_id ? `#${ev.actor_user_id}` : "anonymous"}
                      {ev.actor_role ? ` (${ev.actor_role})` : ""}
                    </td>
                    <td className="whitespace-nowrap py-2 pr-3 font-mono text-clinical-muted">
                      {ev.resource_type}
                      {ev.subject_id ? ` · subject ${ev.subject_id}` : ""}
                    </td>
                    <td className="whitespace-nowrap py-2 pr-3 font-mono text-clinical-muted">
                      {ev.http_status ?? "—"}
                    </td>
                    <td className="whitespace-nowrap py-2 font-mono text-[11px] text-clinical-muted">
                      {ev.event_hash.slice(0, 12)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* H. Research & Dataset Information Section                                  */
/* -------------------------------------------------------------------------- */

export function AdminResearchDatasetPanel({
  appHealth,
  dbHealth,
  embHealth,
  totalPatients,
}: {
  appHealth: AppHealthResponse | null;
  dbHealth: DatabaseHealthResponse | null;
  embHealth: EmbeddingCoverageResponse | null;
  totalPatients: number | null;
}) {
  return (
    <div className="space-y-5">
      <div
        role="note"
        className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/90 p-4 text-xs text-amber-950"
      >
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
        <div className="space-y-1">
          <p className="font-semibold">
            Local Clinical Evaluation Environment — Not Approved for Production Clinical Care
          </p>
          <p className="leading-relaxed text-amber-900">
            This CLARA instance runs strictly locally for evaluation and longitudinal retrieval.
            All AI inference executes locally with external clinical APIs disabled.
          </p>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Indexed Patients"
          value={totalPatients ?? "—"}
          sublabel="Active clinical cohort"
          icon={<FlaskConical className="h-4 w-4" />}
        />
        <StatCard
          label="Clinical Tables"
          value={
            dbHealth
              ? `${dbHealth.clinical_tables_accessible} / ${dbHealth.clinical_tables_expected}`
              : "—"
          }
          sublabel={dbHealth?.connected ? `PostgreSQL (${dbHealth.database})` : "Database offline"}
          icon={<Database className="h-4 w-4" />}
        />
        <StatCard
          label="Local Inference"
          value={appHealth?.local_only_inference ? "Enforced" : "Disabled"}
          sublabel="External clinical APIs disabled"
        />
        <StatCard
          label="Total Embeddings"
          value={embHealth ? embHealth.total_embedded.toLocaleString() : "—"}
          sublabel={
            embHealth
              ? `${embHealth.total_coverage_pct.toFixed(1)}% coverage (${embHealth.embedding_dimension}-dim)`
              : "Embedding coverage unavailable"
          }
        />
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-clinical-ink">Runtime &amp; Compliance Controls</h2>
          <dl className="mt-3 divide-y divide-clinical-border text-xs">
            <div className="flex items-center justify-between py-2.5">
              <dt className="text-clinical-muted">API Version &amp; Environment</dt>
              <dd className="font-mono text-clinical-ink">
                {appHealth ? `v${appHealth.version} (${appHealth.environment})` : "—"}
              </dd>
            </div>
            <div className="flex items-center justify-between py-2.5">
              <dt className="text-clinical-muted">Local-Only Inference</dt>
              <dd>
                <Badge variant={appHealth?.local_only_inference ? "teal" : "warn"}>
                  {appHealth?.local_only_inference ? "Enforced" : "Disabled"}
                </Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between py-2.5">
              <dt className="text-clinical-muted">External Clinical APIs</dt>
              <dd>
                <Badge variant={!appHealth?.external_llm_enabled ? "teal" : "danger"}>
                  {!appHealth?.external_llm_enabled ? "Disabled (Compliant)" : "Enabled"}
                </Badge>
              </dd>
            </div>
          </dl>
        </Card>

        <Card className="p-5">
          <h2 className="text-sm font-semibold text-clinical-ink">Clinical Safety Controls</h2>
          <ul className="mt-3 list-disc space-y-2 pl-4 text-xs leading-relaxed text-clinical-muted">
            <li>
              <strong className="text-clinical-ink">Patient-scoped isolation:</strong> Every query,
              summary, and chat session is strictly scoped to a single authorized patient.
            </li>
            <li>
              <strong className="text-clinical-ink">Past medication orders:</strong> Recorded
              hospital prescriptions are presented as historical orders rather than active home
              medications.
            </li>
            <li>
              <strong className="text-clinical-ink">Missing-value preservation:</strong> Missing
              lab values, units, and reference ranges are preserved explicitly without silent
              imputation.
            </li>
            <li>
              <strong className="text-clinical-ink">Evidence grounding:</strong> Generated handoffs
              and answers link back to expandable supporting records.
            </li>
          </ul>
        </Card>
      </div>

      {embHealth && embHealth.by_table.length > 0 ? (
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-clinical-ink">
            Per-Table Clinical Embedding Coverage (Aggregate Metadata Only)
          </h2>
          <p className="mt-0.5 text-xs text-clinical-muted">
            Model: <code className="font-mono">{embHealth.embedding_model}</code> (
            {embHealth.embedding_dimension}-dim) across {embHealth.distinct_patients_covered}{" "}
            patients.
          </p>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border text-[11px] uppercase tracking-wider text-clinical-muted">
                  <th className="py-2 pr-4">Source Table</th>
                  <th className="py-2 pr-4">Eligible Rows</th>
                  <th className="py-2 pr-4">Embedded Rows</th>
                  <th className="py-2 pr-4">Patients Covered</th>
                  <th className="py-2">Coverage</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {embHealth.by_table.map((row) => (
                  <tr key={row.source_table}>
                    <td className="py-2 pr-4 font-mono font-medium text-clinical-ink">
                      {row.source_table}
                    </td>
                    <td className="py-2 pr-4 font-mono text-clinical-muted">
                      {row.eligible_count.toLocaleString()}
                    </td>
                    <td className="py-2 pr-4 font-mono text-clinical-ink">
                      {row.embedded_count.toLocaleString()}
                    </td>
                    <td className="py-2 pr-4 font-mono text-clinical-muted">
                      {row.distinct_patients}
                    </td>
                    <td className="py-2">
                      <Badge variant={row.coverage_pct >= 99.9 ? "teal" : "warn"}>
                        {row.coverage_pct.toFixed(1)}%
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : null}
    </div>
  );
}
