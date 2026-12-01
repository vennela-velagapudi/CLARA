"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Cpu,
  FileText,
  HelpCircle,
  MessageSquareText,
  Send,
  TrendingUp,
} from "lucide-react";
import { ApiError, askPatientQuestion, getPatientAdmissions } from "@/lib/api/client";
import type { AdmissionItem, ClinicianAnswerResponse } from "@/lib/types/api";
import { Badge, Card, ErrorState, PageHeader } from "@/components/ui/Primitives";
import { EvidenceList } from "@/components/clinical/EvidenceList";
import {
  extractImportantAbnormals,
  filterDatasetNotices,
  stripInlineSourceRefs,
} from "@/components/clinical/assistant-format";
import { formatAdmissionTypeLabel } from "@/lib/utils/format";

interface QAEntry {
  id: string;
  question: string;
  askedAt: string;
  response: ClinicianAnswerResponse;
}

const SUGGESTED_QUESTIONS = [
  "Summarize this patient's hospital admissions and discharge outcomes.",
  "What diagnoses were recorded for this patient?",
  "What past hospital medications were ordered for this patient?",
  "What abnormal lab results or lab trends stand out?",
  "Did this patient have any ICU stays or procedures?",
  "Give me a quick clinical handoff overview for this patient.",
];

function AnswerStatusBadge({ status }: { status: ClinicianAnswerResponse["answer_status"] }) {
  if (status === "supported") {
    return (
      <Badge variant="teal">
        <CheckCircle2 className="h-3 w-3" />
        Evidence-grounded
      </Badge>
    );
  }
  if (status === "partially_supported") {
    return (
      <Badge variant="warn">
        <AlertTriangle className="h-3 w-3" />
        Partially confirmed
      </Badge>
    );
  }
  return <Badge variant="neutral">Not in chart</Badge>;
}

function GenerationModeBadge({ mode }: { mode: ClinicianAnswerResponse["generation_mode"] }) {
  if (mode === "ollama_local") {
    return (
      <Badge variant="teal">
        <Cpu className="h-3 w-3" />
        AI Summary
      </Badge>
    );
  }
  if (mode === "deterministic_fallback") {
    return (
      <Badge variant="warn">
        <FileText className="h-3 w-3" />
        Structured Summary
      </Badge>
    );
  }
  return null;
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
  const inFlightRef = useRef(false);

  useEffect(() => {
    getPatientAdmissions(subjectId, { limit: 100, offset: 0 })
      .then((res) => setAdmissions(res.items))
      .catch(() => setAdmissions([]));
  }, [subjectId]);

  async function submitQuestion(rawQuestion: string) {
    if (inFlightRef.current) return;

    const trimmed = rawQuestion.trim();
    if (trimmed.length < 3) {
      setValidationError("Please enter a clinical question of at least 3 characters.");
      return;
    }
    if (trimmed.length > 500) {
      setValidationError("Questions must be 500 characters or fewer.");
      return;
    }

    inFlightRef.current = true;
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
          : "Unable to process your question right now.",
      );
    } finally {
      inFlightRef.current = false;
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
        title={`Clinical Assistant — Patient #${subjectId}`}
        description="Ask plain-language questions about this patient's medical history and review supporting source records."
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
              Ask about Patient #{subjectId}
            </label>
            <div className="flex flex-wrap items-center gap-3">
              <select
                aria-label="Scope question to admission"
                value={selectedHadmId}
                onChange={(e) => setSelectedHadmId(e.target.value)}
                className="rounded-lg border border-clinical-border bg-white px-2.5 py-1.5 text-xs text-clinical-ink focus:border-clinical-accent focus:outline-none"
              >
                <option value="">All hospital visits</option>
                {admissions.map((adm) => (
                  <option key={adm.hadm_id} value={String(adm.hadm_id)}>
                    Visit #{adm.hadm_id} ({formatAdmissionTypeLabel(adm.admission_type)})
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
                Use AI summary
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
            placeholder="Example: What abnormal lab trends and diagnoses were recorded across hospital stays?"
            maxLength={500}
            className="w-full rounded-xl border border-clinical-border bg-clinical-bg/40 p-3 text-sm text-clinical-ink placeholder:text-clinical-muted focus:border-clinical-accent focus:bg-white focus:outline-none"
          />

          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-xs text-clinical-muted">
              {question.trim().length}/500 characters · Answers are limited to Patient #{subjectId}.
            </p>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-clinical-accent px-4 py-2 text-xs font-medium text-white transition hover:bg-clinical-accent-dark disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              {submitting ? "Reviewing chart..." : "Ask CLARA"}
            </button>
          </div>

          {validationError ? (
            <p role="alert" className="text-xs font-medium text-clinical-danger">
              {validationError}
            </p>
          ) : null}
        </form>

        {/* Suggested Questions */}
        <div className="mt-4 border-t border-clinical-border pt-4">
          <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-clinical-muted">
            <HelpCircle className="h-3.5 w-3.5 text-clinical-accent" />
            Suggested questions:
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
            Ask a question about Patient #{subjectId}
          </h2>
          <p className="mx-auto mt-1 max-w-lg text-xs leading-relaxed text-clinical-muted">
            Enter a question above or choose a suggested prompt. Responses highlight key findings,
            abnormal results, trends, and expandable supporting evidence.
          </p>
        </Card>
      ) : (
        <div className="space-y-5">
          {history.map((entry) => {
            const resp = entry.response;
            const cleanAnswer = stripInlineSourceRefs(resp.answer);
            const cleanFindings = resp.direct_database_facts
              .map(stripInlineSourceRefs)
              .filter(Boolean);
            const abnormalResults = extractImportantAbnormals(
              resp.evidence,
              resp.direct_database_facts,
            );
            const cleanTrends = resp.derived_observations
              .map(stripInlineSourceRefs)
              .filter(Boolean);
            const cleanNotes = filterDatasetNotices(resp.missing_or_unavailable_information);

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
                    {resp.hadm_id_filter ? (
                      <Badge variant="outline">Visit #{resp.hadm_id_filter}</Badge>
                    ) : null}
                  </div>
                </div>

                <div className="space-y-4 p-5">
                  {resp.fallback_reason ? (
                    <div className="rounded-lg border border-amber-200 bg-clinical-warn-soft/50 px-3.5 py-2 text-xs text-amber-950">
                      Showing a structured summary directly from the chart ({resp.fallback_reason}).
                    </div>
                  ) : null}

                  {/* Direct Answer */}
                  <div>
                    <h3 className="text-xs font-semibold uppercase tracking-wide text-clinical-muted">
                      Summary
                    </h3>
                    <p className="mt-1.5 whitespace-pre-line text-sm leading-relaxed text-clinical-ink">
                      {cleanAnswer}
                    </p>
                  </div>

                  {/* Relevant Findings & Observed Trends — render only when populated */}
                  {cleanFindings.length > 0 || cleanTrends.length > 0 ? (
                    <div
                      className={
                        cleanFindings.length > 0 && cleanTrends.length > 0
                          ? "grid gap-4 lg:grid-cols-2"
                          : "space-y-4"
                      }
                    >
                      {cleanFindings.length > 0 ? (
                        <div className="rounded-xl border border-clinical-border bg-clinical-bg/50 p-3.5">
                          <h4 className="text-xs font-semibold text-clinical-ink">
                            Key Findings ({cleanFindings.length})
                          </h4>
                          <ul className="mt-1.5 list-disc space-y-1.5 pl-4 text-xs leading-relaxed text-clinical-ink">
                            {cleanFindings.map((fact, idx) => (
                              <li key={idx}>{fact}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {cleanTrends.length > 0 ? (
                        <div className="rounded-xl border border-teal-200/80 bg-clinical-accent-soft/35 p-3.5">
                          <h4 className="flex items-center gap-1.5 text-xs font-semibold text-clinical-accent-dark">
                            <TrendingUp className="h-3.5 w-3.5" />
                            Observed Trends ({cleanTrends.length})
                          </h4>
                          <ul className="mt-1.5 list-disc space-y-1.5 pl-4 text-xs leading-relaxed text-clinical-ink">
                            {cleanTrends.map((obs, idx) => (
                              <li key={idx}>{obs}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}
                    </div>
                  ) : null}

                  {/* Important Abnormal Results */}
                  {abnormalResults.length > 0 ? (
                    <div className="rounded-xl border border-rose-200/90 bg-rose-50/45 p-3.5">
                      <h4 className="flex items-center gap-1.5 text-xs font-semibold text-rose-900">
                        <AlertTriangle className="h-3.5 w-3.5 text-rose-700" />
                        Notable Abnormal Results &amp; Alerts ({abnormalResults.length})
                      </h4>
                      <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs leading-relaxed text-rose-950">
                        {abnormalResults.map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  {/* Additional Clinical Notes (filtered to exclude any dataset boilerplate) */}
                  {cleanNotes.length > 0 ? (
                    <div className="rounded-xl border border-amber-200/80 bg-white p-3.5">
                      <h4 className="text-xs font-semibold text-clinical-warn">Important Note</h4>
                      <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-clinical-muted">
                        {cleanNotes.map((item, idx) => (
                          <li key={idx}>{item}</li>
                        ))}
                      </ul>
                    </div>
                  ) : null}

                  {/* Supporting Evidence */}
                  {resp.evidence.length > 0 || resp.cited_references.length > 0 ? (
                    <EvidenceList
                      evidence={resp.evidence}
                      citedReferences={resp.cited_references}
                      title="Supporting Evidence & Source Records"
                      defaultExpanded={false}
                    />
                  ) : null}
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
