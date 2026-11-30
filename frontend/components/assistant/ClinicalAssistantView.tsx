"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Cpu,
  Database,
  HelpCircle,
  MessageSquareText,
  Send,
  ShieldAlert,
} from "lucide-react";
import { ApiError, askPatientQuestion, getPatientAdmissions } from "@/lib/api/client";
import type { AdmissionItem, ClinicianAnswerResponse } from "@/lib/types/api";
import {
  Badge,
  Card,
  DatasetLimitationsNotice,
  ErrorState,
  PageHeader,
} from "@/components/ui/Primitives";
import { EvidenceList } from "@/components/clinical/EvidenceList";

interface QAEntry {
  id: string;
  question: string;
  askedAt: string;
  response: ClinicianAnswerResponse;
}

const SUGGESTED_QUESTIONS = [
  "Summarize the patient's hospital admissions and discharge dispositions.",
  "What diagnoses and ICD codes were recorded for this patient?",
  "What historical prescriptions were ordered for this patient?",
  "What abnormal laboratory results or lab trends were recorded?",
  "Did this patient have any ICU stays or coded procedures?",
  "Provide a brief longitudinal handoff overview for a new attending doctor.",
];

function AnswerStatusBadge({ status }: { status: ClinicianAnswerResponse["answer_status"] }) {
  if (status === "supported") {
    return (
      <Badge variant="teal">
        <CheckCircle2 className="h-3 w-3" />
        Supported by DB evidence
      </Badge>
    );
  }
  if (status === "partially_supported") {
    return (
      <Badge variant="warn">
        <AlertTriangle className="h-3 w-3" />
        Partially supported
      </Badge>
    );
  }
  return (
    <Badge variant="danger">
      <ShieldAlert className="h-3 w-3" />
      Insufficient evidence
    </Badge>
  );
}

function GenerationModeBadge({ mode }: { mode: ClinicianAnswerResponse["generation_mode"] }) {
  if (mode === "ollama_local") {
    return (
      <Badge variant="teal">
        <Cpu className="h-3 w-3" />
        Local Ollama
      </Badge>
    );
  }
  if (mode === "deterministic_fallback") {
    return (
      <Badge variant="warn">
        <Database className="h-3 w-3" />
        Deterministic fallback
      </Badge>
    );
  }
  return (
    <Badge variant="neutral">
      <ShieldAlert className="h-3 w-3" />
      Evidence guard
    </Badge>
  );
}

export function ClinicalAssistantView({ subjectId }: { subjectId: number }) {
  const [admissions, setAdmissions] = useState<AdmissionItem[]>([]);
  const [selectedHadmId, setSelectedHadmId] = useState("");
  const [question, setQuestion] = useState("");
  const [useLlm, setUseLlm] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [requestError, setRequestError] = useState<string | null>(null);
  const [history, setHistory] = useState<QAEntry[]>([]);

  useEffect(() => {
    getPatientAdmissions(subjectId, { limit: 100, offset: 0 })
      .then((res) => setAdmissions(res.items))
      .catch(() => setAdmissions([]));
  }, [subjectId]);

  async function submitQuestion(rawQuestion: string) {
    const trimmed = rawQuestion.trim();
    if (trimmed.length < 3) {
      setValidationError("Please enter a clinical question of at least 3 characters.");
      return;
    }
    if (trimmed.length > 500) {
      setValidationError("Questions must be 500 characters or fewer.");
      return;
    }

    setValidationError(null);
    setRequestError(null);
    setSubmitting(true);

    try {
      const response = await askPatientQuestion(subjectId, {
        question: trimmed,
        hadm_id: selectedHadmId ? Number(selectedHadmId) : null,
        use_llm: useLlm,
      });
      const entry: QAEntry = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        question: trimmed,
        askedAt: new Date().toLocaleTimeString("en-US", {
          hour: "2-digit",
          minute: "2-digit",
          hour12: false,
        }),
        response,
      };
      setHistory((prev) => [entry, ...prev]);
      setQuestion("");
    } catch (err) {
      setRequestError(
        err instanceof ApiError
          ? err.message
          : "Unable to process clinician question against the local backend.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  function handleFormSubmit(e: React.FormEvent) {
    e.preventDefault();
    void submitQuestion(question);
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Clinical Assistant (Q&A) — Patient ${subjectId}`}
        description="Ask patient-scoped clinical questions backed strictly by PostgreSQL structured records and local Ollama inference, with explicit insufficient-evidence handling."
        actions={
          <Link
            href={`/patients/${subjectId}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-3 py-2 text-xs font-medium text-clinical-ink transition hover:bg-clinical-subtle"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Patient Profile
          </Link>
        }
      />

      {/* Question Input Card */}
      <Card className="p-5">
        <form onSubmit={handleFormSubmit} className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label htmlFor="clinician-question" className="text-sm font-semibold text-clinical-ink">
              Ask about Patient {subjectId}
            </label>
            <div className="flex flex-wrap items-center gap-3">
              <select
                aria-label="Scope question to admission"
                value={selectedHadmId}
                onChange={(e) => setSelectedHadmId(e.target.value)}
                className="rounded-lg border border-clinical-border bg-white px-2.5 py-1.5 text-xs text-clinical-ink focus:border-clinical-accent focus:outline-none"
              >
                <option value="">All admissions</option>
                {admissions.map((adm) => (
                  <option key={adm.hadm_id} value={String(adm.hadm_id)}>
                    hadm_id {adm.hadm_id} ({adm.admission_type})
                  </option>
                ))}
              </select>

              <label className="inline-flex items-center gap-2 text-xs text-clinical-ink">
                <input
                  type="checkbox"
                  checked={useLlm}
                  onChange={(e) => setUseLlm(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-clinical-border accent-clinical-accent"
                />
                Use local Ollama
              </label>
            </div>
          </div>

          <textarea
            id="clinician-question"
            rows={3}
            value={question}
            onChange={(e) => {
              setQuestion(e.target.value);
              if (validationError) setValidationError(null);
            }}
            placeholder="Example: What abnormal lab trends and diagnoses were recorded across admissions?"
            maxLength={500}
            className="w-full rounded-xl border border-clinical-border bg-clinical-bg/40 p-3 text-sm text-clinical-ink placeholder:text-clinical-muted focus:border-clinical-accent focus:bg-white focus:outline-none"
          />

          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs text-clinical-muted">
              {question.trim().length}/500 characters • Queries are strictly scoped to{" "}
              <code>subject_id={subjectId}</code>.
            </p>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-clinical-accent px-4 py-2 text-xs font-medium text-white transition hover:bg-clinical-accent-dark disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              {submitting ? "Retrieving & Answering..." : "Ask CLARA"}
            </button>
          </div>

          {validationError ? (
            <p role="alert" className="text-xs font-medium text-clinical-danger">
              {validationError}
            </p>
          ) : null}
        </form>

        {/* Suggested Supported Questions */}
        <div className="mt-4 border-t border-clinical-border pt-4">
          <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-clinical-muted">
            <HelpCircle className="h-3.5 w-3.5 text-clinical-accent" />
            Supported structured-record prompts (click to run):
          </p>
          <div className="flex flex-wrap gap-2">
            {SUGGESTED_QUESTIONS.map((sample) => (
              <button
                key={sample}
                type="button"
                disabled={submitting}
                onClick={() => void submitQuestion(sample)}
                className="rounded-lg border border-clinical-border bg-clinical-subtle/60 px-2.5 py-1.5 text-left text-xs text-clinical-ink transition hover:border-teal-300 hover:bg-clinical-accent-soft hover:text-clinical-accent-dark disabled:opacity-50"
              >
                {sample}
              </button>
            ))}
          </div>
          <p className="mt-2.5 text-[11px] text-clinical-muted">
            Note: Questions asking about discharge summaries, progress notes, radiology reports, or
            outpatient history will explicitly return an <code>insufficient_evidence</code> response
            because MIMIC-IV Demo 2.2 does not contain a clinical notes module.
          </p>
        </div>
      </Card>

      {requestError ? (
        <ErrorState title="Question request failed" message={requestError} />
      ) : null}

      {/* Answers History */}
      {history.length === 0 ? (
        <Card className="p-8 text-center">
          <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-clinical-accent-soft text-clinical-accent">
            <MessageSquareText className="h-5 w-5" />
          </div>
          <h2 className="text-sm font-semibold text-clinical-ink">
            Ready for patient-scoped clinical questions
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-xs leading-relaxed text-clinical-muted">
            Submit a question above or select one of the supported prompts. Every answer distinguishes
            direct database facts from derived observations and exposes traceable database evidence.
          </p>
        </Card>
      ) : (
        <div className="space-y-5">
          {history.map((entry) => {
            const resp = entry.response;
            return (
              <Card key={entry.id} className="overflow-hidden">
                <div className="border-b border-clinical-border bg-clinical-subtle/60 px-5 py-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-clinical-ink">{entry.question}</p>
                    <span className="text-[11px] text-clinical-muted">{entry.askedAt}</span>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-1.5">
                    <AnswerStatusBadge status={resp.answer_status} />
                    <GenerationModeBadge mode={resp.generation_mode} />
                    {resp.model_used ? (
                      <Badge variant="outline">Model: {resp.model_used}</Badge>
                    ) : null}
                    {resp.hadm_id_filter ? (
                      <Badge variant="outline">Scoped: hadm_id {resp.hadm_id_filter}</Badge>
                    ) : null}
                    {resp.routed_domains.map((domain) => (
                      <Badge key={domain} variant="neutral">
                        domain: {domain}
                      </Badge>
                    ))}
                  </div>
                </div>

                <div className="space-y-4 p-5">
                  {resp.answer_status === "insufficient_evidence" ? (
                    <div
                      role="status"
                      className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-clinical-warn-soft/70 px-4 py-3 text-xs text-amber-950"
                    >
                      <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-clinical-warn" />
                      <div>
                        <p className="font-semibold text-clinical-warn">
                          Insufficient Evidence in Available Structured Records
                        </p>
                        <p className="mt-0.5 leading-relaxed">
                          CLARA refused to speculate because the requested clinical data is missing
                          or unavailable in this patient&apos;s MIMIC-IV Demo 2.2 structured tables.
                        </p>
                      </div>
                    </div>
                  ) : null}

                  {resp.fallback_reason ? (
                    <div className="rounded-lg border border-amber-200 bg-clinical-warn-soft/50 px-3.5 py-2 text-xs text-amber-950">
                      <span className="font-semibold">Fallback notice:</span> {resp.fallback_reason}
                    </div>
                  ) : null}

                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-clinical-muted">
                      Answer
                    </h3>
                    <p className="mt-1.5 whitespace-pre-line text-sm leading-relaxed text-clinical-ink">
                      {resp.answer}
                    </p>
                  </div>

                  <div className="grid gap-4 lg:grid-cols-2">
                    <div className="rounded-xl border border-clinical-border bg-clinical-bg/50 p-3.5">
                      <h4 className="text-xs font-semibold text-clinical-ink">
                        Direct Database Facts ({resp.direct_database_facts.length})
                      </h4>
                      {resp.direct_database_facts.length === 0 ? (
                        <p className="mt-1.5 text-xs italic text-clinical-muted">
                          No direct structured facts retrieved for this question.
                        </p>
                      ) : (
                        <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-clinical-ink">
                          {resp.direct_database_facts.map((fact, idx) => (
                            <li key={idx}>{fact}</li>
                          ))}
                        </ul>
                      )}
                    </div>

                    <div className="rounded-xl border border-teal-200/80 bg-clinical-accent-soft/35 p-3.5">
                      <h4 className="text-xs font-semibold text-clinical-accent-dark">
                        Derived Observations ({resp.derived_observations.length})
                      </h4>
                      {resp.derived_observations.length === 0 ? (
                        <p className="mt-1.5 text-xs italic text-clinical-muted">
                          No derived observations generated.
                        </p>
                      ) : (
                        <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-clinical-ink">
                          {resp.derived_observations.map((obs, idx) => (
                            <li key={idx}>{obs}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>

                  {resp.missing_or_unavailable_information.length > 0 ? (
                    <div className="rounded-xl border border-amber-200/80 bg-white p-3.5">
                      <h4 className="text-xs font-semibold text-clinical-warn">
                        Missing or Unavailable Information
                      </h4>
                      <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-clinical-muted">
                        {resp.missing_or_unavailable_information.map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  <EvidenceList
                    evidence={resp.evidence}
                    citedReferences={resp.cited_references}
                    title="Evidence & Source References"
                    defaultExpanded={false}
                  />
                </div>
              </Card>
            );
          })}
        </div>
      )}

      <DatasetLimitationsNotice compact />
    </div>
  );
}
