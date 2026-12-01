"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  Clock,
  FlaskConical,
  Search,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import {
  ApiError,
  getLabHistory,
  getLabTestTrend,
  getPatientAdmissions,
  getRecentLabs,
  listLabTrends,
} from "@/lib/api/client";
import type {
  AdmissionItem,
  LabCatalogItem,
  LabEventItem,
  LabRecentItem,
  LabTestTrendResponse,
  PaginationMeta,
} from "@/lib/types/api";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  PaginationControls,
  StatCard,
} from "@/components/ui/Primitives";
import { LabTrendChart } from "@/components/charts/LabTrendChart";
import {
  cn,
  formatAdmissionTypeLabel,
  formatDateTime,
  formatDerivedRangeLabel,
  formatReferenceRange,
} from "@/lib/utils/format";

type LabTab = "trends" | "recent" | "history";

function toIsoBoundary(dateStr: string, endOfDay: boolean): string | undefined {
  if (!dateStr) return undefined;
  return `${dateStr}T${endOfDay ? "23:59:59" : "00:00:00"}`;
}

function rangeStatusBadgeVariant(status: string): "teal" | "warn" | "neutral" {
  if (status === "within_source_ref_range") return "teal";
  if (status === "above_source_ref_range" || status === "below_source_ref_range") return "warn";
  return "neutral";
}

export function LabTrendsView({ subjectId }: { subjectId: number }) {
  const [activeTab, setActiveTab] = useState<LabTab>("trends");
  const [admissions, setAdmissions] = useState<AdmissionItem[]>([]);
  const [selectedHadmId, setSelectedHadmId] = useState<string>("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");

  // Catalog state
  const [catalog, setCatalog] = useState<LabCatalogItem[]>([]);
  const [catalogSearch, setCatalogSearch] = useState("");
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [selectedItemId, setSelectedItemId] = useState<number | null>(null);

  // Selected trend state
  const [trend, setTrend] = useState<LabTestTrendResponse | null>(null);
  const [trendOffset, setTrendOffset] = useState(0);
  const [trendLoading, setTrendLoading] = useState(false);
  const [trendError, setTrendError] = useState<string | null>(null);

  // Recent labs state
  const [recentLabs, setRecentLabs] = useState<LabRecentItem[]>([]);
  const [recentPagination, setRecentPagination] = useState<PaginationMeta | null>(null);
  const [recentOffset, setRecentOffset] = useState(0);
  const [recentLoading, setRecentLoading] = useState(false);
  const [recentError, setRecentError] = useState<string | null>(null);

  // Full history state
  const [historyLabs, setHistoryLabs] = useState<LabEventItem[]>([]);
  const [historyPagination, setHistoryPagination] = useState<PaginationMeta | null>(null);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [abnormalOnly, setAbnormalOnly] = useState(false);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const hadmFilter = selectedHadmId ? Number(selectedHadmId) : undefined;
  const startIso = toIsoBoundary(startDate, false);
  const endIso = toIsoBoundary(endDate, true);

  useEffect(() => {
    getPatientAdmissions(subjectId, { limit: 100, offset: 0 })
      .then((res) => setAdmissions(res.items))
      .catch(() => setAdmissions([]));
  }, [subjectId]);

  const [catalogToken, setCatalogToken] = useState(0);
  const [trendToken, setTrendToken] = useState(0);
  const [recentToken, setRecentToken] = useState(0);
  const [historyToken, setHistoryToken] = useState(0);

  const loadCatalog = useCallback(() => setCatalogToken((n) => n + 1), []);
  const loadSelectedTrend = useCallback(() => setTrendToken((n) => n + 1), []);
  const loadRecent = useCallback(() => setRecentToken((n) => n + 1), []);
  const loadHistory = useCallback(() => setHistoryToken((n) => n + 1), []);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setCatalogLoading(true);
      setCatalogError(null);
      try {
        const res = await listLabTrends(subjectId, {
          hadm_id: hadmFilter,
          start_time: startIso,
          end_time: endIso,
          limit: 200,
          offset: 0,
        });
        if (cancelled) return;
        setCatalog(res.items);
        setSelectedItemId((prev) => {
          if (prev && res.items.some((item) => item.itemid === prev)) return prev;
          const firstNumeric = res.items.find((item) => item.numeric_count > 0);
          return firstNumeric?.itemid ?? res.items[0]?.itemid ?? null;
        });
      } catch (err) {
        if (cancelled) return;
        setCatalogError(
          err instanceof ApiError ? err.message : "Failed to load patient laboratory catalog.",
        );
      } finally {
        if (!cancelled) setCatalogLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [subjectId, hadmFilter, startIso, endIso, catalogToken]);

  useEffect(() => {
    if (activeTab !== "trends") return;
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      if (!selectedItemId) {
        setTrend(null);
        return;
      }
      setTrendLoading(true);
      setTrendError(null);
      try {
        const res = await getLabTestTrend(subjectId, selectedItemId, {
          hadm_id: hadmFilter,
          start_time: startIso,
          end_time: endIso,
          limit: 150,
          offset: trendOffset,
        });
        if (cancelled) return;
        setTrend(res);
      } catch (err) {
        if (cancelled) return;
        setTrendError(
          err instanceof ApiError ? err.message : "Failed to load laboratory trend series.",
        );
      } finally {
        if (!cancelled) setTrendLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [activeTab, subjectId, selectedItemId, hadmFilter, startIso, endIso, trendOffset, trendToken]);

  useEffect(() => {
    if (activeTab !== "recent") return;
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setRecentLoading(true);
      setRecentError(null);
      try {
        const res = await getRecentLabs(subjectId, {
          hadm_id: hadmFilter,
          limit: 40,
          offset: recentOffset,
        });
        if (cancelled) return;
        setRecentLabs(res.items);
        setRecentPagination(res.pagination);
      } catch (err) {
        if (cancelled) return;
        setRecentError(
          err instanceof ApiError ? err.message : "Failed to load recent lab results.",
        );
      } finally {
        if (!cancelled) setRecentLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [activeTab, subjectId, hadmFilter, recentOffset, recentToken]);

  useEffect(() => {
    if (activeTab !== "history") return;
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setHistoryLoading(true);
      setHistoryError(null);
      try {
        const res = await getLabHistory(subjectId, {
          hadm_id: hadmFilter,
          start_time: startIso,
          end_time: endIso,
          abnormal_only: abnormalOnly,
          ascending: false,
          limit: 40,
          offset: historyOffset,
        });
        if (cancelled) return;
        setHistoryLabs(res.items);
        setHistoryPagination(res.pagination);
      } catch (err) {
        if (cancelled) return;
        setHistoryError(err instanceof ApiError ? err.message : "Failed to load lab history.");
      } finally {
        if (!cancelled) setHistoryLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [activeTab, subjectId, hadmFilter, startIso, endIso, abnormalOnly, historyOffset, historyToken]);

  const filteredCatalog = useMemo(() => {
    const q = catalogSearch.trim().toLowerCase();
    if (!q) return catalog;
    return catalog.filter(
      (item) =>
        (item.label ?? "").toLowerCase().includes(q) ||
        String(item.itemid).includes(q) ||
        item.fluid.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q),
    );
  }, [catalog, catalogSearch]);

  function handleInspectFromRecent(itemid: number) {
    setSelectedItemId(itemid);
    setTrendOffset(0);
    setActiveTab("trends");
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Laboratory Trends — Patient #${subjectId}`}
        description="Chronological laboratory results with reference ranges, abnormal flags, and trend charts."
        actions={
          <Link
            href={`/patients/${subjectId}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-3 py-2 text-xs font-medium text-clinical-ink transition hover:bg-clinical-subtle"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Patient Profile
          </Link>
        }
      />

      {/* Tabs + Shared Filters */}
      <Card className="p-4">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Lab views">
            {(
              [
                { id: "trends", label: "Trend Analysis" },
                { id: "recent", label: "Recent Results" },
                { id: "history", label: "Full Lab History" },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={activeTab === tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={cn(
                  "rounded-lg px-3.5 py-2 text-xs font-medium transition",
                  activeTab === tab.id
                    ? "bg-clinical-accent text-white"
                    : "border border-clinical-border bg-white text-clinical-muted hover:bg-clinical-subtle hover:text-clinical-ink",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Filter labs by admission"
              value={selectedHadmId}
              onChange={(e) => {
                setSelectedHadmId(e.target.value);
                setTrendOffset(0);
                setRecentOffset(0);
                setHistoryOffset(0);
              }}
              className="rounded-lg border border-clinical-border bg-white px-3 py-2 text-xs text-clinical-ink focus:border-clinical-accent focus:outline-none"
            >
              <option value="">All Hospital Visits</option>
              {admissions.map((adm) => (
                <option key={adm.hadm_id} value={String(adm.hadm_id)}>
                  Visit #{adm.hadm_id} ({formatAdmissionTypeLabel(adm.admission_type)})
                </option>
              ))}
            </select>

            {activeTab !== "recent" ? (
              <>
                <input
                  type="date"
                  aria-label="Start date"
                  value={startDate}
                  onChange={(e) => {
                    setStartDate(e.target.value);
                    setTrendOffset(0);
                    setHistoryOffset(0);
                  }}
                  className="rounded-lg border border-clinical-border bg-white px-2.5 py-1.5 text-xs text-clinical-ink focus:border-clinical-accent focus:outline-none"
                />
                <span className="text-xs text-clinical-muted">to</span>
                <input
                  type="date"
                  aria-label="End date"
                  value={endDate}
                  onChange={(e) => {
                    setEndDate(e.target.value);
                    setTrendOffset(0);
                    setHistoryOffset(0);
                  }}
                  className="rounded-lg border border-clinical-border bg-white px-2.5 py-1.5 text-xs text-clinical-ink focus:border-clinical-accent focus:outline-none"
                />
                {startDate || endDate ? (
                  <button
                    type="button"
                    onClick={() => {
                      setStartDate("");
                      setEndDate("");
                      setTrendOffset(0);
                      setHistoryOffset(0);
                    }}
                    className="rounded-lg border border-clinical-border px-2.5 py-1.5 text-xs text-clinical-muted hover:bg-clinical-subtle"
                  >
                    Clear dates
                  </button>
                ) : null}
              </>
            ) : null}
          </div>
        </div>
      </Card>

      {/* TAB 1: TREND ANALYSIS */}
      {activeTab === "trends" ? (
        <div className="grid gap-6 lg:grid-cols-12">
          {/* Lab Catalog Selector */}
          <Card className="flex max-h-[680px] flex-col overflow-hidden lg:col-span-4">
            <div className="border-b border-clinical-border p-3.5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-clinical-ink">Available Lab Tests</h2>
                <Badge variant="neutral">{catalog.length}</Badge>
              </div>
              <div className="relative mt-2.5">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-clinical-muted" />
                <input
                  type="search"
                  value={catalogSearch}
                  onChange={(e) => setCatalogSearch(e.target.value)}
                  placeholder="Search lab test or specimen..."
                  aria-label="Search laboratory tests"
                  className="w-full rounded-lg border border-clinical-border bg-clinical-bg/40 py-1.5 pl-8 pr-3 text-xs text-clinical-ink focus:border-clinical-accent focus:bg-white focus:outline-none"
                />
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-2">
              {catalogLoading ? (
                <div className="p-2">
                  <LoadingSkeleton rows={5} />
                </div>
              ) : catalogError ? (
                <div className="p-2">
                  <ErrorState message={catalogError} onRetry={() => void loadCatalog()} />
                </div>
              ) : filteredCatalog.length === 0 ? (
                <p className="p-4 text-center text-xs text-clinical-muted">
                  No laboratory tests match the current filter.
                </p>
              ) : (
                <ul className="space-y-1">
                  {filteredCatalog.map((item) => {
                    const active = item.itemid === selectedItemId;
                    return (
                      <li key={item.itemid}>
                        <button
                          type="button"
                          onClick={() => {
                            setSelectedItemId(item.itemid);
                            setTrendOffset(0);
                          }}
                          className={cn(
                            "w-full rounded-lg border px-3 py-2.5 text-left transition",
                            active
                              ? "border-teal-300 bg-clinical-accent-soft text-clinical-accent-dark"
                              : "border-transparent hover:border-clinical-border hover:bg-clinical-subtle/60",
                          )}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <span className="text-xs font-semibold text-clinical-ink">
                              {item.label ?? `Item ${item.itemid}`}
                            </span>
                            <span className="shrink-0 font-mono text-[11px] text-clinical-muted">
                              #{item.itemid}
                            </span>
                          </div>
                          <div className="mt-1 flex flex-wrap items-center justify-between gap-1 text-[11px] text-clinical-muted">
                            <span>
                              {item.fluid} • {item.measurement_count} result(s)
                            </span>
                            {item.source_abnormal_count > 0 ? (
                              <span className="font-medium text-clinical-warn">
                                {item.source_abnormal_count} flagged abnormal
                              </span>
                            ) : null}
                          </div>
                          {item.latest_value != null || item.latest_valuenum != null ? (
                            <p className="mt-1 text-[11px] text-clinical-ink">
                              Latest:{" "}
                              {item.latest_valuenum != null
                                ? `${item.latest_valuenum} ${item.latest_unit ?? ""}`.trim()
                                : item.latest_value === "___"
                                  ? "Value not recorded"
                                  : `${item.latest_value ?? ""} ${item.latest_unit ?? ""}`.trim()}
                            </p>
                          ) : null}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </Card>

          {/* Trend Chart & Chronological Table */}
          <div className="space-y-4 lg:col-span-8">
            {trendLoading ? (
              <LoadingSkeleton rows={5} />
            ) : trendError ? (
              <ErrorState message={trendError} onRetry={() => void loadSelectedTrend()} />
            ) : !trend ? (
              <EmptyState
                icon={<FlaskConical className="h-5 w-5" />}
                title="Select a laboratory test"
                description="Choose a test from the patient's recorded laboratory catalog to inspect its longitudinal trend and chronological measurements."
              />
            ) : (
              <>
                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                  <StatCard
                    label="Measurements"
                    value={trend.total_measurements}
                    sublabel={`${trend.numeric_measurements} numeric • ${trend.missing_numeric_count} missing`}
                    icon={<FlaskConical className="h-4 w-4" />}
                  />
                  <StatCard
                    label="Flagged Abnormal"
                    value={trend.source_abnormal_count}
                    sublabel="Marked abnormal in lab report"
                    icon={<AlertTriangle className="h-4 w-4" />}
                  />
                  <StatCard
                    label="Overall Change"
                    value={
                      trend.derived_absolute_delta !== null
                        ? `${trend.derived_absolute_delta > 0 ? "+" : ""}${trend.derived_absolute_delta}`
                        : "Not calculated"
                    }
                    sublabel={
                      trend.derived_trend_direction === "increased"
                        ? "Increased over time"
                        : trend.derived_trend_direction === "decreased"
                          ? "Decreased over time"
                          : trend.derived_trend_direction === "unchanged"
                            ? "Unchanged"
                            : "Not enough numeric points"
                    }
                    icon={
                      trend.derived_trend_direction === "decreased" ? (
                        <TrendingDown className="h-4 w-4" />
                      ) : trend.derived_trend_direction === "increased" ? (
                        <TrendingUp className="h-4 w-4" />
                      ) : (
                        <Activity className="h-4 w-4" />
                      )
                    }
                  />
                  <StatCard
                    label="Units"
                    value={
                      trend.unit_consistency === "consistent"
                        ? "Consistent"
                        : trend.unit_consistency === "mixed_units"
                          ? "Mixed units"
                          : "Not recorded"
                    }
                    sublabel={
                      trend.units_observed.length > 0
                        ? trend.units_observed.join(", ")
                        : "No units recorded"
                    }
                    icon={<Clock className="h-4 w-4" />}
                  />
                </div>

                <LabTrendChart trend={trend} />

                {trend.missing_data_notes.length > 0 ? (
                  <Card className="border-amber-200 bg-clinical-warn-soft/40 p-4">
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-clinical-warn">
                      Data Quality & Missingness Notes
                    </h3>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-amber-950/85">
                      {trend.missing_data_notes.map((note, idx) => (
                        <li key={idx}>{note}</li>
                      ))}
                    </ul>
                  </Card>
                ) : null}

                <Card className="overflow-hidden">
                  <div className="border-b border-clinical-border px-4 py-3">
                    <h3 className="text-sm font-semibold text-clinical-ink">
                      Chronological Results ({trend.label ?? `Lab Test #${trend.itemid}`})
                    </h3>
                    <p className="text-xs text-clinical-muted">
                      Shows lab report abnormal flags alongside reference range checks.
                    </p>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full min-w-[720px] border-collapse text-left text-xs">
                      <thead>
                        <tr className="border-b border-clinical-border bg-clinical-subtle/70 text-[11px] uppercase tracking-wide text-clinical-muted">
                          <th className="px-3.5 py-2.5">Date &amp; Time</th>
                          <th className="px-3.5 py-2.5">Result</th>
                          <th className="px-3.5 py-2.5">Reference Range</th>
                          <th className="px-3.5 py-2.5">Lab Flag</th>
                          <th className="px-3.5 py-2.5">Range Status</th>
                          <th className="px-3.5 py-2.5">Hospital Visit</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-clinical-border">
                        {trend.points.map((pt) => (
                          <tr key={pt.labevent_id} className="hover:bg-clinical-bg/60">
                            <td className="px-3.5 py-2.5 whitespace-nowrap text-clinical-ink">
                              <div>{formatDateTime(pt.charttime)}</div>
                              {pt.has_duplicate_charttime ? (
                                <Badge variant="warn" className="mt-1">
                                  Same timestamp
                                </Badge>
                              ) : null}
                            </td>
                            <td className="px-3.5 py-2.5 font-medium text-clinical-ink">
                              {pt.valuenum !== null ? (
                                <span>
                                  {pt.valuenum} {pt.valueuom ?? ""}
                                </span>
                              ) : (
                                <span className="text-clinical-muted">
                                  {pt.value && pt.value !== "___"
                                    ? `${pt.value} (non-numeric)`
                                    : "Value not recorded"}
                                </span>
                              )}
                            </td>
                            <td className="px-3.5 py-2.5 text-clinical-muted">
                              {formatReferenceRange(
                                pt.ref_range_lower,
                                pt.ref_range_upper,
                                pt.valueuom,
                              )}
                            </td>
                            <td className="px-3.5 py-2.5">
                              {pt.source_abnormal_flag ? (
                                <Badge variant="danger">{pt.source_abnormal_flag}</Badge>
                              ) : (
                                <span className="text-clinical-muted">Normal</span>
                              )}
                            </td>
                            <td className="px-3.5 py-2.5">
                              <Badge variant={rangeStatusBadgeVariant(pt.derived_range_status)}>
                                {formatDerivedRangeLabel(pt.derived_range_status)}
                              </Badge>
                            </td>
                            <td className="px-3.5 py-2.5 text-clinical-muted">
                              {pt.hadm_id != null ? `Visit #${pt.hadm_id}` : "Outpatient / unlinked"}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <PaginationControls
                    total={trend.pagination.total}
                    limit={trend.pagination.limit}
                    offset={trend.pagination.offset}
                    hasMore={trend.pagination.has_more}
                    onPageChange={setTrendOffset}
                  />
                </Card>
              </>
            )}
          </div>
        </div>
      ) : null}

      {/* TAB 2: RECENT RESULTS */}
      {activeTab === "recent" ? (
        <Card className="overflow-hidden">
          {recentLoading ? (
            <div className="p-4">
              <LoadingSkeleton rows={5} />
            </div>
          ) : recentError ? (
            <div className="p-4">
              <ErrorState message={recentError} onRetry={() => void loadRecent()} />
            </div>
          ) : recentLabs.length === 0 ? (
            <div className="p-4">
              <EmptyState
                title="No recent laboratory results"
                description="No lab results were found for the current patient and visit filter."
              />
            </div>
          ) : (
            <>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[740px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-clinical-border bg-clinical-subtle/70 text-[11px] uppercase tracking-wide text-clinical-muted">
                      <th className="px-4 py-2.5">Test</th>
                      <th className="px-4 py-2.5">Latest Value</th>
                      <th className="px-4 py-2.5">Reference Range</th>
                      <th className="px-4 py-2.5">Status</th>
                      <th className="px-4 py-2.5">Date &amp; Time</th>
                      <th className="px-4 py-2.5 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-clinical-border">
                    {recentLabs.map((item) => (
                      <tr key={item.labevent_id} className="hover:bg-clinical-bg/60">
                        <td className="px-4 py-3">
                          <div className="font-semibold text-clinical-ink">
                            {item.label ?? `Lab Test #${item.itemid}`}
                          </div>
                          <div className="text-[11px] text-clinical-muted">
                            {item.fluid} • {item.category}
                          </div>
                        </td>
                        <td className="px-4 py-3 font-medium text-clinical-ink">
                          {item.valuenum !== null
                            ? `${item.valuenum} ${item.valueuom ?? ""}`
                            : item.value && item.value !== "___"
                              ? `${item.value} (non-numeric)`
                              : "Value not recorded"}
                        </td>
                        <td className="px-4 py-3 text-clinical-muted">
                          {formatReferenceRange(
                            item.ref_range_lower,
                            item.ref_range_upper,
                            item.valueuom,
                          )}
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex flex-wrap gap-1.5">
                            {item.source_abnormal_flag ? (
                              <Badge variant="danger">Flagged {item.source_abnormal_flag}</Badge>
                            ) : null}
                            <Badge variant={rangeStatusBadgeVariant(item.derived_range_status)}>
                              {formatDerivedRangeLabel(item.derived_range_status)}
                            </Badge>
                          </div>
                        </td>
                        <td className="px-4 py-3 whitespace-nowrap text-clinical-muted">
                          {formatDateTime(item.charttime)}
                        </td>
                        <td className="px-4 py-3 text-right">
                          <button
                            type="button"
                            onClick={() => handleInspectFromRecent(item.itemid)}
                            className="rounded-lg border border-clinical-border bg-white px-2.5 py-1.5 text-xs font-medium text-clinical-accent-dark transition hover:bg-clinical-accent-soft"
                          >
                            View Trend
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {recentPagination ? (
                <PaginationControls
                  total={recentPagination.total}
                  limit={recentPagination.limit}
                  offset={recentPagination.offset}
                  hasMore={recentPagination.has_more}
                  onPageChange={setRecentOffset}
                />
              ) : null}
            </>
          )}
        </Card>
      ) : null}

      {/* TAB 3: FULL LAB HISTORY */}
      {activeTab === "history" ? (
        <Card className="overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-clinical-border px-4 py-3">
            <h2 className="text-sm font-semibold text-clinical-ink">
              Full Lab History
            </h2>
            <label className="inline-flex items-center gap-2 text-xs text-clinical-ink">
              <input
                type="checkbox"
                checked={abnormalOnly}
                onChange={(e) => {
                  setAbnormalOnly(e.target.checked);
                  setHistoryOffset(0);
                }}
                className="h-3.5 w-3.5 rounded border-clinical-border accent-clinical-accent"
              />
              Abnormal results only
            </label>
          </div>

          {historyLoading ? (
            <div className="p-4">
              <LoadingSkeleton rows={5} />
            </div>
          ) : historyError ? (
            <div className="p-4">
              <ErrorState message={historyError} onRetry={() => void loadHistory()} />
            </div>
          ) : historyLabs.length === 0 ? (
            <div className="p-4">
              <EmptyState
                title="No laboratory records match these filters"
                description="Try clearing the date range, admission scope, or abnormal-only filter."
              />
            </div>
          ) : (
            <>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[740px] border-collapse text-left text-xs">
                  <thead>
                    <tr className="border-b border-clinical-border bg-clinical-subtle/70 text-[11px] uppercase tracking-wide text-clinical-muted">
                      <th className="px-4 py-2.5">Date &amp; Time</th>
                      <th className="px-4 py-2.5">Test</th>
                      <th className="px-4 py-2.5">Value</th>
                      <th className="px-4 py-2.5">Reference Range</th>
                      <th className="px-4 py-2.5">Lab Flag</th>
                      <th className="px-4 py-2.5">Hospital Visit</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-clinical-border">
                    {historyLabs.map((ev) => (
                      <tr key={ev.labevent_id} className="hover:bg-clinical-bg/60">
                        <td className="px-4 py-2.5 whitespace-nowrap text-clinical-ink">
                          {formatDateTime(ev.charttime)}
                        </td>
                        <td className="px-4 py-2.5">
                          <div className="font-medium text-clinical-ink">
                            {ev.label ?? `Lab Test #${ev.itemid}`}
                          </div>
                          <div className="text-[11px] text-clinical-muted">{ev.fluid}</div>
                        </td>
                        <td className="px-4 py-2.5 font-medium text-clinical-ink">
                          {ev.valuenum !== null
                            ? `${ev.valuenum} ${ev.valueuom ?? ""}`
                            : ev.value && ev.value !== "___"
                              ? ev.value
                              : "Value not recorded"}
                        </td>
                        <td className="px-4 py-2.5 text-clinical-muted">
                          {formatReferenceRange(
                            ev.ref_range_lower,
                            ev.ref_range_upper,
                            ev.valueuom,
                          )}
                        </td>
                        <td className="px-4 py-2.5">
                          {ev.flag ? (
                            <Badge variant="danger">{ev.flag}</Badge>
                          ) : (
                            <span className="text-clinical-muted">Normal</span>
                          )}
                        </td>
                        <td className="px-4 py-2.5 text-clinical-muted">
                          {ev.hadm_id != null ? `Visit #${ev.hadm_id}` : "Outpatient / unlinked"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {historyPagination ? (
                <PaginationControls
                  total={historyPagination.total}
                  limit={historyPagination.limit}
                  offset={historyPagination.offset}
                  hasMore={historyPagination.has_more}
                  onPageChange={setHistoryOffset}
                />
              ) : null}
            </>
          )}
        </Card>
      ) : null}
    </div>
  );
}
