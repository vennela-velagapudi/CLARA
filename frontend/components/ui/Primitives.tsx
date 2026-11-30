"use client";

import React from "react";
import { AlertCircle, ChevronLeft, ChevronRight, Info, RefreshCw } from "lucide-react";
import { cn } from "@/lib/utils/format";

export function Card({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "rounded-xl border border-clinical-border bg-clinical-surface shadow-[0_1px_2px_rgba(19,34,32,0.04)]",
        className,
      )}
    >
      {children}
    </div>
  );
}

type BadgeVariant = "neutral" | "teal" | "warn" | "danger" | "outline";

const BADGE_CLASSES: Record<BadgeVariant, string> = {
  neutral: "bg-clinical-subtle text-clinical-muted border-clinical-border",
  teal: "bg-clinical-accent-soft text-clinical-accent-dark border-teal-200",
  warn: "bg-clinical-warn-soft text-clinical-warn border-amber-200",
  danger: "bg-clinical-danger-soft text-clinical-danger border-red-200",
  outline: "bg-white text-clinical-ink border-clinical-border",
};

export function Badge({
  children,
  variant = "neutral",
  className,
}: {
  children: React.ReactNode;
  variant?: BadgeVariant;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium",
        BADGE_CLASSES[variant],
        className,
      )}
    >
      {children}
    </span>
  );
}

export function PageHeader({
  title,
  description,
  actions,
}: {
  title: string;
  description?: string;
  actions?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-clinical-ink">{title}</h1>
        {description ? (
          <p className="mt-1 max-w-3xl text-sm text-clinical-muted">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function StatCard({
  label,
  value,
  sublabel,
  icon,
}: {
  label: string;
  value: string | number;
  sublabel?: string;
  icon?: React.ReactNode;
}) {
  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-xs font-medium uppercase tracking-wide text-clinical-muted">
            {label}
          </p>
          <p className="mt-1.5 text-2xl font-semibold text-clinical-ink">{value}</p>
          {sublabel ? <p className="mt-1 text-xs text-clinical-muted">{sublabel}</p> : null}
        </div>
        {icon ? (
          <div className="rounded-lg bg-clinical-accent-soft p-2 text-clinical-accent">
            {icon}
          </div>
        ) : null}
      </div>
    </Card>
  );
}

export function LoadingSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-3" role="status" aria-label="Loading clinical data">
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          className="h-14 animate-pulse rounded-xl border border-clinical-border bg-clinical-subtle/70"
        />
      ))}
    </div>
  );
}

export function ErrorState({
  title = "Unable to load clinical data",
  message,
  onRetry,
}: {
  title?: string;
  message: string;
  onRetry?: () => void;
}) {
  return (
    <Card className="border-red-200 bg-red-50/60 p-5" >
      <div className="flex items-start gap-3" role="alert">
        <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-clinical-danger" />
        <div className="flex-1">
          <h2 className="text-sm font-semibold text-clinical-danger">{title}</h2>
          <p className="mt-1 text-sm text-red-900/80">{message}</p>
          {onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className="mt-3 inline-flex items-center gap-1.5 rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-medium text-clinical-danger transition hover:bg-red-50"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Retry
            </button>
          ) : null}
        </div>
      </div>
    </Card>
  );
}

export function EmptyState({
  title,
  description,
  icon,
  action,
}: {
  title: string;
  description: string;
  icon?: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <Card className="p-8 text-center">
      {icon ? (
        <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-clinical-subtle text-clinical-muted">
          {icon}
        </div>
      ) : null}
      <h3 className="text-sm font-semibold text-clinical-ink">{title}</h3>
      <p className="mx-auto mt-1 max-w-md text-sm text-clinical-muted">{description}</p>
      {action ? <div className="mt-4">{action}</div> : null}
    </Card>
  );
}

export function DatasetLimitationsNotice({ compact = false }: { compact?: boolean }) {
  return (
    <div className="flex items-start gap-2.5 rounded-xl border border-clinical-border bg-clinical-subtle/80 px-4 py-3 text-xs text-clinical-muted">
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-clinical-accent" />
      <p className="leading-relaxed">
        <span className="font-semibold text-clinical-ink">MIMIC-IV Demo 2.2 Scope:</span>{" "}
        {compact
          ? "100 de-identified demo patients across 22 structured SQL tables. No clinical notes module (discharge summaries/radiology reports) and no pgvector semantic search are enabled."
          : "This research interface uses the local MIMIC-IV Clinical Database Demo 2.2 (100 patients, 22 structured SQL tables, shifted dates). No note/ module exists (no discharge summaries, progress notes, or radiology reports), pgvector semantic search is not active, and all AI synthesis runs strictly locally through Ollama."}
      </p>
    </div>
  );
}

export function PaginationControls({
  total,
  limit,
  offset,
  hasMore,
  onPageChange,
}: {
  total: number;
  limit: number;
  offset: number;
  hasMore: boolean;
  onPageChange: (nextOffset: number) => void;
}) {
  const start = total === 0 ? 0 : offset + 1;
  const end = Math.min(offset + limit, total);
  const canPrev = offset > 0;

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-clinical-border px-4 py-3 text-xs text-clinical-muted">
      <span>
        Showing <strong className="text-clinical-ink">{start}</strong>–
        <strong className="text-clinical-ink">{end}</strong> of{" "}
        <strong className="text-clinical-ink">{total.toLocaleString()}</strong>
      </span>
      <div className="flex items-center gap-2">
        <button
          type="button"
          disabled={!canPrev}
          onClick={() => onPageChange(Math.max(0, offset - limit))}
          className="inline-flex items-center gap-1 rounded-lg border border-clinical-border bg-white px-2.5 py-1.5 font-medium text-clinical-ink transition hover:bg-clinical-subtle disabled:cursor-not-allowed disabled:opacity-45"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          Previous
        </button>
        <button
          type="button"
          disabled={!hasMore}
          onClick={() => onPageChange(offset + limit)}
          className="inline-flex items-center gap-1 rounded-lg border border-clinical-border bg-white px-2.5 py-1.5 font-medium text-clinical-ink transition hover:bg-clinical-subtle disabled:cursor-not-allowed disabled:opacity-45"
        >
          Next
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
