"use client";

import React, { useCallback, useEffect, useState } from "react";
import { CheckCircle2, RefreshCw, Shield, ShieldAlert, ShieldCheck, Users } from "lucide-react";
import {
  ApiError,
  getSecurityOverview,
  listAuditLogs,
  verifyAuditLogChain,
} from "@/lib/api/client";
import type {
  AuditChainVerificationResponse,
  AuditLogItemResponse,
  SecurityAccountOverviewResponse,
} from "@/lib/types/api";
import {
  Badge,
  Card,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  StatCard,
} from "@/components/ui/Primitives";

function outcomeVariant(outcome: string): "teal" | "warn" | "danger" | "neutral" {
  const normalized = outcome.toLowerCase();
  if (normalized === "success") return "teal";
  if (normalized === "denied") return "danger";
  if (normalized === "failure") return "warn";
  return "neutral";
}

function formatUtcTimestamp(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export function SecurityOverviewView() {
  const [overview, setOverview] = useState<SecurityAccountOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [auditItems, setAuditItems] = useState<AuditLogItemResponse[]>([]);
  const [auditTotal, setAuditTotal] = useState(0);
  const [auditLoading, setAuditLoading] = useState(true);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [outcomeFilter, setOutcomeFilter] = useState<string>("");
  const [actionFilter, setActionFilter] = useState<string>("");
  const [auditReloadToken, setAuditReloadToken] = useState(0);

  const [verification, setVerification] = useState<AuditChainVerificationResponse | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  const retry = useCallback(() => setReloadToken((n) => n + 1), []);
  const refreshAudit = useCallback(() => setAuditReloadToken((n) => n + 1), []);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setLoading(true);
      setError(null);
      try {
        const res = await getSecurityOverview();
        if (cancelled) return;
        setOverview(res);
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof ApiError
            ? err.message
            : "Unable to load security overview metadata from the CLARA backend.",
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [reloadToken]);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setAuditLoading(true);
      setAuditError(null);
      try {
        const res = await listAuditLogs({
          limit: 25,
          offset: 0,
          outcome: outcomeFilter || null,
          action: actionFilter.trim() || null,
        });
        if (cancelled) return;
        setAuditItems(res.items);
        setAuditTotal(res.pagination.total);
      } catch (err) {
        if (cancelled) return;
        setAuditError(
          err instanceof ApiError
            ? err.message
            : "Unable to load security audit events from the CLARA backend.",
        );
      } finally {
        if (!cancelled) setAuditLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [outcomeFilter, actionFilter, auditReloadToken]);

  const handleVerifyChain = useCallback(async () => {
    setVerifying(true);
    setVerifyError(null);
    try {
      const result = await verifyAuditLogChain();
      setVerification(result);
    } catch (err) {
      setVerifyError(
        err instanceof ApiError
          ? err.message
          : "Unable to verify audit hash-chain integrity.",
      );
    } finally {
      setVerifying(false);
    }
  }, []);

  if (loading) {
    return (
      <div className="space-y-4">
        <PageHeader
          title="Security & Account Overview"
          description="Read-only aggregate account, authorization posture, and tamper-evident audit metadata."
        />
        <LoadingSkeleton rows={4} />
      </div>
    );
  }

  if (error || !overview) {
    return (
      <div className="space-y-4">
        <PageHeader title="Security & Account Overview" />
        <ErrorState
          title="Unable to load security overview"
          message={error ?? "Security metadata could not be retrieved."}
          onRetry={retry}
        />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Security & Account Overview"
        description="Read-only aggregate account statistics, authorization posture, and tamper-evident audit logs. Zero clinical patient payloads or credentials are displayed."
        actions={
          <Badge variant="teal">
            <Shield className="h-3 w-3" />
            Read-Only Metadata
          </Badge>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard label="Total Accounts" value={overview.total_accounts} icon={<Users className="h-4 w-4" />} />
        <StatCard label="Active Accounts" value={overview.active_accounts} />
        <StatCard label="Inactive / Locked" value={`${overview.inactive_accounts} / ${overview.locked_accounts}`} />
        <StatCard label="Active Sessions" value={overview.active_sessions} icon={<ShieldCheck className="h-4 w-4" />} />
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <Card className="p-5">
          <h2 className="text-sm font-semibold text-clinical-ink">Accounts by Role</h2>
          <dl className="mt-3 divide-y divide-clinical-border text-sm">
            {Object.entries(overview.accounts_by_role).map(([roleName, count]) => (
              <div key={roleName} className="flex items-center justify-between py-2">
                <dt className="capitalize text-clinical-muted">{roleName}</dt>
                <dd className="font-mono font-semibold text-clinical-ink">{count}</dd>
              </div>
            ))}
          </dl>
        </Card>

        <Card className="p-5">
          <h2 className="text-sm font-semibold text-clinical-ink">Authorization Posture</h2>
          <dl className="mt-3 divide-y divide-clinical-border text-sm">
            <div className="flex items-center justify-between py-2">
              <dt className="text-clinical-muted">API Authentication Enforced</dt>
              <dd>
                <Badge variant={overview.auth_enabled ? "teal" : "warn"}>
                  {overview.auth_enabled ? "Enabled" : "Local Dev Mode"}
                </Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between py-2">
              <dt className="text-clinical-muted">JWT Signing Configured</dt>
              <dd>
                <Badge variant={overview.jwt_configured ? "teal" : "danger"}>
                  {overview.jwt_configured ? "Configured" : "Not Configured"}
                </Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between py-2">
              <dt className="text-clinical-muted">Role-Based Access Control (RBAC)</dt>
              <dd>
                <Badge variant="teal">{overview.rbac_enforced ? "Enforced" : "Disabled"}</Badge>
              </dd>
            </div>
            <div className="flex items-center justify-between py-2">
              <dt className="text-clinical-muted">Patient Assignment Authorization</dt>
              <dd>
                <Badge variant={overview.patient_assignment_enforced ? "teal" : "warn"}>
                  {overview.patient_assignment_enforced ? "Enforced" : "Pending"}
                </Badge>
              </dd>
            </div>
          </dl>
        </Card>
      </div>

      {/* Phase 6E — Read-Only Tamper-Evident Security Audit Trail */}
      <Card className="p-5 space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-clinical-ink">
              Tamper-Evident Security Audit Trail
            </h2>
            <p className="mt-0.5 text-xs text-clinical-muted">
              Append-only SHA-256 hash-chained log of authentication, authorization, admin, and clinical access events ({auditTotal} matching).
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={refreshAudit}
              disabled={auditLoading}
              className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-3 py-1.5 text-xs font-medium text-clinical-ink hover:bg-clinical-bg disabled:opacity-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
            <button
              type="button"
              onClick={handleVerifyChain}
              disabled={verifying}
              className="inline-flex items-center gap-1.5 rounded-lg bg-clinical-teal px-3 py-1.5 text-xs font-medium text-white hover:opacity-90 disabled:opacity-50"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {verifying ? "Verifying Chain..." : "Verify Hash Chain"}
            </button>
          </div>
        </div>

        {verifyError && (
          <div
            role="alert"
            className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
          >
            {verifyError}
          </div>
        )}

        {verification && (
          <div
            role="status"
            className={`rounded-lg border px-4 py-3 text-xs ${
              verification.valid
                ? "border-emerald-200 bg-emerald-50 text-emerald-900"
                : "border-red-200 bg-red-50 text-red-900"
            }`}
          >
            <div className="flex items-center gap-2 font-semibold">
              {verification.valid ? (
                <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              ) : (
                <ShieldAlert className="h-4 w-4 text-red-600" />
              )}
              <span>
                {verification.valid
                  ? `Hash Chain Verified Intact (${verification.checked_count} events checked)`
                  : `Hash Chain Integrity Failure at Event #${verification.first_invalid_id ?? "unknown"} (${verification.failure_reason ?? "mismatch"})`}
              </span>
            </div>
            {verification.latest_event_hash && (
              <p className="mt-1 font-mono text-[11px] opacity-85">
                Latest hash: {verification.latest_event_hash.slice(0, 24)}...
              </p>
            )}
            <p className="mt-1 opacity-80">{verification.chain_limitation_note}</p>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-xs text-clinical-muted">
            <span>Outcome:</span>
            <select
              aria-label="Filter audit logs by outcome"
              value={outcomeFilter}
              onChange={(e) => setOutcomeFilter(e.target.value)}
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
              placeholder="e.g. auth.login.success"
              value={actionFilter}
              onChange={(e) => setActionFilter(e.target.value)}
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
            onRetry={refreshAudit}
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
                  <th className="py-2 pr-3">Request ID</th>
                  <th className="py-2">Hash Prefix</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {auditItems.map((ev) => (
                  <tr key={ev.event_id} className="hover:bg-clinical-bg/50">
                    <td className="whitespace-nowrap py-2 pr-3 text-clinical-muted">
                      {formatUtcTimestamp(ev.occurred_at)}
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
                      {ev.subject_id
                        ? ` · subject ${ev.subject_id}`
                        : ev.resource_id
                          ? ` · ${ev.resource_id.slice(0, 12)}`
                          : ""}
                    </td>
                    <td className="whitespace-nowrap py-2 pr-3 font-mono text-clinical-muted">
                      {ev.http_status ?? "—"}
                    </td>
                    <td className="whitespace-nowrap py-2 pr-3 font-mono text-clinical-muted">
                      {ev.request_id ? ev.request_id.slice(0, 12) : "—"}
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
