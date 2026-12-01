"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Search, Users } from "lucide-react";
import { ApiError, listPatients } from "@/lib/api/client";
import { useOptionalAuth } from "@/lib/auth/auth-context";
import type { PaginationMeta, PatientSummaryItem } from "@/lib/types/api";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  PaginationControls,
} from "@/components/ui/Primitives";
import { formatDateOnly, formatGenderLabel } from "@/lib/utils/format";

const PAGE_SIZE = 20;

export interface PatientDirectoryViewProps {
  /** When true, renders cleanly inside the unified Dashboard without a duplicate PageHeader or technical notice. */
  embedded?: boolean;
  /** Callback invoked with the unfiltered backend patient total so the Dashboard overview stays synchronized. */
  onTotalLoaded?: (total: number) => void;
  /** Optional callback triggered when a clinician opens a patient record from the directory. */
  onPatientOpen?: (subjectId: number) => void;
}

export function PatientDirectoryView({
  embedded = false,
  onTotalLoaded,
  onPatientOpen,
}: PatientDirectoryViewProps = {}) {
  const router = useRouter();
  const auth = useOptionalAuth();
  const activeUserId = auth?.user?.user_id ?? null;
  const activeRole = auth?.user?.role ?? null;

  const [patients, setPatients] = useState<PatientSummaryItem[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>({
    total: 0,
    limit: PAGE_SIZE,
    offset: 0,
    has_more: false,
  });
  const [genderFilter, setGenderFilter] = useState<string>("");
  const [yearGroupFilter, setYearGroupFilter] = useState<string>("");
  const [searchQuery, setSearchQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [reloadToken, setReloadToken] = useState(0);

  const fetchPatients = useCallback(() => {
    setReloadToken((n) => n + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setLoading(true);
      setError(null);
      setPatients([]);
      try {
        const res = await listPatients({
          limit: PAGE_SIZE,
          offset,
          gender: genderFilter || null,
        });
        if (cancelled) return;
        setPatients(res.items);
        setPagination(res.pagination);
        if (!genderFilter && onTotalLoaded) {
          onTotalLoaded(res.pagination.total);
        }
      } catch (err) {
        if (cancelled) return;
        setError(
          err instanceof ApiError
            ? err.message
            : "Failed to load patient directory from the CLARA backend.",
        );
      } finally {
        if (!cancelled) setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [offset, genderFilter, activeUserId, reloadToken, onTotalLoaded]);

  const availableYearGroups = useMemo(() => {
    const groups = new Set<string>();
    for (const p of patients) {
      if (p.anchor_year_group) {
        groups.add(p.anchor_year_group);
      }
    }
    return Array.from(groups).sort();
  }, [patients]);

  const filteredPatients = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return patients.filter((p) => {
      if (yearGroupFilter && p.anchor_year_group !== yearGroupFilter) {
        return false;
      }
      if (!q) return true;
      return (
        String(p.subject_id).includes(q) ||
        p.anchor_year_group.toLowerCase().includes(q) ||
        p.gender.toLowerCase() === q
      );
    });
  }, [patients, searchQuery, yearGroupFilter]);

  const isExactNumericQuery = /^\d+$/.test(searchQuery.trim());

  const handleJumpToExact = () => {
    const numericId = Number(searchQuery.trim());
    if (Number.isInteger(numericId) && numericId > 0) {
      onPatientOpen?.(numericId);
      router.push(`/patients/${numericId}`);
    }
  };

  return (
    <div className={embedded ? "space-y-4" : "space-y-6"}>
      {embedded ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-clinical-ink">Patient Directory</h2>
            <p className="mt-0.5 text-xs text-clinical-muted">
              Browse your assigned patients, filter by ID, gender, or care period, and open any
              patient record for review.
            </p>
          </div>
          {!loading && !error ? (
            <Badge variant="neutral">{pagination.total} patients</Badge>
          ) : null}
        </div>
      ) : (
        <PageHeader
          title="Patient Directory"
          description="Browse assigned patients. Select any patient to view their profile, clinical timeline, lab trends, handoff summary, and clinical assistant."
        />
      )}

      {/* Filter & search controls */}
      <Card className="p-4">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-clinical-muted" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter by patient ID or care period, or enter an exact patient ID"
              aria-label="Filter patients"
              className="w-full rounded-lg border border-clinical-border bg-white py-2 pr-3 pl-9 text-sm text-clinical-ink placeholder:text-clinical-muted/70 focus:border-clinical-accent focus:outline-none"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="gender-filter" className="text-xs font-medium text-clinical-muted">
              Gender:
            </label>
            <select
              id="gender-filter"
              value={genderFilter}
              onChange={(e) => {
                setGenderFilter(e.target.value);
                setOffset(0);
              }}
              className="rounded-lg border border-clinical-border bg-white px-3 py-2 text-sm text-clinical-ink focus:border-clinical-accent focus:outline-none"
            >
              <option value="">All</option>
              <option value="F">Female</option>
              <option value="M">Male</option>
            </select>

            <label htmlFor="year-group-filter" className="text-xs font-medium text-clinical-muted">
              Care Period:
            </label>
            <select
              id="year-group-filter"
              value={yearGroupFilter}
              onChange={(e) => setYearGroupFilter(e.target.value)}
              className="rounded-lg border border-clinical-border bg-white px-3 py-2 text-sm text-clinical-ink focus:border-clinical-accent focus:outline-none"
            >
              <option value="">All</option>
              {availableYearGroups.map((group) => (
                <option key={group} value={group}>
                  {group}
                </option>
              ))}
            </select>

            {isExactNumericQuery ? (
              <button
                type="button"
                onClick={handleJumpToExact}
                className="inline-flex items-center gap-1 rounded-lg bg-clinical-accent px-3 py-2 text-xs font-medium text-white transition hover:bg-clinical-accent-dark"
              >
                Go to #{searchQuery.trim()}
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
        </div>
      </Card>

      {loading ? (
        <LoadingSkeleton rows={6} />
      ) : error ? (
        <ErrorState message={error} onRetry={fetchPatients} />
      ) : filteredPatients.length === 0 ? (
        <EmptyState
          title={
            searchQuery || yearGroupFilter
              ? "No matching patients on this page"
              : activeRole === "doctor" || activeRole === "auditor"
                ? "No assigned patients"
                : "No matching patients on this page"
          }
          description={
            searchQuery || yearGroupFilter
              ? "No records on this page match your current filter. Clear the filter, check another page, or jump directly by exact subject_id."
              : activeRole === "doctor" || activeRole === "auditor"
                ? "No patients are currently assigned to your account. Contact a CLARA administrator to request patient assignment."
                : "No patients were returned by the backend."
          }
          icon={<Users className="h-5 w-5" />}
          action={
            searchQuery || yearGroupFilter ? (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery("");
                  setYearGroupFilter("");
                }}
                className="rounded-lg border border-clinical-border bg-white px-3.5 py-1.5 text-xs font-medium text-clinical-ink hover:bg-clinical-subtle"
              >
                Clear Filter
              </button>
            ) : null
          }
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-clinical-border bg-clinical-subtle/70 text-xs font-semibold uppercase tracking-wide text-clinical-muted">
                  <th className="px-4 py-3">Patient ID</th>
                  <th className="px-4 py-3">Gender</th>
                  <th className="px-4 py-3">Age</th>
                  <th className="px-4 py-3">Care Period</th>
                  <th className="px-4 py-3">Hospital Stays</th>
                  <th className="px-4 py-3">ICU Stays</th>
                  <th className="px-4 py-3">Recorded Death Date</th>
                  <th className="px-4 py-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {filteredPatients.map((p) => (
                  <tr key={p.subject_id} className="transition hover:bg-clinical-subtle/40">
                    <td className="px-4 py-3 font-mono text-xs font-semibold text-clinical-ink">
                      {p.subject_id}
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant="neutral">{formatGenderLabel(p.gender)}</Badge>
                    </td>
                    <td className="px-4 py-3 text-clinical-ink">{p.anchor_age}</td>
                    <td className="px-4 py-3 text-xs text-clinical-muted">{p.anchor_year_group}</td>
                    <td className="px-4 py-3">
                      <Badge variant="teal">{p.admission_count}</Badge>
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant={p.icu_stay_count > 0 ? "warn" : "neutral"}>
                        {p.icu_stay_count}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-xs text-clinical-muted">
                      {p.dod ? formatDateOnly(p.dod) : "—"}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        href={`/patients/${p.subject_id}`}
                        onClick={() => onPatientOpen?.(p.subject_id)}
                        className="inline-flex items-center gap-1 rounded-lg border border-clinical-border bg-white px-3 py-1.5 text-xs font-medium text-clinical-accent-dark transition hover:border-clinical-accent hover:bg-clinical-accent-soft"
                      >
                        Review
                        <ArrowRight className="h-3.5 w-3.5" />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <PaginationControls
            total={pagination.total}
            limit={pagination.limit}
            offset={pagination.offset}
            hasMore={pagination.has_more}
            onPageChange={setOffset}
          />
        </Card>
      )}
    </div>
  );
}
