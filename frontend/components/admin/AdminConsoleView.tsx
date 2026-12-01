"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Link2,
  RefreshCw,
  Search,
  ShieldCheck,
  Unlock,
  UserCheck,
  UserPlus,
  UserX,
  Users,
} from "lucide-react";
import {
  ApiError,
  activateAdminUser,
  createAdminAssignment,
  createAdminUser,
  deactivateAdminUser,
  getAdminOverview,
  getAppHealth,
  getDatabaseHealth,
  getEmbeddingHealth,
  getLLMHealth,
  listAdminAssignments,
  listAdminUserAssignments,
  listAdminUsers,
  listAuditLogs,
  listPatients,
  restoreAdminAssignment,
  revokeAdminAssignment,
  revokeAdminUserSessions,
  updateAdminUser,
  verifyAuditLogChain,
} from "@/lib/api/client";
import type {
  AdminUserResponse,
  AppHealthResponse,
  AuditChainVerificationResponse,
  AuditLogItemResponse,
  DatabaseHealthResponse,
  DoctorPatientAssignmentResponse,
  EmbeddingCoverageResponse,
  LLMHealthResponse,
  PatientSummaryItem,
  SecurityAccountOverviewResponse,
  UserRole,
} from "@/lib/types/api";
import {
  ADMIN_SECTIONS,
  getAdminSectionMeta,
  parseAdminSection,
  type AdminSectionKey,
} from "@/lib/admin/sections";
import {
  AdminAiRetrievalPanel,
  AdminResearchDatasetPanel,
  AdminSecurityAuditPanel,
  AdminSystemHealthPanel,
  deriveOperationalStatuses,
  statusBadgeVariant,
  type SecurityAuditSummaryCounts,
} from "@/components/admin/AdminOperationsPanels";
import {
  Badge,
  Card,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  StatCard,
} from "@/components/ui/Primitives";
import { useAuth } from "@/lib/auth/auth-context";

const PATIENTS_PAGE_SIZE = 20;
const ASSIGNMENTS_PAGE_SIZE = 25;

function formatLastLogin(iso: string | null): string {
  if (!iso) return "Never";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export function AdminConsoleView() {
  const { user: currentUser } = useAuth();
  const router = useRouter();
  const searchParams = useSearchParams();
  const activeSection: AdminSectionKey = parseAdminSection(searchParams.get("section"));
  const sectionMeta = getAdminSectionMeta(activeSection);

  // Core overview, user & assignment metadata
  const [overview, setOverview] = useState<SecurityAccountOverviewResponse | null>(null);
  const [users, setUsers] = useState<AdminUserResponse[]>([]);
  const [userAssignmentCounts, setUserAssignmentCounts] = useState<Record<number, number>>({});
  const [totalPatients, setTotalPatients] = useState<number | null>(null);
  const [activeAssignmentsTotal, setActiveAssignmentsTotal] = useState<number | null>(null);
  const [allAssignmentsTotal, setAllAssignmentsTotal] = useState<number | null>(null);

  // Paginated assignments list
  const [assignments, setAssignments] = useState<DoctorPatientAssignmentResponse[]>([]);
  const [assignmentsOffset, setAssignmentsOffset] = useState(0);
  const [assignmentsHasMore, setAssignmentsHasMore] = useState(false);
  const [assignmentsTotal, setAssignmentsTotal] = useState(0);
  const [assignmentDoctorFilter, setAssignmentDoctorFilter] = useState<string>("");

  // Paginated patient directory
  const [patients, setPatients] = useState<PatientSummaryItem[]>([]);
  const [patientsOffset, setPatientsOffset] = useState(0);
  const [patientsHasMore, setPatientsHasMore] = useState(false);
  const [patientJumpId, setPatientJumpId] = useState("");
  const [patientJumpError, setPatientJumpError] = useState<string | null>(null);

  // Health & AI/Embedding telemetry
  const [appHealth, setAppHealth] = useState<AppHealthResponse | null>(null);
  const [dbHealth, setDbHealth] = useState<DatabaseHealthResponse | null>(null);
  const [llmHealth, setLlmHealth] = useState<LLMHealthResponse | null>(null);
  const [embHealth, setEmbHealth] = useState<EmbeddingCoverageResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [healthRefreshing, setHealthRefreshing] = useState(false);

  // Security audit trail & hash chain verification
  const [auditSummary, setAuditSummary] = useState<SecurityAuditSummaryCounts>({
    totalEvents: null,
    failedLogins: null,
    deniedAccess: null,
    rateLimitEvents: null,
  });
  const [auditItems, setAuditItems] = useState<AuditLogItemResponse[]>([]);
  const [auditTotal, setAuditTotal] = useState(0);
  const [auditLoading, setAuditLoading] = useState(false);
  const [auditError, setAuditError] = useState<string | null>(null);
  const [outcomeFilter, setOutcomeFilter] = useState("");
  const [actionFilter, setActionFilter] = useState("");
  const [verification, setVerification] = useState<AuditChainVerificationResponse | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  // Loading & feedback states
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionNotice, setActionNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // Create account form state
  const [newEmail, setNewEmail] = useState("");
  const [newName, setNewName] = useState("");
  const [newRole, setNewRole] = useState<UserRole>("doctor");
  const [newDepartment, setNewDepartment] = useState("");
  const [newPassword, setNewPassword] = useState("");

  // Create assignment form state
  const [assignClinicianId, setAssignClinicianId] = useState("");
  const [assignSubjectId, setAssignSubjectId] = useState("");

  const navigateSection = useCallback(
    (next: AdminSectionKey) => {
      router.replace(`/admin?section=${next}`);
    },
    [router],
  );

  const loadHealthTelemetry = useCallback(async () => {
    setHealthRefreshing(true);
    setHealthError(null);
    try {
      const [appRes, dbRes, llmRes, embRes] = await Promise.allSettled([
        getAppHealth(),
        getDatabaseHealth(),
        getLLMHealth(),
        getEmbeddingHealth(),
      ]);
      const failures: string[] = [];
      if (appRes.status === "fulfilled") setAppHealth(appRes.value);
      else {
        setAppHealth(null);
        failures.push("App health");
      }
      if (dbRes.status === "fulfilled") setDbHealth(dbRes.value);
      else {
        setDbHealth(null);
        failures.push("Database health");
      }
      if (llmRes.status === "fulfilled") setLlmHealth(llmRes.value);
      else {
        setLlmHealth(null);
        failures.push("LLM health");
      }
      if (embRes.status === "fulfilled") setEmbHealth(embRes.value);
      else {
        setEmbHealth(null);
        failures.push("Embedding coverage");
      }
      if (failures.length > 0) {
        setHealthError(`Some live health checks could not be reached: ${failures.join(", ")}.`);
      }
    } finally {
      setHealthRefreshing(false);
    }
  }, []);

  const loadCoreData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, usr, patPage, allAsgMeta, activeAsgMeta] = await Promise.all([
        getAdminOverview(),
        listAdminUsers({ limit: 100, offset: 0 }),
        listPatients({ limit: PATIENTS_PAGE_SIZE, offset: 0 }),
        listAdminAssignments({ limit: 1, offset: 0 }),
        listAdminAssignments({ limit: 1, offset: 0, is_active: true }),
      ]);
      setOverview(ov);
      setUsers(usr.items);
      setTotalPatients(patPage.pagination.total);
      setPatients(patPage.items);
      setPatientsOffset(0);
      setPatientsHasMore(patPage.pagination.has_more);
      setAllAssignmentsTotal(allAsgMeta.pagination.total);
      setActiveAssignmentsTotal(activeAsgMeta.pagination.total);

      // Fetch exact per-clinician active patient counts for doctors & auditors
      const clinicians = usr.items.filter((u) => u.role === "doctor" || u.role === "auditor");
      if (clinicians.length > 0) {
        const countResults = await Promise.allSettled(
          clinicians.map((u) => listAdminUserAssignments(u.user_id, { limit: 1, is_active: true })),
        );
        const nextCounts: Record<number, number> = {};
        clinicians.forEach((u, idx) => {
          const res = countResults[idx];
          if (res && res.status === "fulfilled") {
            nextCounts[u.user_id] = res.value.pagination.total;
          }
        });
        setUserAssignmentCounts(nextCounts);
      } else {
        setUserAssignmentCounts({});
      }
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Unable to load administrator dashboard data.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const loadAssignmentsPage = useCallback(
    async (offset: number, doctorFilter: string) => {
      try {
        const res = await listAdminAssignments({
          limit: ASSIGNMENTS_PAGE_SIZE,
          offset,
          doctor_user_id: doctorFilter ? Number(doctorFilter) : null,
        });
        setAssignments(res.items);
        setAssignmentsTotal(res.pagination.total);
        setAssignmentsHasMore(res.pagination.has_more);
        setAssignmentsOffset(offset);
      } catch (err) {
        setActionError(
          err instanceof ApiError ? err.message : "Unable to load doctor-patient assignments.",
        );
      }
    },
    [],
  );

  const loadPatientsPage = useCallback(async (offset: number) => {
    try {
      const res = await listPatients({ limit: PATIENTS_PAGE_SIZE, offset });
      setPatients(res.items);
      setTotalPatients(res.pagination.total);
      setPatientsHasMore(res.pagination.has_more);
      setPatientsOffset(offset);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to load patient inventory.");
    }
  }, []);

  const loadAuditData = useCallback(async () => {
    setAuditLoading(true);
    setAuditError(null);
    try {
      const [pageRes, totalRes, failedRes, deniedRes, rateRes] = await Promise.all([
        listAuditLogs({
          limit: 25,
          offset: 0,
          outcome: outcomeFilter || null,
          action: actionFilter.trim() || null,
        }),
        listAuditLogs({ limit: 1, offset: 0 }),
        listAuditLogs({ limit: 1, offset: 0, action: "auth.login.failure" }),
        listAuditLogs({ limit: 1, offset: 0, outcome: "denied" }),
        listAuditLogs({ limit: 1, offset: 0, action: "security.rate_limit.exceeded" }),
      ]);
      setAuditItems(pageRes.items);
      setAuditTotal(pageRes.pagination.total);
      setAuditSummary({
        totalEvents: totalRes.pagination.total,
        failedLogins: failedRes.pagination.total,
        deniedAccess: deniedRes.pagination.total,
        rateLimitEvents: rateRes.pagination.total,
      });
    } catch (err) {
      setAuditError(
        err instanceof ApiError
          ? err.message
          : "Unable to load security audit events from the CLARA backend.",
      );
    } finally {
      setAuditLoading(false);
    }
  }, [outcomeFilter, actionFilter]);

  // Initial load of core admin data + health telemetry
  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      await Promise.all([loadCoreData(), loadHealthTelemetry()]);
    });
    return () => {
      cancelled = true;
    };
  }, [loadCoreData, loadHealthTelemetry]);

  // Load paginated assignments whenever section is assignments or filter changes
  useEffect(() => {
    if (activeSection !== "assignments") return;
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (!cancelled) {
        await loadAssignmentsPage(0, assignmentDoctorFilter);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [activeSection, assignmentDoctorFilter, loadAssignmentsPage]);

  // Load security audit events when security section is active or filters change
  useEffect(() => {
    if (activeSection !== "security") return;
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (!cancelled) {
        await loadAuditData();
      }
    });
    return () => {
      cancelled = true;
    };
  }, [activeSection, loadAuditData]);

  const handleRefreshAll = useCallback(async () => {
    setActionNotice(null);
    setActionError(null);
    await Promise.all([
      loadCoreData(),
      loadHealthTelemetry(),
      activeSection === "assignments"
        ? loadAssignmentsPage(assignmentsOffset, assignmentDoctorFilter)
        : Promise.resolve(),
      activeSection === "security" ? loadAuditData() : Promise.resolve(),
    ]);
  }, [
    activeSection,
    assignmentDoctorFilter,
    assignmentsOffset,
    loadAssignmentsPage,
    loadAuditData,
    loadCoreData,
    loadHealthTelemetry,
  ]);

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setActionNotice(null);
    setActionError(null);
    try {
      const created = await createAdminUser({
        email: newEmail.trim(),
        full_name: newName.trim(),
        role: newRole,
        department: newDepartment.trim() || null,
        password: newPassword,
      });
      setNewEmail("");
      setNewName("");
      setNewDepartment("");
      setNewPassword("");
      setActionNotice(`Created ${created.role} account for ${created.email}.`);
      await loadCoreData();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to create clinician account.");
    }
  };

  const handleToggleActive = async (target: AdminUserResponse) => {
    setActionNotice(null);
    setActionError(null);
    try {
      if (target.is_active) {
        const res = await deactivateAdminUser(target.user_id);
        setActionNotice(
          `${target.email} deactivated (${res.revoked_sessions} session(s) revoked).`,
        );
      } else {
        await activateAdminUser(target.user_id);
        setActionNotice(`${target.email} activated.`);
      }
      await loadCoreData();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to update account status.");
    }
  };

  const handleUnlockUser = async (target: AdminUserResponse) => {
    setActionNotice(null);
    setActionError(null);
    try {
      await updateAdminUser(target.user_id, { unlock_account: true });
      setActionNotice(`Unlocked account ${target.email}.`);
      await loadCoreData();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to unlock account.");
    }
  };

  const handleRevokeSessions = async (target: AdminUserResponse) => {
    setActionNotice(null);
    setActionError(null);
    try {
      const res = await revokeAdminUserSessions(target.user_id);
      setActionNotice(`Revoked ${res.revoked_sessions} active session(s) for ${target.email}.`);
      await loadCoreData();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to revoke sessions.");
    }
  };

  const handleCreateAssignment = async (e: React.FormEvent) => {
    e.preventDefault();
    setActionNotice(null);
    setActionError(null);
    const doctorUserId = Number(assignClinicianId);
    const subjectId = Number(assignSubjectId);
    if (
      !Number.isInteger(doctorUserId) ||
      doctorUserId <= 0 ||
      !Number.isInteger(subjectId) ||
      subjectId <= 0
    ) {
      setActionError("Select a clinician and enter a positive numeric patient subject_id.");
      return;
    }
    try {
      const created = await createAdminAssignment({
        doctor_user_id: doctorUserId,
        subject_id: subjectId,
      });
      setAssignSubjectId("");
      setActionNotice(
        `Assigned patient #${created.subject_id} to ${created.doctor_full_name} (${created.doctor_role}).`,
      );
      await Promise.all([
        loadCoreData(),
        loadAssignmentsPage(assignmentsOffset, assignmentDoctorFilter),
      ]);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Failed to create patient assignment.");
    }
  };

  const handleToggleAssignment = async (row: DoctorPatientAssignmentResponse) => {
    setActionNotice(null);
    setActionError(null);
    try {
      if (row.is_active) {
        await revokeAdminAssignment(row.assignment_id);
        setActionNotice(`Revoked assignment #${row.assignment_id} for patient #${row.subject_id}.`);
      } else {
        await restoreAdminAssignment(row.assignment_id);
        setActionNotice(
          `Restored assignment #${row.assignment_id} for patient #${row.subject_id}.`,
        );
      }
      await Promise.all([
        loadCoreData(),
        loadAssignmentsPage(assignmentsOffset, assignmentDoctorFilter),
      ]);
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to update assignment.");
    }
  };

  const handleVerifyChain = useCallback(async () => {
    setVerifying(true);
    setVerifyError(null);
    try {
      const result = await verifyAuditLogChain();
      setVerification(result);
    } catch (err) {
      setVerifyError(
        err instanceof ApiError ? err.message : "Unable to verify audit hash-chain integrity.",
      );
    } finally {
      setVerifying(false);
    }
  }, []);

  const handlePatientJump = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = patientJumpId.trim();
    if (!/^\d+$/.test(trimmed) || Number(trimmed) <= 0) {
      setPatientJumpError("Enter a valid positive numeric subject_id.");
      return;
    }
    setPatientJumpError(null);
    router.push(`/patients/${trimmed}`);
  };

  if (loading && !overview) {
    return (
      <div className="space-y-4">
        <PageHeader
          title="Admin Dashboard"
          description="Loading accounts, system health, and operational metadata..."
        />
        <LoadingSkeleton rows={5} />
      </div>
    );
  }

  if (error && !overview) {
    return (
      <div className="space-y-4">
        <PageHeader title="Admin Dashboard" />
        <ErrorState
          title="Admin dashboard unavailable"
          message={error}
          onRetry={() => void handleRefreshAll()}
        />
      </div>
    );
  }

  const assignableUsers = users.filter(
    (u) => u.is_active && (u.role === "doctor" || u.role === "auditor"),
  );
  const clinicianAccounts = users.filter((u) => u.role === "doctor" || u.role === "auditor");
  const derivedStatuses = deriveOperationalStatuses({ appHealth, dbHealth, llmHealth, embHealth });
  const doctorsCount = overview?.accounts_by_role?.doctor ?? 0;
  const auditorsCount = overview?.accounts_by_role?.auditor ?? 0;
  const adminsCount = overview?.accounts_by_role?.admin ?? 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Admin Dashboard — ${sectionMeta.label}`}
        description={sectionMeta.description}
        actions={
          <div className="flex items-center gap-2">
            <Badge variant="teal">
              <ShieldCheck className="h-3 w-3" />
              Admin Only
            </Badge>
            <button
              type="button"
              onClick={() => void handleRefreshAll()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-3 py-1.5 text-xs font-medium text-clinical-ink hover:bg-clinical-subtle"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
          </div>
        }
      />

      {/* Mobile / compact section switcher (desktop uses sidebar navigation) */}
      <div className="flex items-center gap-2 lg:hidden">
        <label htmlFor="admin-section-select" className="text-xs font-medium text-clinical-muted">
          Section:
        </label>
        <select
          id="admin-section-select"
          value={activeSection}
          onChange={(e) => navigateSection(e.target.value as AdminSectionKey)}
          className="flex-1 rounded-lg border border-clinical-border bg-white px-3 py-1.5 text-xs font-medium text-clinical-ink"
        >
          {ADMIN_SECTIONS.map((s) => (
            <option key={s.key} value={s.key}>
              {s.label}
            </option>
          ))}
        </select>
      </div>

      {actionNotice ? (
        <div
          role="status"
          className="rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-xs text-teal-900"
        >
          {actionNotice}
        </div>
      ) : null}
      {actionError ? (
        <div
          role="alert"
          className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900"
        >
          {actionError}
        </div>
      ) : null}

      {/* A. Overview */}
      {activeSection === "overview" && overview ? (
        <div className="space-y-6">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard
              label="Total Registered Users"
              value={overview.total_accounts}
              sublabel={`${overview.active_accounts} active · ${overview.inactive_accounts} inactive · ${overview.locked_accounts} locked`}
              icon={<Users className="h-4 w-4" />}
            />
            <StatCard
              label="Doctors & Auditors"
              value={`${doctorsCount} / ${auditorsCount}`}
              sublabel={`${adminsCount} administrator account(s)`}
            />
            <StatCard
              label="Total Patients in DB"
              value={totalPatients ?? "—"}
              sublabel="Indexed de-identified cohort"
            />
            <StatCard
              label="Active Assignments"
              value={activeAssignmentsTotal ?? "—"}
              sublabel={
                allAssignmentsTotal !== null
                  ? `${allAssignmentsTotal} total assignment records`
                  : "Doctor-patient grants"
              }
              icon={<Link2 className="h-4 w-4" />}
            />
          </div>

          <div className="grid gap-5 lg:grid-cols-2">
            <Card className="p-5">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-clinical-ink">Account &amp; Session Summary</h2>
                <button
                  type="button"
                  onClick={() => navigateSection("users")}
                  className="inline-flex items-center gap-1 text-xs font-medium text-clinical-accent hover:text-clinical-accent-dark"
                >
                  Manage Users
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
              <dl className="mt-3 divide-y divide-clinical-border text-xs">
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">Registered Doctors</dt>
                  <dd className="font-mono font-semibold text-clinical-ink">{doctorsCount}</dd>
                </div>
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">Registered Auditors</dt>
                  <dd className="font-mono font-semibold text-clinical-ink">{auditorsCount}</dd>
                </div>
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">Administrators</dt>
                  <dd className="font-mono font-semibold text-clinical-ink">{adminsCount}</dd>
                </div>
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">Active Sessions</dt>
                  <dd className="font-mono font-semibold text-clinical-ink">
                    {overview.active_sessions}
                  </dd>
                </div>
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">Locked Accounts</dt>
                  <dd className="font-mono font-semibold text-clinical-ink">
                    {overview.locked_accounts}
                  </dd>
                </div>
              </dl>
            </Card>

            <Card className="p-5">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-semibold text-clinical-ink">Live Runtime Snapshot</h2>
                <button
                  type="button"
                  onClick={() => navigateSection("health")}
                  className="inline-flex items-center gap-1 text-xs font-medium text-clinical-accent hover:text-clinical-accent-dark"
                >
                  Full System Health
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
              <dl className="mt-3 divide-y divide-clinical-border text-xs">
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">FastAPI Backend</dt>
                  <dd>
                    <Badge variant={statusBadgeVariant(derivedStatuses.backendStatus)}>
                      {derivedStatuses.backendStatus}
                    </Badge>
                  </dd>
                </div>
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">PostgreSQL Database</dt>
                  <dd>
                    <Badge variant={statusBadgeVariant(derivedStatuses.dbStatus)}>
                      {derivedStatuses.dbStatus}
                    </Badge>
                  </dd>
                </div>
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">pgvector Semantic Index</dt>
                  <dd>
                    <Badge variant={statusBadgeVariant(derivedStatuses.pgvectorStatus)}>
                      {derivedStatuses.pgvectorStatus}
                    </Badge>
                  </dd>
                </div>
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">Local LLM ({llmHealth?.configured_model ?? "Ollama"})</dt>
                  <dd>
                    <Badge variant={statusBadgeVariant(derivedStatuses.llmStatus)}>
                      {derivedStatuses.llmStatus}
                    </Badge>
                  </dd>
                </div>
                <div className="flex items-center justify-between py-2.5">
                  <dt className="text-clinical-muted">Hybrid SQL + Vector Retrieval</dt>
                  <dd>
                    <Badge variant={statusBadgeVariant(derivedStatuses.hybridStatus)}>
                      {derivedStatuses.hybridStatus}
                    </Badge>
                  </dd>
                </div>
              </dl>
            </Card>
          </div>
        </div>
      ) : null}

      {/* B. User Management */}
      {activeSection === "users" ? (
        <div className="space-y-5">
          <Card className="p-5">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-clinical-ink">
              <UserPlus className="h-4 w-4 text-clinical-accent" />
              Create Account
            </h2>
            <p className="mt-1 text-xs text-clinical-muted">
              Public self-registration is restricted to Doctor accounts. Administrators can
              provision doctor, auditor, or admin accounts here. Passwords are hashed with Argon2id
              and never returned.
            </p>
            <form
              onSubmit={handleCreateUser}
              className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3"
            >
              <input
                type="email"
                required
                aria-label="New account email"
                placeholder="clinician@hospital.org"
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                className="rounded-lg border border-clinical-border px-3 py-2 text-xs"
              />
              <input
                type="text"
                required
                aria-label="New account full name"
                placeholder="Full name"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                className="rounded-lg border border-clinical-border px-3 py-2 text-xs"
              />
              <select
                aria-label="New account role"
                value={newRole}
                onChange={(e) => setNewRole(e.target.value as UserRole)}
                className="rounded-lg border border-clinical-border bg-white px-3 py-2 text-xs"
              >
                <option value="doctor">Doctor</option>
                <option value="auditor">Auditor</option>
                <option value="admin">Admin</option>
              </select>
              <input
                type="text"
                aria-label="New account department"
                placeholder="Department (optional)"
                value={newDepartment}
                onChange={(e) => setNewDepartment(e.target.value)}
                className="rounded-lg border border-clinical-border px-3 py-2 text-xs"
              />
              <input
                type="password"
                required
                aria-label="New account password"
                placeholder="Strong password (12+ chars)"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                className="rounded-lg border border-clinical-border px-3 py-2 text-xs"
              />
              <button
                type="submit"
                className="rounded-lg bg-clinical-accent px-4 py-2 text-xs font-semibold text-white hover:bg-clinical-accent-dark"
              >
                Create Account
              </button>
            </form>
          </Card>

          <Card className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border bg-clinical-subtle/60 text-clinical-muted">
                  <th className="px-4 py-2.5">User</th>
                  <th className="px-4 py-2.5">Role</th>
                  <th className="px-4 py-2.5">Department</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Sessions</th>
                  <th className="px-4 py-2.5">Last Login</th>
                  <th className="px-4 py-2.5">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {users.map((u) => {
                  const isSelf = currentUser?.user_id === u.user_id;
                  return (
                    <tr key={u.user_id}>
                      <td className="px-4 py-2.5">
                        <p className="font-semibold text-clinical-ink">{u.full_name}</p>
                        <p className="text-[11px] text-clinical-muted">{u.email}</p>
                      </td>
                      <td className="px-4 py-2.5 font-medium uppercase">{u.role}</td>
                      <td className="px-4 py-2.5 text-clinical-muted">{u.department ?? "—"}</td>
                      <td className="px-4 py-2.5">
                        <div className="flex flex-wrap gap-1">
                          <Badge variant={u.is_active ? "teal" : "danger"}>
                            {u.is_active ? "Active" : "Inactive"}
                          </Badge>
                          {u.is_locked ? <Badge variant="warn">Locked</Badge> : null}
                        </div>
                      </td>
                      <td className="px-4 py-2.5 font-mono">{u.active_sessions}</td>
                      <td className="px-4 py-2.5 text-clinical-muted">
                        {formatLastLogin(u.last_login_at)}
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex flex-wrap gap-1.5">
                          <button
                            type="button"
                            disabled={isSelf && u.is_active}
                            onClick={() => void handleToggleActive(u)}
                            className="inline-flex items-center gap-1 rounded border border-clinical-border px-2 py-1 text-[11px] hover:bg-clinical-subtle disabled:opacity-40"
                          >
                            {u.is_active ? (
                              <UserX className="h-3 w-3" />
                            ) : (
                              <UserCheck className="h-3 w-3" />
                            )}
                            {u.is_active ? "Deactivate" : "Activate"}
                          </button>
                          {u.is_locked ? (
                            <button
                              type="button"
                              onClick={() => void handleUnlockUser(u)}
                              className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-900 hover:bg-amber-100"
                            >
                              <Unlock className="h-3 w-3" />
                              Unlock
                            </button>
                          ) : null}
                          <button
                            type="button"
                            onClick={() => void handleRevokeSessions(u)}
                            className="rounded border border-clinical-border px-2 py-1 text-[11px] hover:bg-clinical-subtle"
                          >
                            Revoke Sessions
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </Card>
        </div>
      ) : null}

      {/* C. Patient Management */}
      {activeSection === "patients" ? (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <StatCard
              label="Total Indexed Patients"
              value={totalPatients ?? 0}
              sublabel="Available in PostgreSQL patient registry"
              icon={<Users className="h-4 w-4" />}
            />
            <Card className="p-4 sm:col-span-2">
              <h2 className="text-sm font-semibold text-clinical-ink">Jump to Patient Record</h2>
              <p className="mt-0.5 text-xs text-clinical-muted">
                Inspect an individual patient summary by numeric <code className="font-mono">subject_id</code>, or open the full searchable directory.
              </p>
              <form onSubmit={handlePatientJump} className="mt-3 flex flex-wrap gap-2">
                <div className="relative flex-1 min-w-[200px]">
                  <Search className="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-clinical-muted" />
                  <input
                    type="text"
                    inputMode="numeric"
                    value={patientJumpId}
                    onChange={(e) => {
                      setPatientJumpId(e.target.value);
                      if (patientJumpError) setPatientJumpError(null);
                    }}
                    placeholder="Enter subject_id..."
                    aria-label="Jump to patient subject_id"
                    className="w-full rounded-lg border border-clinical-border bg-white py-1.5 pr-3 pl-8 text-xs text-clinical-ink"
                  />
                </div>
                <button
                  type="submit"
                  className="rounded-lg bg-clinical-accent px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-clinical-accent-dark"
                >
                  Open Record
                </button>
                <Link
                  href="/patients"
                  className="inline-flex items-center gap-1 rounded-lg border border-clinical-border bg-white px-3.5 py-1.5 text-xs font-medium text-clinical-ink hover:bg-clinical-subtle"
                >
                  Open Patient Directory
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </form>
              {patientJumpError ? (
                <p role="alert" className="mt-1.5 text-xs text-clinical-danger">
                  {patientJumpError}
                </p>
              ) : null}
            </Card>
          </div>

          <Card className="overflow-x-auto">
            <div className="flex items-center justify-between border-b border-clinical-border px-4 py-3">
              <p className="text-xs font-medium text-clinical-muted">
                Showing {patients.length === 0 ? 0 : patientsOffset + 1}–
                {patientsOffset + patients.length} of {totalPatients ?? 0} patients (summary
                identifiers only)
              </p>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={patientsOffset === 0}
                  onClick={() =>
                    void loadPatientsPage(Math.max(0, patientsOffset - PATIENTS_PAGE_SIZE))
                  }
                  className="inline-flex items-center gap-1 rounded border border-clinical-border px-2.5 py-1 text-xs hover:bg-clinical-subtle disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Prev
                </button>
                <button
                  type="button"
                  disabled={!patientsHasMore}
                  onClick={() => void loadPatientsPage(patientsOffset + PATIENTS_PAGE_SIZE)}
                  className="inline-flex items-center gap-1 rounded border border-clinical-border px-2.5 py-1 text-xs hover:bg-clinical-subtle disabled:opacity-40"
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border bg-clinical-subtle/60 text-clinical-muted">
                  <th className="px-4 py-2.5">subject_id</th>
                  <th className="px-4 py-2.5">Gender</th>
                  <th className="px-4 py-2.5">Anchor Age</th>
                  <th className="px-4 py-2.5">Anchor Year Group</th>
                  <th className="px-4 py-2.5">Admissions</th>
                  <th className="px-4 py-2.5">ICU Stays</th>
                  <th className="px-4 py-2.5">Record</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {patients.map((p) => (
                  <tr key={p.subject_id}>
                    <td className="px-4 py-2.5 font-mono font-semibold text-clinical-ink">
                      {p.subject_id}
                    </td>
                    <td className="px-4 py-2.5">{p.gender}</td>
                    <td className="px-4 py-2.5 font-mono">{p.anchor_age}</td>
                    <td className="px-4 py-2.5 text-clinical-muted">{p.anchor_year_group}</td>
                    <td className="px-4 py-2.5 font-mono">{p.admission_count}</td>
                    <td className="px-4 py-2.5 font-mono">{p.icu_stay_count}</td>
                    <td className="px-4 py-2.5">
                      <Link
                        href={`/patients/${p.subject_id}`}
                        className="font-medium text-clinical-accent hover:text-clinical-accent-dark"
                      >
                        Inspect
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </div>
      ) : null}

      {/* D. Doctor-Patient Assignments */}
      {activeSection === "assignments" ? (
        <div className="space-y-5">
          <div
            role="note"
            className="rounded-xl border border-teal-200 bg-teal-50/70 px-4 py-3 text-xs text-teal-950"
          >
            <p className="font-semibold">Academic Demo Auto-Assignment Policy</p>
            <p className="mt-0.5 leading-relaxed text-teal-900">
              Registered doctors are automatically assigned all indexed demo patients (currently{" "}
              <strong>{totalPatients ?? "—"}</strong>) upon signup or admin creation so clinicians
              can review the complete demo cohort immediately. Patient-scoped RBAC remains actively
              enforced on every query, and individual grants can be revoked or restored below.
            </p>
          </div>

          <Card className="overflow-x-auto">
            <div className="border-b border-clinical-border px-4 py-3">
              <h2 className="text-sm font-semibold text-clinical-ink">
                Assigned Patients per Clinician
              </h2>
              <p className="mt-0.5 text-xs text-clinical-muted">
                Live active assignment counts retrieved per registered doctor and auditor.
              </p>
            </div>
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border bg-clinical-subtle/60 text-clinical-muted">
                  <th className="px-4 py-2.5">Clinician</th>
                  <th className="px-4 py-2.5">Role</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Active Assigned Patients</th>
                  <th className="px-4 py-2.5">Inspect</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {clinicianAccounts.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-4 text-center text-clinical-muted">
                      No doctor or auditor accounts registered yet.
                    </td>
                  </tr>
                ) : (
                  clinicianAccounts.map((u) => (
                    <tr key={u.user_id}>
                      <td className="px-4 py-2.5">
                        <p className="font-semibold text-clinical-ink">{u.full_name}</p>
                        <p className="text-[11px] text-clinical-muted">{u.email}</p>
                      </td>
                      <td className="px-4 py-2.5 font-medium uppercase">{u.role}</td>
                      <td className="px-4 py-2.5">
                        <Badge variant={u.is_active ? "teal" : "danger"}>
                          {u.is_active ? "Active" : "Inactive"}
                        </Badge>
                      </td>
                      <td className="px-4 py-2.5 font-mono font-semibold text-clinical-ink">
                        {userAssignmentCounts[u.user_id] ?? 0}
                        {totalPatients !== null ? ` / ${totalPatients}` : ""}
                      </td>
                      <td className="px-4 py-2.5">
                        <button
                          type="button"
                          onClick={() => setAssignmentDoctorFilter(String(u.user_id))}
                          className="rounded border border-clinical-border px-2.5 py-1 text-[11px] hover:bg-clinical-subtle"
                        >
                          Filter Grants
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </Card>

          <Card className="p-5">
            <h2 className="text-sm font-semibold text-clinical-ink">Assign Patient to Clinician</h2>
            <form onSubmit={handleCreateAssignment} className="mt-4 grid gap-3 sm:grid-cols-3">
              <select
                required
                aria-label="Select clinician for patient assignment"
                value={assignClinicianId}
                onChange={(e) => setAssignClinicianId(e.target.value)}
                className="rounded-lg border border-clinical-border bg-white px-3 py-2 text-xs"
              >
                <option value="">Select active doctor or auditor...</option>
                {assignableUsers.map((u) => (
                  <option key={u.user_id} value={u.user_id}>
                    {u.full_name} ({u.role}) — {u.email}
                  </option>
                ))}
              </select>
              <input
                type="number"
                min={1}
                required
                aria-label="Patient subject_id to assign"
                placeholder="Patient subject_id"
                value={assignSubjectId}
                onChange={(e) => setAssignSubjectId(e.target.value)}
                className="rounded-lg border border-clinical-border px-3 py-2 text-xs"
              />
              <button
                type="submit"
                className="rounded-lg bg-clinical-accent px-4 py-2 text-xs font-semibold text-white hover:bg-clinical-accent-dark"
              >
                Assign Patient
              </button>
            </form>
          </Card>

          <Card className="overflow-x-auto">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-clinical-border px-4 py-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="font-medium text-clinical-muted">Filter by clinician:</span>
                <select
                  aria-label="Filter assignments by clinician"
                  value={assignmentDoctorFilter}
                  onChange={(e) => setAssignmentDoctorFilter(e.target.value)}
                  className="rounded border border-clinical-border bg-white px-2.5 py-1 text-xs text-clinical-ink"
                >
                  <option value="">All clinicians ({allAssignmentsTotal ?? assignmentsTotal})</option>
                  {clinicianAccounts.map((u) => (
                    <option key={u.user_id} value={u.user_id}>
                      {u.full_name} ({u.role})
                    </option>
                  ))}
                </select>
                <span className="text-clinical-muted">
                  Showing {assignments.length === 0 ? 0 : assignmentsOffset + 1}–
                  {assignmentsOffset + assignments.length} of {assignmentsTotal}
                </span>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={assignmentsOffset === 0}
                  onClick={() =>
                    void loadAssignmentsPage(
                      Math.max(0, assignmentsOffset - ASSIGNMENTS_PAGE_SIZE),
                      assignmentDoctorFilter,
                    )
                  }
                  className="inline-flex items-center gap-1 rounded border border-clinical-border px-2.5 py-1 text-xs hover:bg-clinical-subtle disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                  Prev
                </button>
                <button
                  type="button"
                  disabled={!assignmentsHasMore}
                  onClick={() =>
                    void loadAssignmentsPage(
                      assignmentsOffset + ASSIGNMENTS_PAGE_SIZE,
                      assignmentDoctorFilter,
                    )
                  }
                  className="inline-flex items-center gap-1 rounded border border-clinical-border px-2.5 py-1 text-xs hover:bg-clinical-subtle disabled:opacity-40"
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border bg-clinical-subtle/60 text-clinical-muted">
                  <th className="px-4 py-2.5">Assignment</th>
                  <th className="px-4 py-2.5">Clinician</th>
                  <th className="px-4 py-2.5">Patient subject_id</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {assignments.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-4 text-center text-clinical-muted">
                      No patient assignments match the selected filter.
                    </td>
                  </tr>
                ) : (
                  assignments.map((a) => (
                    <tr key={a.assignment_id}>
                      <td className="px-4 py-2.5 font-mono">#{a.assignment_id}</td>
                      <td className="px-4 py-2.5">
                        <span className="font-semibold text-clinical-ink">
                          {a.doctor_full_name}
                        </span>{" "}
                        <span className="text-clinical-muted">({a.doctor_role})</span>
                      </td>
                      <td className="px-4 py-2.5 font-mono">{a.subject_id}</td>
                      <td className="px-4 py-2.5">
                        <Badge variant={a.is_active ? "teal" : "neutral"}>
                          {a.is_active ? "Active" : "Revoked"}
                        </Badge>
                      </td>
                      <td className="px-4 py-2.5">
                        <button
                          type="button"
                          onClick={() => void handleToggleAssignment(a)}
                          className="rounded border border-clinical-border px-2.5 py-1 text-[11px] hover:bg-clinical-subtle"
                        >
                          {a.is_active ? "Revoke" : "Restore"}
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </Card>
        </div>
      ) : null}

      {/* E. System Health */}
      {activeSection === "health" ? (
        <AdminSystemHealthPanel
          appHealth={appHealth}
          dbHealth={dbHealth}
          llmHealth={llmHealth}
          embHealth={embHealth}
          healthError={healthError}
          refreshing={healthRefreshing}
          onRefresh={() => void loadHealthTelemetry()}
        />
      ) : null}

      {/* F. AI & Retrieval Configuration */}
      {activeSection === "ai-retrieval" ? (
        <AdminAiRetrievalPanel
          appHealth={appHealth}
          dbHealth={dbHealth}
          llmHealth={llmHealth}
          embHealth={embHealth}
        />
      ) : null}

      {/* G. Security & Audit */}
      {activeSection === "security" && overview ? (
        <AdminSecurityAuditPanel
          overview={overview}
          summaryCounts={auditSummary}
          auditItems={auditItems}
          auditTotal={auditTotal}
          auditLoading={auditLoading}
          auditError={auditError}
          outcomeFilter={outcomeFilter}
          actionFilter={actionFilter}
          onOutcomeFilterChange={setOutcomeFilter}
          onActionFilterChange={setActionFilter}
          onRefreshAudit={() => void loadAuditData()}
          verification={verification}
          verifying={verifying}
          verifyError={verifyError}
          onVerifyChain={() => void handleVerifyChain()}
        />
      ) : null}

      {/* H. Research & Dataset Information */}
      {activeSection === "research" ? (
        <AdminResearchDatasetPanel
          appHealth={appHealth}
          dbHealth={dbHealth}
          embHealth={embHealth}
          totalPatients={totalPatients}
        />
      ) : null}
    </div>
  );
}
