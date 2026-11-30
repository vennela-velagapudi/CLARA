"use client";

import React, { useState } from "react";
import { ChevronDown, ChevronRight, Database } from "lucide-react";
import type { EvidenceItem } from "@/lib/types/api";
import { Badge, Card } from "@/components/ui/Primitives";
import { formatDateTime } from "@/lib/utils/format";

export function EvidenceList({
  evidence,
  citedReferences,
  title = "Traceable Database Evidence",
  defaultExpanded = false,
}: {
  evidence: EvidenceItem[];
  citedReferences?: string[];
  title?: string;
  defaultExpanded?: boolean;
}) {
  const [expanded, setExpanded] = useState(defaultExpanded);
  const citedSet = new Set(citedReferences ?? []);

  return (
    <Card className="overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded((prev) => !prev)}
        aria-expanded={expanded}
        className="flex w-full items-center justify-between gap-3 px-4 py-3.5 text-left transition hover:bg-clinical-subtle/60"
      >
        <div className="flex items-center gap-2.5">
          <Database className="h-4 w-4 text-clinical-accent" />
          <span className="text-sm font-semibold text-clinical-ink">{title}</span>
          <Badge variant="neutral">{evidence.length} DB record(s)</Badge>
          {citedReferences && citedReferences.length > 0 ? (
            <Badge variant="teal">{citedReferences.length} cited</Badge>
          ) : null}
        </div>
        {expanded ? (
          <ChevronDown className="h-4 w-4 text-clinical-muted" />
        ) : (
          <ChevronRight className="h-4 w-4 text-clinical-muted" />
        )}
      </button>

      {expanded ? (
        <div className="border-t border-clinical-border bg-clinical-bg/40 p-4">
          {evidence.length === 0 ? (
            <p className="text-xs text-clinical-muted">
              No underlying database records were retrieved for this response.
            </p>
          ) : (
            <div className="space-y-2.5">
              {evidence.map((item) => {
                const isCited = citedSet.has(item.source_reference);
                return (
                  <div
                    key={`${item.source_reference}-${item.event_time ?? "na"}`}
                    className="rounded-lg border border-clinical-border bg-white p-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <code className="rounded bg-clinical-subtle px-1.5 py-0.5 font-mono text-[11px] font-medium text-clinical-ink">
                          {item.source_reference}
                        </code>
                        <Badge variant="outline">{item.source_table}</Badge>
                        {isCited ? <Badge variant="teal">Cited in summary</Badge> : null}
                      </div>
                      <span className="text-[11px] text-clinical-muted">
                        {formatDateTime(item.event_time)}
                      </span>
                    </div>
                    <p className="mt-1.5 text-clinical-ink">{item.description}</p>
                    <div className="mt-2 flex flex-wrap gap-3 text-[11px] text-clinical-muted">
                      <span>subject_id: {item.subject_id}</span>
                      <span>hadm_id: {item.hadm_id ?? "NULL"}</span>
                      {item.stay_id != null ? <span>stay_id: {item.stay_id}</span> : null}
                      {item.value != null ? (
                        <span>
                          value: {item.value} {item.unit ?? ""}
                        </span>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : null}
    </Card>
  );
}
