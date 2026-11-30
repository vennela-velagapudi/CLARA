"use client";

import React, { useMemo, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  ChevronRight,
  ClipboardList,
  Clock,
  LayoutDashboard,
  Menu,
  MessageSquareText,
  ShieldCheck,
  Stethoscope,
  UserRound,
  Users,
  X,
} from "lucide-react";
import { cn } from "@/lib/utils/format";

interface NavItem {
  label: string;
  href: string | null;
  icon: React.ReactNode;
  active: boolean;
  requiresPatient?: boolean;
}

function extractSubjectId(pathname: string): string | null {
  const match = pathname.match(/^\/patients\/(\d+)(?:\/|$)/);
  return match ? match[1] : null;
}

function buildBreadcrumbs(pathname: string, subjectId: string | null) {
  const crumbs: Array<{ label: string; href: string }> = [{ label: "Dashboard", href: "/dashboard" }];

  if (pathname.startsWith("/patients")) {
    crumbs.push({ label: "Patients", href: "/patients" });
  }
  if (subjectId) {
    crumbs.push({ label: `Patient ${subjectId}`, href: `/patients/${subjectId}` });
    if (pathname.endsWith("/timeline")) {
      crumbs.push({ label: "Clinical Timeline", href: `/patients/${subjectId}/timeline` });
    } else if (pathname.endsWith("/labs")) {
      crumbs.push({ label: "Lab Trends", href: `/patients/${subjectId}/labs` });
    } else if (pathname.endsWith("/handoff")) {
      crumbs.push({ label: "Handoff Summary", href: `/patients/${subjectId}/handoff` });
    } else if (pathname.endsWith("/assistant")) {
      crumbs.push({ label: "Clinical Assistant", href: `/patients/${subjectId}/assistant` });
    }
  }
  return crumbs;
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/dashboard";
  const [mobileOpen, setMobileOpen] = useState(false);

  const activeSubjectId = useMemo(() => extractSubjectId(pathname), [pathname]);
  const breadcrumbs = useMemo(
    () => buildBreadcrumbs(pathname, activeSubjectId),
    [pathname, activeSubjectId],
  );

  const primaryNav: NavItem[] = [
    {
      label: "Dashboard",
      href: "/dashboard",
      icon: <LayoutDashboard className="h-4 w-4" />,
      active: pathname === "/" || pathname === "/dashboard",
    },
    {
      label: "Patients",
      href: "/patients",
      icon: <Users className="h-4 w-4" />,
      active: pathname === "/patients",
    },
  ];

  const patientNav: NavItem[] = [
    {
      label: "Patient Profile",
      href: activeSubjectId ? `/patients/${activeSubjectId}` : null,
      icon: <UserRound className="h-4 w-4" />,
      active: Boolean(activeSubjectId && pathname === `/patients/${activeSubjectId}`),
      requiresPatient: true,
    },
    {
      label: "Clinical Timeline",
      href: activeSubjectId ? `/patients/${activeSubjectId}/timeline` : null,
      icon: <Clock className="h-4 w-4" />,
      active: Boolean(activeSubjectId && pathname === `/patients/${activeSubjectId}/timeline`),
      requiresPatient: true,
    },
    {
      label: "Lab Trends",
      href: activeSubjectId ? `/patients/${activeSubjectId}/labs` : null,
      icon: <Activity className="h-4 w-4" />,
      active: Boolean(activeSubjectId && pathname === `/patients/${activeSubjectId}/labs`),
      requiresPatient: true,
    },
    {
      label: "Handoff Summary",
      href: activeSubjectId ? `/patients/${activeSubjectId}/handoff` : null,
      icon: <ClipboardList className="h-4 w-4" />,
      active: Boolean(activeSubjectId && pathname === `/patients/${activeSubjectId}/handoff`),
      requiresPatient: true,
    },
    {
      label: "Clinical Assistant",
      href: activeSubjectId ? `/patients/${activeSubjectId}/assistant` : null,
      icon: <MessageSquareText className="h-4 w-4" />,
      active: Boolean(activeSubjectId && pathname === `/patients/${activeSubjectId}/assistant`),
      requiresPatient: true,
    },
  ];

  const renderSidebarContent = (isDrawer: boolean) => (
    <div className="flex h-full flex-col justify-between">
      <div>
        <div className="flex items-center justify-between border-b border-clinical-border px-4 py-4">
          <Link href="/dashboard" className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-clinical-accent text-white">
              <Stethoscope className="h-5 w-5" />
            </div>
            <div>
              <p className="text-sm font-semibold tracking-tight text-clinical-ink">CLARA</p>
              <p className="text-[11px] text-clinical-muted">Longitudinal Clinical Review</p>
            </div>
          </Link>
          {isDrawer ? (
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              aria-label="Close navigation menu"
              className="rounded-lg p-1.5 text-clinical-muted hover:bg-clinical-subtle lg:hidden"
            >
              <X className="h-4 w-4" />
            </button>
          ) : null}
        </div>

        <nav aria-label="Main navigation" className="space-y-6 p-3">
          <div>
            <p className="mb-2 px-2 text-[11px] font-semibold uppercase tracking-wider text-clinical-muted">
              Workspace
            </p>
            <ul className="space-y-1">
              {primaryNav.map((item) => (
                <li key={item.label}>
                  <Link
                    href={item.href ?? "/dashboard"}
                    aria-current={item.active ? "page" : undefined}
                    onClick={() => setMobileOpen(false)}
                    className={cn(
                      "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition",
                      item.active
                        ? "bg-clinical-accent-soft text-clinical-accent-dark"
                        : "text-clinical-ink hover:bg-clinical-subtle",
                    )}
                  >
                    {item.icon}
                    <span>{item.label}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>

          <div>
            <div className="mb-2 flex items-center justify-between px-2">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-clinical-muted">
                Patient Review
              </p>
              {activeSubjectId ? (
                <span className="rounded bg-clinical-accent-soft px-1.5 py-0.5 font-mono text-[10px] font-semibold text-clinical-accent-dark">
                  #{activeSubjectId}
                </span>
              ) : null}
            </div>
            {!activeSubjectId ? (
              <p className="mb-2 px-2 text-xs text-clinical-muted">
                Select a patient from the directory to open clinical views.
              </p>
            ) : null}
            <ul className="space-y-1">
              {patientNav.map((item) => (
                <li key={item.label}>
                  {item.href ? (
                    <Link
                      href={item.href}
                      aria-current={item.active ? "page" : undefined}
                      onClick={() => setMobileOpen(false)}
                      className={cn(
                        "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition",
                        item.active
                          ? "bg-clinical-accent-soft text-clinical-accent-dark"
                          : "text-clinical-ink hover:bg-clinical-subtle",
                      )}
                    >
                      {item.icon}
                      <span>{item.label}</span>
                    </Link>
                  ) : (
                    <span
                      aria-disabled="true"
                      className="flex cursor-not-allowed items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-clinical-muted/60"
                    >
                      {item.icon}
                      <span>{item.label}</span>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </nav>
      </div>

      <div className="border-t border-clinical-border p-3">
        <div className="rounded-lg bg-clinical-subtle/80 p-3 text-[11px] text-clinical-muted">
          <div className="flex items-center gap-1.5 font-semibold text-clinical-ink">
            <ShieldCheck className="h-3.5 w-3.5 text-clinical-accent" />
            <span>Local-Only Research Mode</span>
          </div>
          <p className="mt-1 leading-relaxed">
            MIMIC-IV Demo 2.2 · Local PostgreSQL &amp; Ollama · No external clinical APIs.
          </p>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-clinical-bg text-clinical-ink lg:flex">
      {/* Desktop sidebar */}
      <aside className="hidden w-64 shrink-0 border-r border-clinical-border bg-clinical-surface lg:block">
        <div className="sticky top-0 h-screen overflow-y-auto">{renderSidebarContent(false)}</div>
      </aside>

      {/* Mobile sidebar drawer */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-clinical-ink/30 backdrop-blur-[1px]"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 h-full w-68 border-r border-clinical-border bg-clinical-surface shadow-xl">
            {renderSidebarContent(true)}
          </aside>
        </div>
      ) : null}

      {/* Main area */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-clinical-border bg-clinical-surface/95 px-4 backdrop-blur sm:px-6">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="Open navigation menu"
              className="rounded-lg border border-clinical-border p-1.5 text-clinical-ink hover:bg-clinical-subtle lg:hidden"
            >
              <Menu className="h-4 w-4" />
            </button>

            <nav aria-label="Breadcrumb" className="flex min-w-0 items-center gap-1.5 text-xs">
              {breadcrumbs.map((crumb, idx) => (
                <React.Fragment key={crumb.href}>
                  {idx > 0 ? <ChevronRight className="h-3.5 w-3.5 shrink-0 text-clinical-muted" /> : null}
                  {idx === breadcrumbs.length - 1 ? (
                    <span className="truncate font-semibold text-clinical-ink">{crumb.label}</span>
                  ) : (
                    <Link
                      href={crumb.href}
                      className="truncate text-clinical-muted transition hover:text-clinical-accent"
                    >
                      {crumb.label}
                    </Link>
                  )}
                </React.Fragment>
              ))}
            </nav>
          </div>

          <div className="flex items-center gap-2 text-xs text-clinical-muted">
            {activeSubjectId ? (
              <span className="rounded-full border border-teal-200 bg-clinical-accent-soft px-2.5 py-1 font-mono text-[11px] font-medium text-clinical-accent-dark">
                subject_id: {activeSubjectId}
              </span>
            ) : (
              <span className="hidden rounded-full border border-clinical-border bg-clinical-subtle px-2.5 py-1 text-[11px] sm:inline-flex">
                MIMIC-IV Demo 2.2
              </span>
            )}
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">{children}</main>

        <footer className="border-t border-clinical-border bg-clinical-surface px-4 py-3 text-xs text-clinical-muted sm:px-6">
          <div className="mx-auto flex max-w-6xl flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <span>CLARA — Clinical Longitudinal Analysis and Retrieval Assistant (Research Demo)</span>
            <span>Structured SQL retrieval · No note/ module · Production auth not yet enabled</span>
          </div>
        </footer>
      </div>
    </div>
  );
}
