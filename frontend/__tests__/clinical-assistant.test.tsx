import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ClinicalAssistantView } from "@/components/assistant/ClinicalAssistantView";
import { askPatientQuestion, getPatientAdmissions } from "@/lib/api/client";

jest.mock("@/lib/api/client", () => {
  const actual = jest.requireActual("@/lib/api/client");
  return {
    ...actual,
    getPatientAdmissions: jest.fn(),
    askPatientQuestion: jest.fn(),
  };
});

const mockedAdmissions = getPatientAdmissions as jest.MockedFunction<typeof getPatientAdmissions>;
const mockedAsk = askPatientQuestion as jest.MockedFunction<typeof askPatientQuestion>;

describe("ClinicalAssistantView", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockedAdmissions.mockResolvedValue({
      items: [],
      pagination: { total: 0, limit: 100, offset: 0, has_more: false },
    });
  });

  it("validates minimum question length before calling backend", async () => {
    const user = userEvent.setup();
    render(<ClinicalAssistantView subjectId={50005} />);

    const input = screen.getByLabelText(/Ask about Patient 50005/i);
    await user.type(input, "hi");
    await user.click(screen.getByRole("button", { name: /Ask CLARA/i }));

    expect(screen.getByRole("alert")).toHaveTextContent(/at least 3 characters/i);
    expect(mockedAsk).not.toHaveBeenCalled();
  });

  it("renders a supported grounded answer with expandable evidence references", async () => {
    const user = userEvent.setup();
    mockedAsk.mockResolvedValue({
      subject_id: 50005,
      hadm_id_filter: null,
      routed_domains: ["diagnoses"],
      answer_status: "supported",
      generation_mode: "ollama_local",
      model_used: "llama3.2:latest",
      fallback_reason: null,
      answer: "Recorded diagnoses include ICD-10 E11.9 during admission 92001.",
      direct_database_facts: ["hosp_diagnoses_icd: ICD-10 E11.9 (hadm_id 92001)"],
      derived_observations: ["1 diagnosis domain record matched."],
      missing_or_unavailable_information: [],
      cited_references: ["hosp_diagnoses_icd:hadm_id=92001:seq_num=1"],
      evidence: [
        {
          source_table: "hosp_diagnoses_icd",
          source_record_id: "92001:1",
          source_reference: "hosp_diagnoses_icd:hadm_id=92001:seq_num=1",
          subject_id: 50005,
          hadm_id: 92001,
          stay_id: null,
          event_time: null,
          description: "Type 2 diabetes mellitus without complications",
          value: "E11.9",
          unit: null,
          evidence_kind: "database_fact",
        },
      ],
      dataset_limitations: ["No clinical notes module exists."],
    });

    render(<ClinicalAssistantView subjectId={50005} />);

    const input = screen.getByLabelText(/Ask about Patient 50005/i);
    await user.type(input, "What diagnoses were recorded for this patient?");
    await user.click(screen.getByRole("button", { name: /Ask CLARA/i }));

    await waitFor(() => {
      expect(screen.getByText(/Supported by DB evidence/i)).toBeInTheDocument();
    });

    expect(
      screen.getByText(/Recorded diagnoses include ICD-10 E11\.9 during admission 92001/i),
    ).toBeInTheDocument();
    expect(screen.getByText("Local Ollama")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Evidence & Source References/i }));
    expect(screen.getByText("hosp_diagnoses_icd:hadm_id=92001:seq_num=1")).toBeInTheDocument();
  });

  it("renders a distinct insufficient-evidence notice when requested data is unavailable", async () => {
    const user = userEvent.setup();
    mockedAsk.mockResolvedValue({
      subject_id: 50005,
      hadm_id_filter: null,
      routed_domains: ["unsupported_clinical_notes"],
      answer_status: "insufficient_evidence",
      generation_mode: "insufficient_evidence_guard",
      model_used: null,
      fallback_reason: null,
      answer:
        "Insufficient evidence: discharge summaries and clinical notes are not available in MIMIC-IV Demo 2.2.",
      direct_database_facts: [],
      derived_observations: [],
      missing_or_unavailable_information: [
        "MIMIC-IV Clinical Database Demo 2.2 does not include the note/ module.",
      ],
      cited_references: [],
      evidence: [],
      dataset_limitations: ["No clinical notes module exists."],
    });

    render(<ClinicalAssistantView subjectId={50005} />);

    const input = screen.getByLabelText(/Ask about Patient 50005/i);
    await user.type(input, "What did the discharge summary say?");
    await user.click(screen.getByRole("button", { name: /Ask CLARA/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Insufficient Evidence in Available Structured Records/i),
      ).toBeInTheDocument();
    });

    expect(screen.getByText(/Evidence guard/i)).toBeInTheDocument();
    expect(
      screen.getByText(/does not include the note\/ module/i),
    ).toBeInTheDocument();
  });
});
