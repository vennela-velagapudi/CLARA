import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { PatientChatbotSection } from "@/components/clinical/PatientChatbotSection";
import {
  ApiError,
  clearPatientChatHistory,
  getPatientChatHistory,
  sendPatientChatMessage,
} from "@/lib/api/client";
import type { PatientChatHistoryResponse, PatientChatTurnResponse } from "@/lib/types/api";

jest.mock("@/lib/api/client", () => {
  const actual = jest.requireActual("@/lib/api/client");
  return {
    ...actual,
    getPatientChatHistory: jest.fn(),
    sendPatientChatMessage: jest.fn(),
    clearPatientChatHistory: jest.fn(),
  };
});

const mockedGetHistory = getPatientChatHistory as jest.MockedFunction<typeof getPatientChatHistory>;
const mockedSend = sendPatientChatMessage as jest.MockedFunction<typeof sendPatientChatMessage>;
const mockedClear = clearPatientChatHistory as jest.MockedFunction<typeof clearPatientChatHistory>;

function makeHistory(
  subjectId: number,
  sessionId: number,
  messages: PatientChatHistoryResponse["messages"] = [],
): PatientChatHistoryResponse {
  return {
    session_id: sessionId,
    subject_id: subjectId,
    created_at: "2026-12-01T01:00:00Z",
    updated_at: "2026-12-01T01:00:00Z",
    message_count: messages.length,
    messages,
    dataset_limitations: ["MIMIC-IV Demo 2.2 has no clinical note/ module."],
  };
}

describe("PatientChatbotSection", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("switches chats cleanly between Patient 100 and Patient 101 and persists after remount", async () => {
    const p100History = makeHistory(100, 10, [
      {
        message_id: 1,
        session_id: 10,
        subject_id: 100,
        role: "user",
        content: "How many admissions has this patient had?",
        answer_status: null,
        generation_mode: null,
        model_used: null,
        fallback_reason: null,
        routed_domains: [],
        direct_database_facts: [],
        derived_observations: [],
        missing_or_unavailable_information: [],
        cited_references: [],
        evidence: [],
        created_at: "2026-12-01T01:05:00Z",
      },
      {
        message_id: 2,
        session_id: 10,
        subject_id: 100,
        role: "assistant",
        content: "Patient 100 has 2 hospital admissions recorded.",
        answer_status: "supported",
        generation_mode: "ollama_local",
        model_used: "llama3.2:latest",
        fallback_reason: null,
        routed_domains: ["admissions"],
        direct_database_facts: ["Admission hadm_id=10001 [admissions:10001]"],
        derived_observations: [],
        missing_or_unavailable_information: [],
        cited_references: ["admissions:10001"],
        evidence: [
          {
            source_table: "admissions",
            source_record_id: "10001",
            source_reference: "admissions:10001",
            subject_id: 100,
            hadm_id: 10001,
            stay_id: null,
            event_time: "2150-02-01T09:00:00",
            description: "EW EMER. admission",
            value: null,
            unit: null,
            evidence_kind: "database_fact",
          },
        ],
        created_at: "2026-12-01T01:05:01Z",
      },
    ]);

    const p101History = makeHistory(101, 11, [
      {
        message_id: 3,
        session_id: 11,
        subject_id: 101,
        role: "user",
        content: "What medications were prescribed?",
        answer_status: null,
        generation_mode: null,
        model_used: null,
        fallback_reason: null,
        routed_domains: [],
        direct_database_facts: [],
        derived_observations: [],
        missing_or_unavailable_information: [],
        cited_references: [],
        evidence: [],
        created_at: "2026-12-01T01:06:00Z",
      },
      {
        message_id: 4,
        session_id: 11,
        subject_id: 101,
        role: "assistant",
        content: "Patient 101 received Synthetic Drug Beta101.",
        answer_status: "supported",
        generation_mode: "deterministic_fallback",
        model_used: null,
        fallback_reason: null,
        routed_domains: ["medications"],
        direct_database_facts: ["Prescription Synthetic Drug Beta101"],
        derived_observations: [],
        missing_or_unavailable_information: [],
        cited_references: ["prescriptions:5002"],
        evidence: [],
        created_at: "2026-12-01T01:06:01Z",
      },
    ]);

    mockedGetHistory.mockImplementation(async (sid) =>
      sid === 100 ? p100History : p101History,
    );

    // Mount for Patient 100
    const { rerender, unmount } = render(<PatientChatbotSection subjectId={100} />);

    expect(
      await screen.findByText(/Patient 100 has 2 hospital admissions recorded/i),
    ).toBeInTheDocument();
    expect(screen.getByText("Ask CLARA about this Patient")).toBeInTheDocument();
    expect(screen.getByText("Patient #100")).toBeInTheDocument();
    expect(screen.queryByText(/Synthetic Drug Beta101/i)).not.toBeInTheDocument();

    // Switch to Patient 101 -> loads Patient 101's independent chat
    rerender(<PatientChatbotSection subjectId={101} />);

    expect(
      await screen.findByText(/Patient 101 received Synthetic Drug Beta101/i),
    ).toBeInTheDocument();
    expect(screen.getByText("Patient #101")).toBeInTheDocument();
    expect(
      screen.queryByText(/Patient 100 has 2 hospital admissions recorded/i),
    ).not.toBeInTheDocument();

    // Simulate page refresh (unmount + remount Patient 100) -> restores Patient 100 history
    unmount();
    render(<PatientChatbotSection subjectId={100} />);
    expect(
      await screen.findByText(/Patient 100 has 2 hospital admissions recorded/i),
    ).toBeInTheDocument();
  });

  it("supports Enter to send, displays citations and insufficient evidence, retries errors, and confirms Clear Chat", async () => {
    const user = userEvent.setup();
    mockedGetHistory.mockResolvedValue(makeHistory(100, 10, []));

    const turnResponse: PatientChatTurnResponse = {
      session_id: 10,
      subject_id: 100,
      user_message: {
        message_id: 21,
        session_id: 10,
        subject_id: 100,
        role: "user",
        content: "What did the discharge summary say?",
        answer_status: null,
        generation_mode: null,
        model_used: null,
        fallback_reason: null,
        routed_domains: [],
        direct_database_facts: [],
        derived_observations: [],
        missing_or_unavailable_information: [],
        cited_references: [],
        evidence: [],
        created_at: "2026-12-01T01:10:00Z",
      },
      assistant_message: {
        message_id: 22,
        session_id: 10,
        subject_id: 100,
        role: "assistant",
        content: "There are no discharge summaries or clinical notes on file for this patient.",
        answer_status: "insufficient_evidence",
        generation_mode: "insufficient_evidence_guard",
        model_used: null,
        fallback_reason: null,
        routed_domains: [],
        direct_database_facts: [],
        derived_observations: [],
        missing_or_unavailable_information: ["No note/ module exists in MIMIC-IV Demo 2.2."],
        cited_references: [],
        evidence: [],
        created_at: "2026-12-01T01:10:01Z",
      },
      dataset_limitations: [],
    };

    mockedSend
      .mockRejectedValueOnce(new ApiError("Temporary local error", 503, "database_error"))
      .mockResolvedValueOnce(turnResponse);

    mockedClear.mockResolvedValue({
      session_id: 10,
      subject_id: 100,
      cleared_messages_count: 2,
      status: "cleared",
    });

    render(<PatientChatbotSection subjectId={100} />);
    await screen.findByText(/No messages yet for Patient #100/i);

    const textarea = screen.getByLabelText(/Ask CLARA about Patient 100/i);
    await user.type(textarea, "What did the discharge summary say?{Enter}");

    // First call fails -> shows Retry button
    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(/Temporary local error/i);
    });

    // Retry succeeds -> renders natural response and hides dataset notices
    await user.click(screen.getByRole("button", { name: /Retry/i }));
    expect(
      await screen.findByText(/There are no discharge summaries or clinical notes on file for this patient/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/MIMIC-IV/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/note\/ module/i)).not.toBeInTheDocument();

    // Clear Chat with confirmation
    await user.click(screen.getByRole("button", { name: /Clear Chat/i }));
    expect(screen.getByRole("alertdialog")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Confirm Clear/i }));
    await waitFor(() => {
      expect(mockedClear).toHaveBeenCalledWith(100);
      expect(screen.getByText(/No messages yet for Patient #100/i)).toBeInTheDocument();
    });
  });
});
