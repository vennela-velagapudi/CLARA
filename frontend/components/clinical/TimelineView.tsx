"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowRightLeft,
  Building2,
  Clock,
  HeartPulse,
  Microscope,
  Scissors,
  Stethoscope,
} from "lucide-react";
import { ApiError, getPatientTimeline } from "@/lib/api/client";
import type { PaginationMeta, TimelineEventItem } from "@/lib/types/api";
import {
  Badge,
  Card,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  PaginationControls,
} from "@/components/ui/Primitives";
import { cn, formatDateOnly, formatDateTime, formatDischargeLabel } from "@/lib/utils/format";

const PAGE_SIZE = 50;

const EVENT_STYLES: Record<
  string,
  { label: string; badgeVariant: "teal" | "warn" | "neutral" | "outline"; icon: React.ReactNode }
> = {
  admission: {
    label: "Hospital Stay",
    badgeVariant: "teal",
    icon: <Building2 className="h-4 w-4" />,
  },
  icu_stay: {
    label: "ICU Stay",
    badgeVariant: "warn",
    icon: <HeartPulse className="h-4 w-4" />,
  },
  transfer: {
    label: "Unit Transfer",
    badgeVariant: "neutral",
    icon: <ArrowRightLeft className="h-4 w-4" />,
  },
  service_handoff: {
    label: "Care Team",
    badgeVariant: "teal",
    icon: <Stethoscope className="h-4 w-4" />,
  },
  procedure: {
    label: "Procedure",
    badgeVariant: "outline",
    icon: <Scissors className="h-4 w-4" />,
  },
  microbiology: {
    label: "Microbiology",
    badgeVariant: "warn",
    icon: <Microscope className="h-4 w-4" />,
  },
};

function formatTimelineDetails(ev: TimelineEventItem): Array<{ label: string; value: string }> {
  const details = ev.details ?? {};
  const rows: Array<{ label: string; value: string }> = [];

  if (ev.event_type === "admission") {
    if (details.admission_location) {
      rows.push({
        label: "Admitted from",
        value: formatDischargeLabel(String(details.admission_location)),
      });
    }
    if (details.dischtime) {
      rows.push({ label: "Discharged", value: formatDateTime(String(details.dischtime)) });
    }
    if (details.discharge_location) {
      rows.push({
        label: "Discharged to",
        value: formatDischargeLabel(String(details.discharge_location)),
      });
    }
    if (details.hospital_expire_flag === 1) {
      rows.push({ label: "Outcome", value: "In-hospital death recorded" });
    }
    return rows;
  }

  if (ev.event_type === "icu_stay") {
    if (details.last_careunit) {
      rows.push({ label: "Final ICU unit", value: String(details.last_careunit) });
    }
    if (details.outtime) {
      rows.push({ label: "Left ICU", value: formatDateTime(String(details.outtime)) });
    }
    if (typeof details.los_days === "number") {
      rows.push({ label: "Length of stay", value: `${details.los_days.toFixed(1)} days` });
    }
    return rows;
  }

  if (ev.event_type === "transfer") {
    if (details.careunit) {
      rows.push({ label: "Care unit", value: String(details.careunit) });
    }
    if (details.outtime) {
      rows.push({ label: "Until", value: formatDateTime(String(details.outtime)) });
    }
    return rows;
  }

  if (ev.event_type === "service_handoff") {
    if (details.prev_service) {
      rows.push({ label: "Previous team", value: String(details.prev_service) });
    }
    if (details.curr_service) {
      rows.push({ label: "Current team", value: String(details.curr_service) });
    }
    return rows;
  }

  if (ev.event_type === "procedure") {
    if (details.code_system && details.code) {
      rows.push({ label: "Code", value: `${details.code_system} ${details.code}` });
    }
    return rows;
  }

  if (ev.event_type === "microbiology") {
    if (details.org_name) {
      rows.push({ label: "Organism", value: String(details.org_name) });
    }
    if (details.ab_name) {
      rows.push({ label: "Antibiotic tested", value: String(details.ab_name) });
    }
    if (details.interpretation) {
      rows.push({ label: "Result", value: String(details.interpretation) });
    }
    return rows;
  }

  for (const [k, v] of Object.entries(details)) {
    if (v !== null && v !== undefined && v !== "") {
      rows.push({ label: k.replaceAll("_", " "), value: String(v) });
    }
  }
  return rows;
}

export function TimelineView({ subjectId }: { subjectId: number }) {
  const [events, setEvents] = useState<TimelineEventItem[]>([]);
  const [pagination, setPagination] = useState<PaginationMeta>({
    total: 0,
    limit: PAGE_SIZE,
    offset: 0,
    has_more: false,
  });
  const [offset, setOffset] = useState(0);
  const [selectedType, setSelectedType] = useState<string>("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [reloadToken, setReloadToken] = useState(0);

  const loadTimeline = useCallback(() => {
    setReloadToken((n) => n + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setLoading(true);
      setError(null);
      try {
        const res = await getPatientTimeline(subjectId, { limit: PAGE_SIZE, offset });
        if (cancelled) return;
        const seen = new Set<string>();
        const unique: TimelineEventItem[] = [];
        for (const item of res.items) {
          const key = `${item.source_reference}|${item.event_time}`;
          if (!seen.has(key)) {
            seen.add(key);
            unique.push(item);
          }
        }
        setEvents(unique);
        setPagination(res.pagination);
      } catch (err) {
        if (cancelled) return;
        setError(err instanceof ApiError ? err.message : "Failed to load patient timeline.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [subjectId, offset, reloadToken]);

  const availableTypes = useMemo(() => {
    const set = new Set(events.map((e) => e.event_type));
    return ["all", ...Array.from(set).sort()];
  }, [events]);

  const filteredEvents = useMemo(() => {
    if (selectedType === "all") return events;
    return events.filter((e) => e.event_type === selectedType);
  }, [events, selectedType]);

  const groupedByDate = useMemo(() => {
    const groups: Array<{ dateLabel: string; items: TimelineEventItem[] }> = [];
    const map = new Map<string, TimelineEventItem[]>();
    for (const ev of filteredEvents) {
      const label = ev.event_time ? formatDateOnly(ev.event_time) : "Date not recorded";
      const list = map.get(label);
      if (list) {
        list.push(ev);
      } else {
        const next = [ev];
        map.set(label, next);
        groups.push({ dateLabel: label, items: next });
      }
    }
    return groups;
  }, [filteredEvents]);

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Clinical Timeline — Patient #${subjectId}`}
        description="Chronological history of hospital stays, ICU stays, unit transfers, care team changes, procedures, and microbiology cultures."
      />

      {/* Category filter bar */}
      <div className="flex flex-wrap gap-2" role="group" aria-label="Filter timeline categories">
        {availableTypes.map((typeKey) => {
          const style = EVENT_STYLES[typeKey];
          const active = selectedType === typeKey;
          return (
            <button
              key={typeKey}
              type="button"
              onClick={() => setSelectedType(typeKey)}
              className={cn(
                "rounded-full border px-3 py-1.5 text-xs font-medium transition",
                active
                  ? "border-clinical-accent bg-clinical-accent text-white"
                  : "border-clinical-border bg-white text-clinical-ink hover:bg-clinical-subtle",
              )}
            >
              {typeKey === "all" ? "All Categories" : (style?.label ?? typeKey)}
            </button>
          );
        })}
      </div>

      {loading ? (
        <LoadingSkeleton rows={5} />
      ) : error ? (
        <ErrorState message={error} onRetry={loadTimeline} />
      ) : groupedByDate.length === 0 ? (
        <EmptyState
          title="No timeline events available"
          description="No clinical events matched the selected category filter."
          icon={<Clock className="h-5 w-5" />}
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="divide-y divide-clinical-border p-5">
            {groupedByDate.map((group) => (
              <section key={group.dateLabel} className="py-4 first:pt-0 last:pb-0">
                <h2 className="mb-3 text-xs font-semibold uppercase tracking-wider text-clinical-muted">
                  {group.dateLabel}
                </h2>
                <ol className="space-y-3 border-l-2 border-clinical-border pl-4">
                  {group.items.map((ev) => {
                    const meta = EVENT_STYLES[ev.event_type] ?? {
                      label: ev.event_type,
                      badgeVariant: "neutral" as const,
                      icon: <Clock className="h-4 w-4" />,
                    };
                    const detailRows = formatTimelineDetails(ev);
                    return (
                      <li
                        key={`${ev.source_reference}-${ev.event_time}`}
                        className="rounded-xl border border-clinical-border bg-clinical-bg/40 p-3.5"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="rounded-lg bg-white p-1.5 text-clinical-accent shadow-xs">
                              {meta.icon}
                            </span>
                            <div>
                              <p className="text-sm font-semibold text-clinical-ink">{ev.title}</p>
                              <p className="text-xs text-clinical-muted">
                                {formatDateTime(ev.event_time)}
                              </p>
                            </div>
                          </div>
                          <div className="flex flex-wrap items-center gap-1.5">
                            <Badge variant={meta.badgeVariant}>{meta.label}</Badge>
                            {ev.hadm_id != null ? (
                              <Badge variant="outline">Visit #{ev.hadm_id}</Badge>
                            ) : null}
                          </div>
                        </div>

                        {detailRows.length > 0 ? (
                          <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-clinical-muted">
                            {detailRows.map((row) => (
                              <span key={`${row.label}-${row.value}`}>
                                <span className="font-medium text-clinical-ink">{row.label}:</span>{" "}
                                {row.value}
                              </span>
                            ))}
                          </div>
                        ) : null}
                      </li>
                    );
                  })}
                </ol>
              </section>
            ))}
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
