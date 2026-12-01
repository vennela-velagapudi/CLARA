"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Shield, ShieldCheck, Users } from "lucide-react";
import { ApiError, getSecurityOverview } from "@/lib/api/client";
import type { SecurityAccountOverviewResponse } from "@/lib/types/api";
import {
  Badge,
  Card,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  StatCard,
} from "@/components/ui/Primitives";

export function SecurityOverviewView() {
  const [overview, setOverview] = useState<SecurityAccountOverviewResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const retry = useCallback(() => setReloadToken((n) => n + 1), []);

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

  if (loading) {
    return (
      <div className="space-y-4">
        <PageHeader
          title="Security & Account Overview"
          description="Read-only aggregate account and authorization posture metadata."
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
        description="Read-only aggregate account statistics and backend authorization posture. Zero patient clinical records are included."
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
    </div>
  );
}
