"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  ClipboardList,
  Clock,
  FileText,
  FlaskConical,
  HeartPulse,
  MessageSquareText,
  Pill,
  ShieldAlert,
  Stethoscope,
} from "lucide-react";
import { ApiError, getPatientAdmissions, getPatientDetail } from "@/lib/api/client";
import { useOptionalAuth } from "@/lib/auth/auth-context";
import type { AdmissionItem, PatientDetailResponse } from "@/lib/types/api";
import {
  Badge,
  Card,
  ErrorState,
  LoadingSkeleton,
  PageHeader,
  StatCard,
} from "@/components/ui/Primitives";
import { PatientChatbotSection } from "@/components/clinical/PatientChatbotSection";
import {
  formatAdmissionTypeLabel,
  formatDateOnly,
  formatDateTime,
  formatDischargeLabel,
  formatGenderLabel,
} from "@/lib/utils/format";

export function PatientProfileView({ subjectId }: { subjectId: number }) {
  const auth = useOptionalAuth();
  const activeUserId = auth?.user?.user_id ?? null;
  const isAuditor = auth?.user?.role === "auditor";

  const [detail, setDetail] = useState<PatientDetailResponse | null>(null);
  const [admissions, setAdmissions] = useState<AdmissionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [accessDenied, setAccessDenied] = useState(false);

  const [reloadToken, setReloadToken] = useState(0);

  const loadPatient = useCallback(() => {
    setReloadToken((n) => n + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      if (!Number.isInteger(subjectId) || subjectId <= 0) {
        setError("Invalid patient ID.");
        setAccessDenied(false);
        setLoading(false);
        return;
      }
      setLoading(true);
      setError(null);
      setAccessDenied(false);
      setDetail(null);
      setAdmissions([]);
      try {
        const [det, admRes] = await Promise.all([
          getPatientDetail(subjectId),
          getPatientAdmissions(subjectId, { limit: 5, offset: 0 }),
        ]);
        if (cancelled) return;
        setDetail(det);
        setAdmissions(admRes.items);
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 403) {
          setAccessDenied(true);
          setError(
            err.message ||
              "You are not authorized to access this patient record, or your assignment was revoked.",
          );
        } else {
          setError(
            err instanceof ApiError
              ? err.message
              : "Unable to load patient profile right now.",
          );
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [subjectId, activeUserId, reloadToken]);

  if (loading) {
    return (
      <div className="space-y-4">
        <PageHeader title={`Patient #${subjectId}`} description="Loading patient profile..." />
        <LoadingSkeleton rows={5} />
      </div>
    );
  }

  if (accessDenied) {
    return (
      <div className="space-y-4">
        <PageHeader title={`Patient #${subjectId}`} />
        <Card className="border-rose-200 bg-rose-50/70 p-6">
          <div className="flex items-start gap-3">
            <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-rose-700" />
            <div className="space-y-2">
              <h2 className="text-base font-semibold text-rose-900">Patient Access Denied</h2>
              <p className="text-sm text-rose-800">
                {error ??
                  "You are not assigned to this patient, or your assignment has been revoked."}
              </p>
              <Link
                href="/dashboard"
                className="inline-flex items-center rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-900 hover:bg-rose-100"
              >
                Return to Dashboard
              </Link>
            </div>
          </div>
        </Card>
      </div>
    );
  }

  if (error || !detail) {
    return (
      <div className="space-y-4">
        <PageHeader title={`Patient #${subjectId}`} />
        <ErrorState
          title="Patient record unavailable"
          message={error ?? "Patient detail could not be loaded."}
          onRetry={loadPatient}
        />
      </div>
    );
  }

  const c = detail.domain_counts;
  const genderLabel = formatGenderLabel(detail.gender);

  const navCards = [
    {
      title: "Clinical Timeline",
      desc: "Review hospital visits, ICU stays, care team transfers, procedures, and microbiology results in chronological order.",
      href: `/patients/${detail.subject_id}/timeline`,
      icon: <Clock className="h-5 w-5" />,
    },
    {
      title: "Laboratory Trends",
      desc: "Track lab values over time, view reference ranges, and highlight abnormal results.",
      href: `/patients/${detail.subject_id}/labs`,
      icon: <Activity className="h-5 w-5" />,
    },
    ...(isAuditor
      ? []
      : [
          {
            title: "Handoff Summary",
            desc: "Read a concise, plain-English clinical handoff summary grounded in this patient's records.",
            href: `/patients/${detail.subject_id}/handoff`,
            icon: <ClipboardList className="h-5 w-5" />,
          },
          {
            title: "Clinical Assistant",
            desc: "Ask questions about this patient's history and review supporting source records.",
            href: `/patients/${detail.subject_id}/assistant`,
            icon: <MessageSquareText className="h-5 w-5" />,
          },
        ]),
  ];

  const populatedCategories = [
    { label: "Hospital Stays", count: c.admissions },
    { label: "ICU Stays", count: c.icustays },
    { label: "Diagnoses", count: c.diagnoses_icd },
    { label: "DRG Codes", count: c.drgcodes },
    { label: "Lab Results", count: c.labevents },
    { label: "Past Medication Orders", count: c.prescriptions },
    { label: "Medication Administrations", count: c.emar },
    { label: "Pharmacy Orders", count: c.pharmacy },
    { label: "Hospital Procedures", count: c.procedures_icd },
    { label: "ICU Procedures", count: c.icu_procedureevents },
    { label: "Care-Unit Transfers", count: c.transfers },
    { label: "Care Team Changes", count: c.services },
    { label: "Microbiology Cultures", count: c.microbiologyevents },
    { label: "Outpatient Measurements", count: c.omr },
  ].filter((row) => row.count > 0);

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Patient #${detail.subject_id}`}
        description={`${genderLabel} · Age ${detail.anchor_age}`}
        actions={
          <div className="flex flex-wrap gap-2">
            <Badge variant="teal">Patient #{detail.subject_id}</Badge>
            {detail.dod ? (
              <Badge variant="warn">Recorded Date of Death: {formatDateOnly(detail.dod)}</Badge>
            ) : null}
          </div>
        }
      />

      {/* Primary stats */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Hospital Stays"
          value={c.admissions}
          sublabel={c.icustays > 0 ? `${c.icustays} ICU ${c.icustays === 1 ? "stay" : "stays"}` : undefined}
          icon={<HeartPulse className="h-4 w-4" />}
        />
        <StatCard
          label="Diagnoses"
          value={c.diagnoses_icd}
          sublabel={c.drgcodes > 0 ? `${c.drgcodes} DRG ${c.drgcodes === 1 ? "code" : "codes"}` : undefined}
          icon={<Stethoscope className="h-4 w-4" />}
        />
        <StatCard
          label="Lab Results"
          value={c.labevents.toLocaleString()}
          sublabel={
            c.microbiologyevents > 0
              ? `${c.microbiologyevents} microbiology ${c.microbiologyevents === 1 ? "result" : "results"}`
              : undefined
          }
          icon={<FlaskConical className="h-4 w-4" />}
        />
        <StatCard
          label="Past Medication Orders"
          value={c.prescriptions}
          sublabel={
            c.emar > 0 || c.pharmacy > 0
              ? [
                  c.emar > 0 ? `${c.emar} administered` : null,
                  c.pharmacy > 0 ? `${c.pharmacy} pharmacy` : null,
                ]
                  .filter(Boolean)
                  .join(" · ")
              : undefined
          }
          icon={<Pill className="h-4 w-4" />}
        />
      </div>

      {/* Navigation cards to clinical views */}
      <div className="grid gap-4 md:grid-cols-2">
        {navCards.map((item) => (
          <Link key={item.href} href={item.href} className="group block">
            <Card className="h-full p-5 transition group-hover:border-clinical-accent group-hover:shadow-sm">
              <div className="flex items-start justify-between gap-3">
                <div className="rounded-lg bg-clinical-accent-soft p-2.5 text-clinical-accent">
                  {item.icon}
                </div>
                <ArrowRight className="h-4 w-4 text-clinical-muted transition group-hover:translate-x-0.5 group-hover:text-clinical-accent" />
              </div>
              <h2 className="mt-3 text-base font-semibold text-clinical-ink">{item.title}</h2>
              <p className="mt-1 text-xs leading-relaxed text-clinical-muted">{item.desc}</p>
            </Card>
          </Link>
        ))}
      </div>

      {/* Clinical Record Summary — omit empty categories */}
      {populatedCategories.length > 0 ? (
        <Card className="p-5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-clinical-ink">Clinical Records on File</h2>
            <Badge variant="neutral">{populatedCategories.length} categories</Badge>
          </div>
          <div className="mt-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {populatedCategories.map((row) => (
              <div
                key={row.label}
                className="flex items-center justify-between rounded-lg border border-clinical-border/80 bg-clinical-bg/50 px-3 py-2 text-xs"
              >
                <span className="text-clinical-muted">{row.label}</span>
                <span className="font-mono font-semibold text-clinical-ink">
                  {row.count.toLocaleString()}
                </span>
              </div>
            ))}
          </div>
        </Card>
      ) : null}

      {/* Recent Admissions Snapshot — omit if none */}
      {admissions.length > 0 ? (
        <Card className="overflow-hidden">
          <div className="flex items-center justify-between border-b border-clinical-border px-5 py-3.5">
            <div className="flex items-center gap-2">
              <FileText className="h-4 w-4 text-clinical-accent" />
              <h2 className="text-sm font-semibold text-clinical-ink">Recent Hospital Stays</h2>
            </div>
            <Link
              href={`/patients/${detail.subject_id}/timeline`}
              className="text-xs font-medium text-clinical-accent hover:underline"
            >
              View full timeline
            </Link>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border bg-clinical-subtle/60 text-clinical-muted">
                  <th className="px-4 py-2.5">Visit ID</th>
                  <th className="px-4 py-2.5">Admission Type</th>
                  <th className="px-4 py-2.5">Admitted</th>
                  <th className="px-4 py-2.5">Discharged</th>
                  <th className="px-4 py-2.5">Discharge Destination</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {admissions.map((a) => (
                  <tr key={a.hadm_id}>
                    <td className="px-4 py-2.5 font-mono font-medium text-clinical-ink">
                      #{a.hadm_id}
                    </td>
                    <td className="px-4 py-2.5 text-clinical-ink">
                      {formatAdmissionTypeLabel(a.admission_type)}
                    </td>
                    <td className="px-4 py-2.5 text-clinical-muted">
                      {formatDateTime(a.admittime)}
                    </td>
                    <td className="px-4 py-2.5 text-clinical-muted">
                      {formatDateTime(a.dischtime)}
                    </td>
                    <td className="px-4 py-2.5 text-clinical-muted">
                      {formatDischargeLabel(a.discharge_location)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : null}

      {/* Dedicated Clinician-Owned Patient-Specific Chatbot (hidden for read-only auditors) */}
      {!isAuditor ? (
        <PatientChatbotSection
          key={`${activeUserId ?? "local"}-${detail.subject_id}`}
          subjectId={detail.subject_id}
        />
      ) : (
        <Card className="p-4 text-xs text-clinical-muted">
          Read-only auditor view: clinical summary generation and patient chatbot interactions are
          restricted to authorized doctors and administrators.
        </Card>
      )}
    </div>
  );
}
