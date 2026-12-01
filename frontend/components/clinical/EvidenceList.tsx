"use client";

import React, { useState } from "react";
import { ChevronDown, ChevronRight, FileText } from "lucide-react";
import type { EvidenceItem } from "@/lib/types/api";
import { Badge, Card } from "@/components/ui/Primitives";
import { formatDateTime } from "@/lib/utils/format";

const TABLE_LABELS: Record<string, string> = {
  patients: "Patient Profile",
  admissions: "Hospital Stay",
  diagnoses_icd: "Diagnosis",
  drgcodes: "DRG Code",
  prescriptions: "Past Medication Order",
  emar: "Medication Administration",
  pharmacy: "Pharmacy Order",
  labevents: "Lab Result",
  procedures_icd: "Procedure",
  icu_procedureevents: "ICU Procedure",
  icustays: "ICU Stay",
  transfers: "Unit Transfer",
  services: "Care Team",
  microbiologyevents: "Microbiology",
  omr: "Outpatient Measurement",
};

function formatSourceCategory(table: string): string {
  return TABLE_LABELS[table] ?? table.replaceAll("_", " ");
}

export function EvidenceList({
  evidence,
  citedReferences,
  title = "Supporting Evidence",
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
        <div className="flex flex-wrap items-center gap-2">
          <FileText className="h-4 w-4 text-clinical-accent" />
          <span className="text-sm font-semibold text-clinical-ink">{title}</span>
          <Badge variant="neutral">
            {evidence.length} {evidence.length === 1 ? "record" : "records"}
          </Badge>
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
              No supporting records were linked to this response.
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
                        <Badge variant="outline">{formatSourceCategory(item.source_table)}</Badge>
                        {isCited ? <Badge variant="teal">Cited</Badge> : null}
                        <code className="rounded bg-clinical-subtle px-1.5 py-0.5 font-mono text-[10px] text-clinical-muted">
                          {item.source_reference}
                        </code>
                      </div>
                      {item.event_time ? (
                        <span className="text-[11px] text-clinical-muted">
                          {formatDateTime(item.event_time)}
                        </span>
                      ) : null}
                    </div>
                    <p className="mt-1.5 leading-relaxed text-clinical-ink">{item.description}</p>
                    {item.value != null ? (
                      <div className="mt-1.5 text-[11px] text-clinical-muted">
                        Recorded value:{" "}
                        <span className="font-medium text-clinical-ink">
                          {item.value} {item.unit ?? ""}
                        </span>
                      </div>
                    ) : null}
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
