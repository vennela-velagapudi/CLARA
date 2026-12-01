"use client";

import React, { Suspense, useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import {
  Activity,
  ChevronRight,
  ClipboardList,
  Clock,
  Cpu,
  Database,
  FlaskConical,
  HeartPulse,
  LayoutDashboard,
  Link2,
  LogOut,
  Menu,
  MessageSquareText,
  Shield,
  Stethoscope,
  UserCog,
  UserRound,
  Users,
  X,
} from "lucide-react";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import {
  ADMIN_SECTIONS,
  getAdminSectionMeta,
  parseAdminSection,
  type AdminSectionKey,
} from "@/lib/admin/sections";
import { useOptionalAuth } from "@/lib/auth/auth-context";
import type { UserRole } from "@/lib/auth/types";
import { cn } from "@/lib/utils/format";

interface NavItem {
  label: string;
  href: string | null;
  icon: React.ReactNode;
  active: boolean;
  requiresPatient?: boolean;
}

function getAdminSectionIcon(key: AdminSectionKey): React.ReactNode {
  switch (key) {
    case "overview":
      return <LayoutDashboard className="h-4 w-4" />;
    case "users":
      return <UserCog className="h-4 w-4" />;
    case "patients":
      return <Users className="h-4 w-4" />;
    case "assignments":
      return <Link2 className="h-4 w-4" />;
    case "health":
      return <HeartPulse className="h-4 w-4" />;
    case "ai-retrieval":
      return <Cpu className="h-4 w-4" />;
    case "security":
      return <Shield className="h-4 w-4" />;
    case "research":
      return <FlaskConical className="h-4 w-4" />;
  }
}

function extractSubjectId(pathname: string): string | null {
  const match = pathname.match(/^\/patients\/(\d+)(?:\/|$)/);
  return match ? match[1] : null;
}

function buildBreadcrumbs(
  pathname: string,
  subjectId: string | null,
  isAdmin: boolean,
  adminSection: AdminSectionKey,
) {
  if (pathname.startsWith("/admin")) {
    const sectionMeta = getAdminSectionMeta(adminSection);
    const crumbs: Array<{ label: string; href: string }> = [
      { label: "Admin Dashboard", href: "/admin?section=overview" },
    ];
    if (adminSection !== "overview") {
      crumbs.push({ label: sectionMeta.label, href: `/admin?section=${adminSection}` });
    }
    return crumbs;
  }

  const rootCrumb = isAdmin
    ? { label: "Admin Dashboard", href: "/admin?section=overview" }
    : { label: "Dashboard", href: "/dashboard" };
  const crumbs: Array<{ label: string; href: string }> = [rootCrumb];

  if (pathname.startsWith("/security")) {
    crumbs.push({ label: "Security Overview", href: "/security" });
    return crumbs;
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

function formatRoleLabel(role: UserRole): string {
  if (role === "admin") return "Admin";
  if (role === "auditor") return "Auditor";
  return "Doctor";
}

function AdminSectionParamSync({
  onNavigate,
  pathname,
}: {
  onNavigate: () => void;
  pathname: string;
}) {
  const searchParams = useSearchParams();
  const activeSection = pathname.startsWith("/admin")
    ? parseAdminSection(searchParams.get("section"))
    : null;

  return (
    <AdminNavSectionList
      activeSection={activeSection}
      onNavigate={onNavigate}
    />
  );
}

function AdminNavSectionList({
  activeSection,
  onNavigate,
}: {
  activeSection: AdminSectionKey | null;
  onNavigate: () => void;
}) {
  return (
    <div>
      <p className="mb-2 px-2 text-[11px] font-semibold uppercase tracking-wider text-clinical-muted">
        Admin Dashboard
      </p>
      <ul className="space-y-1">
        {ADMIN_SECTIONS.map((section) => {
          const isActive = activeSection === section.key;
          return (
            <li key={section.key}>
              <Link
                href={`/admin?section=${section.key}`}
                aria-current={isActive ? "page" : undefined}
                onClick={onNavigate}
                className={cn(
                  "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition",
                  isActive
                    ? "bg-clinical-accent-soft text-clinical-accent-dark"
                    : "text-clinical-ink hover:bg-clinical-subtle",
                )}
              >
                {getAdminSectionIcon(section.key)}
                <span>{section.label}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function AdminBreadcrumbBar({
  pathname,
  activeSubjectId,
}: {
  pathname: string;
  activeSubjectId: string | null;
}) {
  const searchParams = useSearchParams();
  const adminSection = parseAdminSection(searchParams.get("section"));
  const crumbs = buildBreadcrumbs(pathname, activeSubjectId, true, adminSection);
  return <BreadcrumbList crumbs={crumbs} />;
}

function BreadcrumbList({ crumbs }: { crumbs: Array<{ label: string; href: string }> }) {
  return (
    <nav
      aria-label="Breadcrumb"
      className="flex min-w-0 items-center gap-1.5 overflow-hidden text-xs"
    >
      {crumbs.map((crumb, idx) => (
        <React.Fragment key={crumb.href}>
          {idx > 0 ? <ChevronRight className="h-3.5 w-3.5 shrink-0 text-clinical-muted" /> : null}
          {idx === crumbs.length - 1 ? (
            <span className="truncate font-semibold text-clinical-ink">{crumb.label}</span>
          ) : (
            <Link
              href={crumb.href}
              className="shrink-0 whitespace-nowrap text-clinical-muted transition hover:text-clinical-accent"
            >
              {crumb.label}
            </Link>
          )}
        </React.Fragment>
      ))}
    </nav>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "/dashboard";
  const auth = useOptionalAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  const activeSubjectId = useMemo(() => extractSubjectId(pathname), [pathname]);

  // Render public authentication pages without authenticated workspace shell
  if (
    pathname === "/login" ||
    pathname.startsWith("/login/") ||
    pathname === "/signup" ||
    pathname.startsWith("/signup/")
  ) {
    return <>{children}</>;
  }

  const role: UserRole | null = auth?.user?.role ?? null;
  const isAuditor = role === "auditor";
  const isAdmin = role === "admin";

  const nonAdminBreadcrumbs = buildBreadcrumbs(pathname, activeSubjectId, false, "overview");
  const brandHref = isAdmin ? "/admin?section=overview" : isAuditor ? "/security" : "/dashboard";
  const brandSubtitle = isAdmin ? "System Administration" : "Clinical Workspace";

  const primaryNav: NavItem[] = isAdmin
    ? []
    : [
        {
          label: "Dashboard",
          href: "/dashboard",
          icon: <LayoutDashboard className="h-4 w-4" />,
          active: pathname === "/" || pathname === "/dashboard" || pathname === "/patients",
        },
      ];

  const complianceNav: NavItem[] = isAuditor
    ? [
        {
          label: "Security Overview",
          href: "/security",
          icon: <Shield className="h-4 w-4" />,
          active: pathname.startsWith("/security"),
        },
      ]
    : [];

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
  ];

  if (!isAuditor) {
    patientNav.push(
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
    );
  }

  const showPatientNav = !isAdmin || Boolean(activeSubjectId);

  const renderSidebarContent = (isDrawer: boolean) => (
    <div className="flex h-full flex-col justify-between">
      <div>
        <div className="flex items-center justify-between border-b border-clinical-border px-4 py-4">
          <Link href={brandHref} className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-clinical-accent text-white">
              {isAdmin ? <Database className="h-5 w-5" /> : <Stethoscope className="h-5 w-5" />}
            </div>
            <div>
              <p className="text-sm font-semibold tracking-tight text-clinical-ink">CLARA</p>
              <p className="text-[11px] text-clinical-muted">{brandSubtitle}</p>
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

        <nav aria-label="Main navigation" className="space-y-4 p-3">
          {isAdmin ? (
            <Suspense
              fallback={
                <AdminNavSectionList
                  activeSection={pathname.startsWith("/admin") ? "overview" : null}
                  onNavigate={() => setMobileOpen(false)}
                />
              }
            >
              <AdminSectionParamSync
                pathname={pathname}
                onNavigate={() => setMobileOpen(false)}
              />
            </Suspense>
          ) : (
            <div>
              <p className="mb-1.5 px-2 text-[11px] font-semibold uppercase tracking-wider text-clinical-muted">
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
                        "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-clinical-accent",
                        item.active
                          ? "bg-clinical-accent-soft font-semibold text-clinical-accent-dark ring-1 ring-clinical-accent/25"
                          : "font-medium text-clinical-ink hover:bg-clinical-subtle",
                      )}
                    >
                      {item.icon}
                      <span>{item.label}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {complianceNav.length > 0 ? (
            <div className="border-t border-clinical-border/60 pt-4">
              <p className="mb-1.5 px-2 text-[11px] font-semibold uppercase tracking-wider text-clinical-muted">
                Compliance
              </p>
              <ul className="space-y-1">
                {complianceNav.map((item) => (
                  <li key={item.label}>
                    <Link
                      href={item.href ?? "/security"}
                      aria-current={item.active ? "page" : undefined}
                      onClick={() => setMobileOpen(false)}
                      className={cn(
                        "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-clinical-accent",
                        item.active
                          ? "bg-clinical-accent-soft font-semibold text-clinical-accent-dark ring-1 ring-clinical-accent/25"
                          : "font-medium text-clinical-ink hover:bg-clinical-subtle",
                      )}
                    >
                      {item.icon}
                      <span>{item.label}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {showPatientNav ? (
            <div className="border-t border-clinical-border/60 pt-4">
              <div className="mb-1.5 flex items-center justify-between px-2">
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
                <p className="mb-2 px-2 text-xs leading-relaxed text-clinical-muted">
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
                          "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-clinical-accent",
                          item.active
                            ? "bg-clinical-accent-soft font-semibold text-clinical-accent-dark ring-1 ring-clinical-accent/25"
                            : "font-medium text-clinical-ink hover:bg-clinical-subtle",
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
          ) : null}
        </nav>
      </div>

      <div className="border-t border-clinical-border p-3">
        {auth?.user ? (
          <div className="rounded-lg border border-clinical-border bg-white p-3 text-xs">
            <div className="flex items-center justify-between gap-2">
              <p className="truncate font-semibold text-clinical-ink">{auth.user.full_name}</p>
              <span className="shrink-0 rounded bg-clinical-accent-soft px-1.5 py-0.5 text-[10px] font-semibold uppercase text-clinical-accent-dark">
                {formatRoleLabel(auth.user.role)}
              </span>
            </div>
            <p className="mt-0.5 truncate text-[11px] text-clinical-muted">{auth.user.email}</p>
            {auth.user.department ? (
              <p className="truncate text-[10px] text-clinical-muted">{auth.user.department}</p>
            ) : null}
            <div className="mt-2.5 space-y-1.5">
              <button
                type="button"
                onClick={() => {
                  setMobileOpen(false);
                  void auth.logout();
                }}
                className="flex w-full items-center justify-center gap-1.5 rounded-md border border-clinical-border bg-clinical-surface px-2.5 py-1.5 text-[11px] font-medium text-clinical-ink transition hover:bg-clinical-subtle"
              >
                <LogOut className="h-3 w-3" />
                <span>Sign Out</span>
              </button>
              <button
                type="button"
                onClick={() => {
                  setMobileOpen(false);
                  void auth.logoutAll();
                }}
                title="Revoke all active sessions on all devices"
                className="flex w-full items-center justify-center rounded-md px-2 py-1 text-[11px] font-medium text-clinical-muted transition hover:bg-rose-50 hover:text-rose-700"
              >
                Sign out all devices
              </button>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );

  // Protect children whenever rendered inside AuthProvider
  const mainContent = auth ? <ProtectedRoute>{children}</ProtectedRoute> : children;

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

            {isAdmin ? (
              <Suspense
                fallback={
                  <BreadcrumbList
                    crumbs={buildBreadcrumbs(pathname, activeSubjectId, true, "overview")}
                  />
                }
              >
                <AdminBreadcrumbBar pathname={pathname} activeSubjectId={activeSubjectId} />
              </Suspense>
            ) : (
              <BreadcrumbList crumbs={nonAdminBreadcrumbs} />
            )}
          </div>

          <div className="flex items-center gap-2 text-xs text-clinical-muted">
            {activeSubjectId ? (
              <span className="rounded-full border border-teal-200 bg-clinical-accent-soft px-2.5 py-1 font-mono text-[11px] font-medium text-clinical-accent-dark">
                subject_id: {activeSubjectId}
              </span>
            ) : (
              <span className="hidden rounded-full border border-clinical-border bg-clinical-subtle px-2.5 py-1 text-[11px] sm:inline-flex">
                Local Research Environment
              </span>
            )}
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">{mainContent}</main>

        <footer className="border-t border-clinical-border bg-clinical-surface px-4 py-3 text-xs text-clinical-muted sm:px-6">
          <div className="mx-auto flex max-w-6xl flex-col gap-1 sm:flex-row sm:items-center sm:justify-between">
            <span>CLARA — Clinical Longitudinal Analysis and Retrieval Assistant</span>
            <span>Local Research Environment</span>
          </div>
        </footer>
      </div>
    </div>
  );
}
