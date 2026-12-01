"use client";

import React, { useCallback, useEffect, useState } from "react";
import { RefreshCw, ShieldCheck, UserCheck, UserPlus, UserX, Users } from "lucide-react";
import {
  ApiError,
  activateAdminUser,
  createAdminAssignment,
  createAdminUser,
  deactivateAdminUser,
  getAdminOverview,
  listAdminAssignments,
  listAdminUsers,
  restoreAdminAssignment,
  revokeAdminAssignment,
  revokeAdminUserSessions,
} from "@/lib/api/client";
import type {
  AdminUserResponse,
  DoctorPatientAssignmentResponse,
  SecurityAccountOverviewResponse,
  UserRole,
} from "@/lib/types/api";
import {
  Badge,
  Card,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  StatCard,
} from "@/components/ui/Primitives";
import { useAuth } from "@/lib/auth/auth-context";

type AdminTab = "overview" | "accounts" | "assignments";

export function AdminConsoleView() {
  const { user: currentUser } = useAuth();
  const [tab, setTab] = useState<AdminTab>("overview");
  const [overview, setOverview] = useState<SecurityAccountOverviewResponse | null>(null);
  const [users, setUsers] = useState<AdminUserResponse[]>([]);
  const [assignments, setAssignments] = useState<DoctorPatientAssignmentResponse[]>([]);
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

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [ov, usr, asg] = await Promise.all([
        getAdminOverview(),
        listAdminUsers({ limit: 100, offset: 0 }),
        listAdminAssignments({ limit: 100, offset: 0 }),
      ]);
      setOverview(ov);
      setUsers(usr.items);
      setAssignments(asg.items);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Unable to load administrator console data.",
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (!cancelled) {
        await loadAll();
      }
    });
    return () => {
      cancelled = true;
    };
  }, [loadAll]);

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
      await loadAll();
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
        setActionNotice(`${target.email} deactivated (${res.revoked_sessions} session(s) revoked).`);
      } else {
        await activateAdminUser(target.user_id);
        setActionNotice(`${target.email} activated.`);
      }
      await loadAll();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to update account status.");
    }
  };

  const handleRevokeSessions = async (target: AdminUserResponse) => {
    setActionNotice(null);
    setActionError(null);
    try {
      const res = await revokeAdminUserSessions(target.user_id);
      setActionNotice(`Revoked ${res.revoked_sessions} active session(s) for ${target.email}.`);
      await loadAll();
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
    if (!Number.isInteger(doctorUserId) || doctorUserId <= 0 || !Number.isInteger(subjectId) || subjectId <= 0) {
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
      await loadAll();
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
        setActionNotice(`Restored assignment #${row.assignment_id} for patient #${row.subject_id}.`);
      }
      await loadAll();
    } catch (err) {
      setActionError(err instanceof ApiError ? err.message : "Unable to update assignment.");
    }
  };

  if (loading && !overview) {
    return (
      <div className="space-y-4">
        <PageHeader title="Administrator Console" description="Loading accounts and assignments..." />
        <LoadingSkeleton rows={5} />
      </div>
    );
  }

  if (error && !overview) {
    return (
      <div className="space-y-4">
        <PageHeader title="Administrator Console" />
        <ErrorState title="Admin console unavailable" message={error} onRetry={loadAll} />
      </div>
    );
  }

  const assignableUsers = users.filter((u) => u.is_active && (u.role === "doctor" || u.role === "auditor"));

  return (
    <div className="space-y-6">
      <PageHeader
        title="Administrator Console"
        description="Manage clinician accounts, active sessions, and patient-to-clinician assignments."
        actions={
          <div className="flex items-center gap-2">
            <Badge variant="teal">
              <ShieldCheck className="h-3 w-3" />
              Admin Only
            </Badge>
            <button
              type="button"
              onClick={() => void loadAll()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-3 py-1.5 text-xs font-medium text-clinical-ink hover:bg-clinical-subtle"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh
            </button>
          </div>
        }
      />

      <div className="flex flex-wrap gap-2 border-b border-clinical-border pb-2">
        {(
          [
            ["overview", "Overview"],
            ["accounts", `Clinician Accounts (${users.length})`],
            ["assignments", `Patient Assignments (${assignments.length})`],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
              tab === key
                ? "bg-clinical-accent text-white"
                : "border border-clinical-border bg-white text-clinical-ink hover:bg-clinical-subtle"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {actionNotice ? (
        <div role="status" className="rounded-lg border border-teal-200 bg-teal-50 px-3 py-2 text-xs text-teal-900">
          {actionNotice}
        </div>
      ) : null}
      {actionError ? (
        <div role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-900">
          {actionError}
        </div>
      ) : null}

      {tab === "overview" && overview ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard label="Total Accounts" value={overview.total_accounts} icon={<Users className="h-4 w-4" />} />
          <StatCard label="Active Accounts" value={overview.active_accounts} />
          <StatCard label="Inactive / Locked" value={`${overview.inactive_accounts} / ${overview.locked_accounts}`} />
          <StatCard label="Active Sessions" value={overview.active_sessions} />
        </div>
      ) : null}

      {tab === "accounts" ? (
        <div className="space-y-5">
          <Card className="p-5">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-clinical-ink">
              <UserPlus className="h-4 w-4 text-clinical-accent" />
              Create Clinician Account
            </h2>
            <form onSubmit={handleCreateUser} className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <input
                type="email"
                required
                placeholder="clinician@hospital.org"
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                className="rounded-lg border border-clinical-border px-3 py-2 text-xs"
              />
              <input
                type="text"
                required
                placeholder="Full name"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                className="rounded-lg border border-clinical-border px-3 py-2 text-xs"
              />
              <select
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
                placeholder="Department (optional)"
                value={newDepartment}
                onChange={(e) => setNewDepartment(e.target.value)}
                className="rounded-lg border border-clinical-border px-3 py-2 text-xs"
              />
              <input
                type="password"
                required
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
                  <th className="px-4 py-2.5">Clinician</th>
                  <th className="px-4 py-2.5">Role</th>
                  <th className="px-4 py-2.5">Department</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5">Sessions</th>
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
                      <td className="px-4 py-2.5 uppercase font-medium">{u.role}</td>
                      <td className="px-4 py-2.5 text-clinical-muted">{u.department ?? "—"}</td>
                      <td className="px-4 py-2.5">
                        <Badge variant={u.is_active ? "teal" : "danger"}>
                          {u.is_active ? "Active" : "Inactive"}
                        </Badge>
                      </td>
                      <td className="px-4 py-2.5 font-mono">{u.active_sessions}</td>
                      <td className="px-4 py-2.5">
                        <div className="flex flex-wrap gap-1.5">
                          <button
                            type="button"
                            disabled={isSelf && u.is_active}
                            onClick={() => void handleToggleActive(u)}
                            className="inline-flex items-center gap-1 rounded border border-clinical-border px-2 py-1 text-[11px] hover:bg-clinical-subtle disabled:opacity-40"
                          >
                            {u.is_active ? <UserX className="h-3 w-3" /> : <UserCheck className="h-3 w-3" />}
                            {u.is_active ? "Deactivate" : "Activate"}
                          </button>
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

      {tab === "assignments" ? (
        <div className="space-y-5">
          <Card className="p-5">
            <h2 className="text-sm font-semibold text-clinical-ink">Assign Patient to Clinician</h2>
            <form onSubmit={handleCreateAssignment} className="mt-4 grid gap-3 sm:grid-cols-3">
              <select
                required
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
                {assignments.map((a) => (
                  <tr key={a.assignment_id}>
                    <td className="px-4 py-2.5 font-mono">#{a.assignment_id}</td>
                    <td className="px-4 py-2.5">
                      <span className="font-semibold text-clinical-ink">{a.doctor_full_name}</span>{" "}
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
                ))}
              </tbody>
            </table>
          </Card>
        </div>
      ) : null}
    </div>
  );
}
