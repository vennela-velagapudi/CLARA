"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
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
import { formatDateOnly, formatDateTime } from "@/lib/utils/format";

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
        setError("Invalid patient subject_id.");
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
              : "Unable to load patient profile from the CLARA backend.",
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
        <PageHeader title={`Patient ${subjectId}`} description="Loading longitudinal clinical profile..." />
        <LoadingSkeleton rows={5} />
      </div>
    );
  }

  if (accessDenied) {
    return (
      <div className="space-y-4">
        <PageHeader title={`Patient ${subjectId}`} />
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
                href="/patients"
                className="inline-flex items-center rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-900 hover:bg-rose-100"
              >
                Return to Authorized Patients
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
        <PageHeader title={`Patient ${subjectId}`} />
        <ErrorState
          title="Patient record unavailable"
          message={error ?? "Patient detail could not be retrieved."}
          onRetry={loadPatient}
        />
      </div>
    );
  }

  const c = detail.domain_counts;

  const navCards = [
    {
      title: "Clinical Timeline",
      desc: "Chronological view of admissions, ICU stays, transfers, services, procedures, and microbiology.",
      href: `/patients/${detail.subject_id}/timeline`,
      icon: <Clock className="h-5 w-5" />,
    },
    {
      title: "Laboratory Trends",
      desc: "Inspect time-series lab charts, reference ranges, source abnormal flags, and recent values.",
      href: `/patients/${detail.subject_id}/labs`,
      icon: <Activity className="h-5 w-5" />,
    },
    ...(isAuditor
      ? []
      : [
          {
            title: "Handoff Summary",
            desc: "Structured physician handoff brief separating database facts, LLM synthesis, and missing data.",
            href: `/patients/${detail.subject_id}/handoff`,
            icon: <ClipboardList className="h-5 w-5" />,
          },
          {
            title: "Clinical Assistant",
            desc: "Ask patient-scoped clinical questions grounded strictly in PostgreSQL records with citations.",
            href: `/patients/${detail.subject_id}/assistant`,
            icon: <MessageSquareText className="h-5 w-5" />,
          },
        ]),
  ];

  const domainTableRows = [
    { label: "Hospital Admissions", count: c.admissions },
    { label: "ICU Stays", count: c.icustays },
    { label: "ICD Diagnoses", count: c.diagnoses_icd },
    { label: "DRG Codes", count: c.drgcodes },
    { label: "Laboratory Events", count: c.labevents },
    { label: "Prescriptions (Historical)", count: c.prescriptions },
    { label: "eMAR Administrations", count: c.emar },
    { label: "Pharmacy Orders", count: c.pharmacy },
    { label: "ICD Procedures", count: c.procedures_icd },
    { label: "ICU Bedside Procedures", count: c.icu_procedureevents },
    { label: "Care-Unit Transfers", count: c.transfers },
    { label: "Service Handoffs", count: c.services },
    { label: "Microbiology Cultures", count: c.microbiologyevents },
    { label: "Outpatient Measurements (OMR)", count: c.omr },
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Patient #${detail.subject_id}`}
        description={`De-identified longitudinal profile · Gender: ${detail.gender} · Anchor Age: ${detail.anchor_age} · Anchor Year Group: ${detail.anchor_year_group}`}
        actions={
          <div className="flex flex-wrap gap-2">
            <Badge variant="teal">subject_id: {detail.subject_id}</Badge>
            <Badge variant={detail.dod ? "warn" : "neutral"}>
              DoD: {formatDateOnly(detail.dod)}
            </Badge>
          </div>
        }
      />

      {/* Primary stats */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Admissions"
          value={c.admissions}
          sublabel={`${c.icustays} ICU stay(s)`}
          icon={<HeartPulse className="h-4 w-4" />}
        />
        <StatCard
          label="Diagnoses"
          value={c.diagnoses_icd}
          sublabel={`${c.drgcodes} DRG code(s)`}
          icon={<Stethoscope className="h-4 w-4" />}
        />
        <StatCard
          label="Lab Measurements"
          value={c.labevents.toLocaleString()}
          sublabel={`${c.microbiologyevents} microbiology record(s)`}
          icon={<FlaskConical className="h-4 w-4" />}
        />
        <StatCard
          label="Medication Orders"
          value={c.prescriptions}
          sublabel={`${c.emar} eMAR · ${c.pharmacy} pharmacy`}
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

      {/* Demographics & Domain coverage */}
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="p-5 lg:col-span-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-clinical-ink">
              Structured Domain Coverage (PostgreSQL)
            </h2>
            <Badge variant="neutral">14 tracked tables</Badge>
          </div>
          <div className="mt-4 grid gap-2 sm:grid-cols-2">
            {domainTableRows.map((row) => (
              <div
                key={row.label}
                className="flex items-center justify-between rounded-lg border border-clinical-border/80 bg-clinical-bg/50 px-3 py-2 text-xs"
              >
                <span className="text-clinical-muted">{row.label}</span>
                <span
                  className={
                    row.count === 0
                      ? "font-mono text-clinical-muted"
                      : "font-mono font-semibold text-clinical-ink"
                  }
                >
                  {row.count.toLocaleString()}
                </span>
              </div>
            ))}
          </div>
        </Card>

        <Card className="p-5">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-clinical-warn" />
            <h2 className="text-sm font-semibold text-clinical-ink">Data Availability Notices</h2>
          </div>
          <ul className="mt-3 space-y-2 text-xs leading-relaxed text-clinical-muted">
            {detail.missing_data_notices.map((notice) => (
              <li
                key={notice}
                className="rounded-lg border border-amber-200/80 bg-amber-50/50 p-2.5 text-amber-950"
              >
                {notice}
              </li>
            ))}
          </ul>

          <div className="mt-4 border-t border-clinical-border pt-3 text-xs">
            <div className="flex items-center justify-between py-1">
              <span className="text-clinical-muted">Anchor Year</span>
              <span className="font-mono text-clinical-ink">{detail.anchor_year}</span>
            </div>
            <div className="flex items-center justify-between py-1">
              <span className="text-clinical-muted">Clinical Notes (`note/`)</span>
              <Badge variant="warn">Unavailable</Badge>
            </div>
          </div>
        </Card>
      </div>

      {/* Recent Admissions Snapshot */}
      <Card className="overflow-hidden">
        <div className="flex items-center justify-between border-b border-clinical-border px-5 py-3.5">
          <div className="flex items-center gap-2">
            <FileText className="h-4 w-4 text-clinical-accent" />
            <h2 className="text-sm font-semibold text-clinical-ink">
              Recent Hospital Admissions (Up to 5)
            </h2>
          </div>
          <Link
            href={`/patients/${detail.subject_id}/timeline`}
            className="text-xs font-medium text-clinical-accent hover:underline"
          >
            View full timeline
          </Link>
        </div>

        {admissions.length === 0 ? (
          <div className="p-5 text-xs text-clinical-muted">
            No hospital admissions recorded for this patient.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-clinical-border bg-clinical-subtle/60 text-clinical-muted">
                  <th className="px-4 py-2.5">hadm_id</th>
                  <th className="px-4 py-2.5">Type</th>
                  <th className="px-4 py-2.5">Admitted</th>
                  <th className="px-4 py-2.5">Discharged</th>
                  <th className="px-4 py-2.5">Disposition</th>
                  <th className="px-4 py-2.5">Reference</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-clinical-border">
                {admissions.map((a) => (
                  <tr key={a.hadm_id}>
                    <td className="px-4 py-2.5 font-mono font-medium text-clinical-ink">
                      {a.hadm_id}
                    </td>
                    <td className="px-4 py-2.5 text-clinical-ink">{a.admission_type}</td>
                    <td className="px-4 py-2.5 text-clinical-muted">{formatDateTime(a.admittime)}</td>
                    <td className="px-4 py-2.5 text-clinical-muted">{formatDateTime(a.dischtime)}</td>
                    <td className="px-4 py-2.5 text-clinical-muted">
                      {a.discharge_location ?? "Not recorded"}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-clinical-muted">
                      {a.source_reference}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {/* Dedicated Clinician-Owned Patient-Specific Chatbot (Phases 3D & 6C; hidden for read-only auditors) */}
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
