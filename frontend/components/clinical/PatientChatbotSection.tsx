"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  Cpu,
  FileText,
  Loader2,
  MessageSquareText,
  RefreshCw,
  Send,
  ShieldCheck,
  Trash2,
  TrendingUp,
  UserRound,
} from "lucide-react";
import {
  ApiError,
  clearPatientChatHistory,
  getPatientChatHistory,
  sendPatientChatMessage,
} from "@/lib/api/client";
import { useOptionalAuth } from "@/lib/auth/auth-context";
import type { PatientChatMessageItem } from "@/lib/types/api";
import { Badge, Card, ErrorState, LoadingSkeleton } from "@/components/ui/Primitives";
import { EvidenceList } from "@/components/clinical/EvidenceList";
import {
  extractImportantAbnormals,
  filterDatasetNotices,
  stripInlineSourceRefs,
} from "@/components/clinical/assistant-format";
import { formatDateTime } from "@/lib/utils/format";

const STARTER_PROMPTS = [
  "What is this patient's medical history?",
  "How many hospital stays has this patient had?",
  "What are this patient's recorded diagnoses?",
  "What past hospital medications were ordered?",
  "What are the most recent lab results?",
  "How have the patient's lab values changed over time?",
  "Has this patient had any ICU stays?",
  "Were any procedures or microbiology cultures recorded?",
];

function StatusBadge({
  status,
}: {
  status: PatientChatMessageItem["answer_status"];
}) {
  if (!status) return null;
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

function ModeBadge({
  mode,
}: {
  mode: PatientChatMessageItem["generation_mode"];
}) {
  if (!mode) return null;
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

export function PatientChatbotSection({ subjectId }: { subjectId: number }) {
  const auth = useOptionalAuth();
  const activeUserId = auth?.user?.user_id ?? null;
  const [sessionId, setSessionId] = useState<number | null>(null);
  const [messages, setMessages] = useState<PatientChatMessageItem[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [input, setInput] = useState("");
  const [useLlm, setUseLlm] = useState(true);
  const [sending, setSending] = useState(false);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [sendError, setSendError] = useState<string | null>(null);
  const [lastFailedMessage, setLastFailedMessage] = useState<string | null>(null);

  const [confirmClearOpen, setConfirmClearOpen] = useState(false);
  const [clearing, setClearing] = useState(false);

  const inFlightRef = useRef(false);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const retryHistory = useCallback(() => {
    setReloadToken((n) => n + 1);
  }, []);

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(async () => {
      if (cancelled) return;
      setLoadingHistory(true);
      setHistoryError(null);
      setSendError(null);
      setLastFailedMessage(null);
      setConfirmClearOpen(false);
      setInput("");
      setMessages([]);
      setSessionId(null);

      try {
        const res = await getPatientChatHistory(subjectId);
        if (cancelled) return;
        setSessionId(res.session_id);
        setMessages(res.messages.filter((m) => m.subject_id === subjectId));
      } catch (err) {
        if (cancelled) return;
        setHistoryError(
          err instanceof ApiError
            ? err.status === 403
              ? "Access to this patient's chat was denied or your patient assignment was revoked."
              : err.message
            : "Unable to load this patient's chat conversation history.",
        );
      } finally {
        if (!cancelled) setLoadingHistory(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [subjectId, activeUserId, reloadToken]);

  useEffect(() => {
    if (
      messages.length > 0 &&
      bottomRef.current &&
      typeof bottomRef.current.scrollIntoView === "function"
    ) {
      bottomRef.current.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [messages.length]);

  async function handleSend(rawText: string) {
    if (inFlightRef.current) return;

    const trimmed = rawText.trim();
    if (trimmed.length < 3) {
      setValidationError("Enter at least 3 characters to ask CLARA about this patient.");
      return;
    }
    if (trimmed.length > 500) {
      setValidationError("Messages must be 500 characters or fewer.");
      return;
    }

    inFlightRef.current = true;
    setValidationError(null);
    setSendError(null);
    setLastFailedMessage(null);
    setSending(true);

    try {
      const turn = await sendPatientChatMessage(subjectId, {
        message: trimmed,
        use_llm: useLlm,
      });
      if (turn.subject_id !== subjectId) {
        throw new Error("Patient scope mismatch detected in chatbot response.");
      }
      setSessionId(turn.session_id);
      setMessages((prev) => [...prev, turn.user_message, turn.assistant_message]);
      setInput("");
    } catch (err) {
      setLastFailedMessage(trimmed);
      setSendError(
        err instanceof ApiError
          ? err.message
          : "Unable to generate a response right now.",
      );
    } finally {
      inFlightRef.current = false;
      setSending(false);
    }
  }

  function handleFormSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!sending) {
      void handleSend(input);
    }
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (!sending) {
        void handleSend(input);
      }
    }
  }

  async function handleConfirmClear() {
    setClearing(true);
    setSendError(null);
    try {
      await clearPatientChatHistory(subjectId);
      setMessages([]);
      setConfirmClearOpen(false);
    } catch (err) {
      setSendError(
        err instanceof ApiError
          ? err.message
          : "Unable to clear this patient's chat history.",
      );
    } finally {
      setClearing(false);
    }
  }

  return (
    <section aria-labelledby="patient-chatbot-heading" className="scroll-mt-20">
      <Card className="overflow-hidden">
        {/* Header */}
        <div className="flex flex-col gap-3 border-b border-clinical-border bg-clinical-surface px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-clinical-accent-soft text-clinical-accent">
              <MessageSquareText className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2
                  id="patient-chatbot-heading"
                  className="text-base font-semibold text-clinical-ink"
                >
                  Ask CLARA about this Patient
                </h2>
                <Badge variant="teal">Patient #{subjectId}</Badge>
                {sessionId !== null ? (
                  <Badge variant="outline">Conversation #{sessionId}</Badge>
                ) : null}
              </div>
              <p className="mt-0.5 text-xs text-clinical-muted">
                Private conversation dedicated to this patient&apos;s chart, with supporting
                evidence for each answer.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-2.5 py-1.5 text-xs text-clinical-ink">
              <input
                type="checkbox"
                checked={useLlm}
                onChange={(e) => setUseLlm(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-clinical-border accent-clinical-accent"
              />
              AI summary
            </label>

            {messages.length > 0 && !confirmClearOpen ? (
              <button
                type="button"
                onClick={() => setConfirmClearOpen(true)}
                disabled={clearing || sending}
                className="inline-flex items-center gap-1.5 rounded-lg border border-clinical-border bg-white px-2.5 py-1.5 text-xs font-medium text-clinical-muted transition hover:border-red-200 hover:bg-red-50 hover:text-clinical-danger disabled:opacity-50"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Clear Chat
              </button>
            ) : null}
          </div>
        </div>

        {/* Inline Clear Confirmation */}
        {confirmClearOpen ? (
          <div
            role="alertdialog"
            aria-label="Confirm clear chat history"
            className="flex flex-wrap items-center justify-between gap-3 border-b border-amber-200 bg-amber-50/80 px-5 py-3 text-xs text-amber-950"
          >
            <p className="font-medium">
              Clear all saved chat messages for Patient #{subjectId}? Other patients&apos; chat
              histories will remain untouched.
            </p>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setConfirmClearOpen(false)}
                disabled={clearing}
                className="rounded-lg border border-clinical-border bg-white px-3 py-1.5 font-medium text-clinical-ink hover:bg-clinical-subtle"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleConfirmClear()}
                disabled={clearing}
                className="inline-flex items-center gap-1.5 rounded-lg bg-clinical-danger px-3 py-1.5 font-medium text-white hover:opacity-90 disabled:opacity-50"
              >
                {clearing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                Confirm Clear
              </button>
            </div>
          </div>
        ) : null}

        {/* Conversation Feed */}
        <div className="max-h-[560px] space-y-4 overflow-y-auto bg-clinical-bg/55 p-4 sm:p-5">
          {/* Welcome Card */}
          <div className="rounded-xl border border-teal-200/80 bg-clinical-accent-soft/50 p-4 text-xs text-clinical-ink">
            <div className="flex items-start gap-2.5">
              <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-clinical-accent" />
              <div className="space-y-2">
                <p className="leading-relaxed">
                  <strong>Dedicated Chat for Patient #{subjectId}:</strong> Ask follow-up questions
                  in plain English. Every response is grounded strictly in this patient&apos;s chart
                  and saved privately for your account.
                </p>
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {STARTER_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      disabled={sending || loadingHistory}
                      onClick={() => void handleSend(prompt)}
                      className="rounded-lg border border-clinical-border bg-white px-2.5 py-1 text-left text-[11px] font-medium text-clinical-ink transition hover:border-clinical-accent hover:bg-clinical-accent-soft hover:text-clinical-accent-dark disabled:opacity-50"
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {loadingHistory ? (
            <LoadingSkeleton rows={3} />
          ) : historyError ? (
            <ErrorState
              title="Unable to load patient chat history"
              message={historyError}
              onRetry={retryHistory}
            />
          ) : messages.length === 0 ? (
            <div className="rounded-xl border border-dashed border-clinical-border bg-white/80 p-6 text-center text-xs text-clinical-muted">
              No messages yet for Patient #{subjectId}. Choose a starter question above or type your
              own question below.
            </div>
          ) : (
            <div className="space-y-4">
              {messages.map((msg) => {
                if (msg.role === "user") {
                  return (
                    <div key={msg.message_id} className="flex justify-end">
                      <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-clinical-accent px-4 py-3 text-sm text-white shadow-sm sm:max-w-[75%]">
                        <div className="mb-1 flex items-center justify-end gap-1.5 text-[11px] text-teal-100">
                          <span>Clinician</span>
                          <UserRound className="h-3 w-3" />
                        </div>
                        <p className="whitespace-pre-wrap leading-relaxed">{msg.content}</p>
                        <p className="mt-1.5 text-right text-[10px] text-teal-100/90">
                          {formatDateTime(msg.created_at)}
                        </p>
                      </div>
                    </div>
                  );
                }

                const cleanAnswer = stripInlineSourceRefs(msg.content);
                const cleanFindings = msg.direct_database_facts
                  .map(stripInlineSourceRefs)
                  .filter(Boolean);
                const abnormalResults = extractImportantAbnormals(
                  msg.evidence,
                  msg.direct_database_facts,
                );
                const cleanTrends = (msg.derived_observations ?? [])
                  .map(stripInlineSourceRefs)
                  .filter(Boolean);
                const cleanNotes = filterDatasetNotices(msg.missing_or_unavailable_information);

                return (
                  <div key={msg.message_id} className="flex justify-start">
                    <div className="w-full max-w-[95%] rounded-2xl rounded-tl-sm border border-clinical-border bg-white p-4 shadow-xs sm:max-w-[88%]">
                      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-clinical-border/80 pb-2.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="inline-flex items-center gap-1 text-xs font-semibold text-clinical-ink">
                            <Bot className="h-3.5 w-3.5 text-clinical-accent" />
                            CLARA
                          </span>
                          <StatusBadge status={msg.answer_status} />
                          <ModeBadge mode={msg.generation_mode} />
                        </div>
                        <span className="text-[10px] text-clinical-muted">
                          {formatDateTime(msg.created_at)}
                        </span>
                      </div>

                      {msg.fallback_reason ? (
                        <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50/70 px-3 py-1.5 text-[11px] text-amber-950">
                          Showing a structured summary directly from the chart ({msg.fallback_reason}).
                        </p>
                      ) : null}

                      {/* Direct Answer */}
                      <div className="mt-3">
                        <p className="whitespace-pre-line text-sm leading-relaxed text-clinical-ink">
                          {cleanAnswer}
                        </p>
                      </div>

                      {/* Key Findings */}
                      {cleanFindings.length > 0 ? (
                        <div className="mt-3 rounded-lg border border-clinical-border/80 bg-clinical-bg/50 p-3">
                          <p className="text-[11px] font-semibold uppercase tracking-wide text-clinical-muted">
                            Key Findings
                          </p>
                          <ul className="mt-1 list-disc space-y-1 pl-4 text-xs leading-relaxed text-clinical-ink">
                            {cleanFindings.slice(0, 6).map((fact, idx) => (
                              <li key={idx}>{fact}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {/* Notable Abnormal Results */}
                      {abnormalResults.length > 0 ? (
                        <div className="mt-2.5 rounded-lg border border-rose-200/80 bg-rose-50/45 p-2.5">
                          <p className="flex items-center gap-1 text-[11px] font-semibold text-rose-900">
                            <AlertTriangle className="h-3 w-3 text-rose-700" />
                            Notable Abnormal Results &amp; Alerts
                          </p>
                          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-rose-950">
                            {abnormalResults.map((item, idx) => (
                              <li key={idx}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {/* Observed Trends */}
                      {cleanTrends.length > 0 ? (
                        <div className="mt-2.5 rounded-lg border border-teal-200/80 bg-clinical-accent-soft/35 p-2.5">
                          <p className="flex items-center gap-1 text-[11px] font-semibold text-clinical-accent-dark">
                            <TrendingUp className="h-3 w-3" />
                            Observed Trends
                          </p>
                          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-xs text-clinical-ink">
                            {cleanTrends.map((obs, idx) => (
                              <li key={idx}>{obs}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {/* Clinical Notes (filtered to exclude dataset boilerplate) */}
                      {cleanNotes.length > 0 ? (
                        <div className="mt-2.5 rounded-lg border border-amber-200/80 bg-amber-50/40 p-2.5">
                          <p className="text-[11px] font-semibold text-clinical-warn">
                            Important Note
                          </p>
                          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[11px] text-clinical-muted">
                            {cleanNotes.map((note, idx) => (
                              <li key={idx}>{note}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}

                      {/* Supporting Evidence */}
                      {msg.evidence.length > 0 || msg.cited_references.length > 0 ? (
                        <div className="mt-3">
                          <EvidenceList
                            evidence={msg.evidence}
                            citedReferences={msg.cited_references}
                            title="Supporting Evidence & Source Records"
                            defaultExpanded={false}
                          />
                        </div>
                      ) : null}
                    </div>
                  </div>
                );
              })}
            </div>
          )}

          {sending ? (
            <div
              role="status"
              aria-label="Generating chatbot response"
              className="flex items-center gap-2.5 rounded-xl border border-teal-200 bg-white px-4 py-3 text-xs text-clinical-accent-dark shadow-xs"
            >
              <Loader2 className="h-4 w-4 animate-spin text-clinical-accent" />
              <span>Reviewing Patient #{subjectId}&apos;s records...</span>
            </div>
          ) : null}

          {sendError ? (
            <div
              role="alert"
              className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-red-200 bg-red-50/80 p-3.5 text-xs text-clinical-danger"
            >
              <div className="flex-1">
                <p className="font-semibold">Unable to send message</p>
                <p className="mt-0.5 text-red-900/85">{sendError}</p>
              </div>
              {lastFailedMessage ? (
                <button
                  type="button"
                  onClick={() => void handleSend(lastFailedMessage)}
                  disabled={sending}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-red-300 bg-white px-3 py-1.5 font-medium text-clinical-danger hover:bg-red-50"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Retry
                </button>
              ) : null}
            </div>
          ) : null}

          <div ref={bottomRef} />
        </div>

        {/* Message Composer */}
        <form
          onSubmit={handleFormSubmit}
          className="border-t border-clinical-border bg-clinical-surface p-4"
        >
          <label htmlFor="patient-chatbot-input" className="sr-only">
            Ask CLARA about Patient {subjectId}
          </label>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
            <textarea
              id="patient-chatbot-input"
              rows={2}
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                if (validationError) setValidationError(null);
              }}
              onKeyDown={handleKeyDown}
              disabled={sending || loadingHistory}
              maxLength={500}
              placeholder={`Ask about Patient #${subjectId} (Enter to send, Shift+Enter for new line)...`}
              className="w-full flex-1 resize-none rounded-xl border border-clinical-border bg-clinical-bg/50 px-3.5 py-2.5 text-sm text-clinical-ink placeholder:text-clinical-muted focus:border-clinical-accent focus:bg-white focus:outline-none disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={sending || loadingHistory}
              className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl bg-clinical-accent px-4 py-2.5 text-xs font-semibold text-white transition hover:bg-clinical-accent-dark disabled:opacity-50"
            >
              {sending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
              Send
            </button>
          </div>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-clinical-muted">
            <span>
              Dedicated to Patient #{subjectId} · Enter to send · Shift+Enter for new line
            </span>
            <span>{input.trim().length}/500</span>
          </div>
          {validationError ? (
            <p role="alert" className="mt-1.5 text-xs font-medium text-clinical-danger">
              {validationError}
            </p>
          ) : null}
        </form>
      </Card>
    </section>
  );
}
