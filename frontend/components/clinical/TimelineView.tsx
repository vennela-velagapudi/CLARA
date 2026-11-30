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
import { cn, formatDateOnly, formatDateTime } from "@/lib/utils/format";

const PAGE_SIZE = 50;

const EVENT_STYLES: Record<
  string,
  { label: string; badgeVariant: "teal" | "warn" | "neutral" | "outline"; icon: React.ReactNode }
> = {
  admission: {
    label: "Admission",
    badgeVariant: "teal",
    icon: <Building2 className="h-4 w-4" />,
  },
  icu_stay: {
    label: "ICU Stay",
    badgeVariant: "warn",
    icon: <HeartPulse className="h-4 w-4" />,
  },
  transfer: {
    label: "Transfer",
    badgeVariant: "neutral",
    icon: <ArrowRightLeft className="h-4 w-4" />,
  },
  service_handoff: {
    label: "Service Handoff",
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
        // Deduplicate defensively by source_reference + event_time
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
      const label = ev.event_time ? formatDateOnly(ev.event_time) : "Timestamp not recorded";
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
        description="Chronological structured history across admissions, ICU stays, care-unit transfers, service handoffs, procedures, and microbiology cultures."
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
          description="No structured clinical timeline events matched the selected patient and category filter."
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
                    const detailEntries = Object.entries(ev.details).filter(
                      ([, val]) => val !== null && val !== undefined && val !== "",
                    );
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
                              <Badge variant="outline">hadm_id: {ev.hadm_id}</Badge>
                            ) : (
                              <Badge variant="neutral">hadm_id: NULL</Badge>
                            )}
                            {ev.stay_id != null ? (
                              <Badge variant="outline">stay_id: {ev.stay_id}</Badge>
                            ) : null}
                          </div>
                        </div>

                        {detailEntries.length > 0 ? (
                          <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 text-xs text-clinical-muted">
                            {detailEntries.map(([k, v]) => (
                              <span key={k}>
                                <span className="font-medium text-clinical-ink">{k}:</span>{" "}
                                {String(v)}
                              </span>
                            ))}
                          </div>
                        ) : null}

                        <div className="mt-2 text-[11px] text-clinical-muted">
                          Source:{" "}
                          <code className="rounded bg-white px-1.5 py-0.5 font-mono text-clinical-ink">
                            {ev.source_reference}
                          </code>
                        </div>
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
