"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowRight,
  Clock,
  Search,
  ShieldCheck,
  Users,
} from "lucide-react";
import {
  ApiError,
  getRecentPatients,
  recordPatientOpen,
} from "@/lib/api/client";
import type { RecentPatientItem } from "@/lib/types/api";
import { useOptionalAuth } from "@/lib/auth/auth-context";
import { PatientDirectoryView } from "@/components/patients/PatientDirectoryView";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  StatCard,
} from "@/components/ui/Primitives";
import { formatGenderLabel, formatRelativeOpenedTime } from "@/lib/utils/format";

export function DashboardView() {
  const router = useRouter();
  const auth = useOptionalAuth();
  const user = auth?.user ?? null;
  const activeUserId = user?.user_id ?? null;
  const sessionVersion = auth?.sessionVersion ?? 0;
  const isAuditor = user?.role === "auditor";
  const isAdmin = user?.role === "admin";

  // Section 2 — live patient overview total populated from backend directory
  const [totalPatients, setTotalPatients] = useState<number | null>(null);

  // Section 3 — quick patient lookup
  const [lookupId, setLookupId] = useState("");
  const [lookupError, setLookupError] = useState<string | null>(null);

  // Section 4 — personalized per-doctor recently opened patients (PostgreSQL-backed)
  const [recentPatients, setRecentPatients] = useState<RecentPatientItem[]>([]);
  const [recentLoading, setRecentLoading] = useState(true);
  const [recentError, setRecentError] = useState<string | null>(null);
  const [recentReloadToken, setRecentReloadToken] = useState(0);

  const reloadRecent = useCallback(() => {
    setRecentReloadToken((n) => n + 1);
  }, []);

  const handleTotalLoaded = useCallback((total: number) => {
    setTotalPatients(total);
  }, []);

  const handleRecordPatientOpen = useCallback(
    (subjectId: number) => {
      if (!auth?.isAuthenticated) return;
      void recordPatientOpen(subjectId).catch(() => {
        // Server-side GET /api/v1/patients/{subject_id} also records authorized visits
        // and rejects unauthorized or nonexistent patient IDs without persisting.
      });
    },
    [auth?.isAuthenticated],
  );

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setRecentLoading(true);
      setRecentError(null);
      try {
        const res = await getRecentPatients({ limit: 6 });
        if (cancelled) return;
        setRecentPatients(res.items);
      } catch (err) {
        if (cancelled) return;
        setRecentError(
          err instanceof ApiError
            ? err.message
            : "Unable to load your recently opened patients right now.",
        );
      } finally {
        if (!cancelled) setRecentLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [activeUserId, sessionVersion, recentReloadToken]);

  function handleDirectLookup(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = lookupId.trim();
    if (!/^\d+$/.test(trimmed) || Number(trimmed) <= 0) {
      setLookupError("Enter a valid positive numeric patient ID.");
      return;
    }
    const numericId = Number(trimmed);
    setLookupError(null);
    handleRecordPatientOpen(numericId);
    router.push(`/patients/${numericId}`);
  }

  const greetingTitle = user?.full_name ? `Welcome back, ${user.full_name}` : "Welcome back";

  return (
    <div className="space-y-6">
      {/* Section 1 — Welcome */}
      <section
        aria-label="Welcome"
        className="flex flex-col gap-3 border-b border-clinical-border pb-5 sm:flex-row sm:items-center sm:justify-between"
      >
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-2xl font-semibold tracking-tight text-clinical-ink">
              {greetingTitle}
            </h1>
            {user?.department ? <Badge variant="teal">{user.department}</Badge> : null}
          </div>
          <p className="mt-1.5 max-w-2xl text-sm text-clinical-muted">
            Review patient histories, monitor clinical trends and access evidence-grounded clinical
            assistance.
          </p>
        </div>

        {isAdmin ? (
          <Link
            href="/admin"
            className="inline-flex items-center gap-2 self-start rounded-lg border border-clinical-border bg-white px-4 py-2 text-sm font-medium text-clinical-ink transition hover:bg-clinical-subtle sm:self-auto"
          >
            <ShieldCheck className="h-4 w-4 text-clinical-accent" />
            Open Admin Dashboard
          </Link>
        ) : null}
      </section>

      {/* Section 2 — Patient Overview & Section 3 — Quick Patient Lookup */}
      <div className="grid gap-4 lg:grid-cols-3">
        <section aria-label="Patient Overview">
          <StatCard
            label={isAdmin ? "Total Patients" : isAuditor ? "Authorized Patients" : "Assigned Patients"}
            value={totalPatients !== null ? totalPatients : "—"}
            sublabel="Available for clinical review"
            icon={<Users className="h-4 w-4" />}
          />
        </section>

        <section aria-label="Quick Patient Lookup" className="lg:col-span-2">
          <Card className="h-full p-5">
            <h2 className="text-sm font-semibold text-clinical-ink">Quick Patient Lookup</h2>
            <p className="mt-1 text-xs text-clinical-muted">
              Enter a numeric patient ID to jump directly to a patient profile.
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
                  placeholder="Enter patient ID"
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
            </form>
            {lookupError ? (
              <p role="alert" className="mt-2 text-xs text-clinical-danger">
                {lookupError}
              </p>
            ) : null}
          </Card>
        </section>
      </div>

      {/* Section 4 — Recently Opened Patients (Personalized per doctor) */}
      <section aria-label="Recently Opened Patients" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-clinical-ink">Recently Opened Patients</h2>
            <p className="mt-0.5 text-xs text-clinical-muted">
              Quickly resume reviewing the most recent patient records you opened.
            </p>
          </div>
          {!recentLoading && !recentError && recentPatients.length > 0 ? (
            <Badge variant="teal">{recentPatients.length} recent</Badge>
          ) : null}
        </div>

        {recentLoading ? (
          <LoadingSkeleton rows={2} />
        ) : recentError ? (
          <ErrorState
            title="Unable to load recent patients"
            message={recentError}
            onRetry={reloadRecent}
          />
        ) : recentPatients.length === 0 ? (
          <EmptyState
            title="No recently opened patients"
            description="You haven't opened any patient records yet. Select a patient from the directory to get started."
            icon={<Clock className="h-5 w-5" />}
          />
        ) : (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {recentPatients.map((patient) => (
              <Card
                key={patient.subject_id}
                className="flex flex-col justify-between gap-3 p-4 transition hover:border-clinical-accent/60"
              >
                <div className="space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-sm font-semibold text-clinical-ink">
                      Patient #{patient.subject_id}
                    </span>
                    <Badge variant="neutral">
                      {formatGenderLabel(patient.gender)} · Age {patient.anchor_age}
                    </Badge>
                  </div>

                  <div className="flex flex-wrap items-center gap-2 text-xs text-clinical-muted">
                    <span>
                      {patient.admission_count}{" "}
                      {patient.admission_count === 1 ? "admission" : "admissions"}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span>
                      {patient.icu_stay_count}{" "}
                      {patient.icu_stay_count === 1 ? "ICU stay" : "ICU stays"}
                    </span>
                  </div>
                </div>

                <div className="flex items-center justify-between gap-2 border-t border-clinical-border/70 pt-2.5">
                  <span className="inline-flex items-center gap-1 text-[11px] text-clinical-muted">
                    <Clock className="h-3 w-3 shrink-0" />
                    {formatRelativeOpenedTime(patient.last_opened_at)}
                  </span>
                  <Link
                    href={`/patients/${patient.subject_id}`}
                    onClick={() => handleRecordPatientOpen(patient.subject_id)}
                    className="inline-flex items-center gap-1 rounded-lg border border-clinical-border bg-white px-2.5 py-1 text-xs font-medium text-clinical-accent-dark transition hover:border-clinical-accent hover:bg-clinical-accent-soft"
                  >
                    Open Record
                    <ArrowRight className="h-3 w-3" />
                  </Link>
                </div>
              </Card>
            ))}
          </div>
        )}
      </section>

      {/* Section 5 — Complete Patient Directory */}
      <section aria-label="Complete Patient Directory">
        <PatientDirectoryView
          embedded
          onTotalLoaded={handleTotalLoaded}
          onPatientOpen={handleRecordPatientOpen}
        />
      </section>
    </div>
  );
}
