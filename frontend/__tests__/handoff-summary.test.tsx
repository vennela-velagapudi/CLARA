import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HandoffSummaryView } from "@/components/clinical/HandoffSummaryView";
import { getHandoffSummary } from "@/lib/api/client";
import type { HandoffSummaryResponse } from "@/lib/types/api";

jest.mock("@/lib/api/client", () => {
  const actual = jest.requireActual("@/lib/api/client");
  return {
    ...actual,
    getHandoffSummary: jest.fn(),
  };
});

const mockedHandoff = getHandoffSummary as jest.MockedFunction<typeof getHandoffSummary>;

const MOCK_HANDOFF: HandoffSummaryResponse = {
  subject_id: 50004,
  generation_mode: "deterministic_fallback",
  model_used: "llama3.2:latest",
  fallback_reason: "Local Ollama timed out; deterministic SQL summary returned.",
  notes_module_available: false,
  historical_medication_disclaimer:
    "Prescriptions represent historical inpatient orders and do not confirm active home medications.",
  dataset_limitations: [
    "No clinical notes module exists in MIMIC-IV Demo 2.2.",
  ],
  summary: {
    patient_overview: "Synthetic patient 50004 (F, anchor_age 60) with 1 recorded admission.",
    admission_history: ["hadm_id 91001: Emergency admission with home discharge."],
    diagnoses_and_codes: ["ICD-10 I10: Essential hypertension"],
    medication_history: ["Historical order: Synthetic Drug A 5 mg PO"],
    laboratory_history_and_changes: ["Creatinine rose from 1.0 to 1.6 mg/dL."],
    procedures: [],
    icu_stays: [],
    transfers_and_services: ["Service: MED"],
    missing_or_unavailable_information: ["No discharge summaries or radiology narratives exist."],
    derived_observations: ["Derived delta: Creatinine increased by +0.6 mg/dL."],
    cited_references: ["hosp_admissions:hadm_id=91001"],
  },
  database_facts_summary: {
    admissions: 1,
    diagnoses_icd: 1,
    prescriptions: 1,
  },
  evidence: [
    {
      source_table: "hosp_admissions",
      source_record_id: "91001",
      source_reference: "hosp_admissions:hadm_id=91001",
      subject_id: 50004,
      hadm_id: 91001,
      stay_id: null,
      event_time: "2150-05-01T09:00:00",
      description: "Emergency admission",
      value: null,
      unit: null,
      evidence_kind: "database_fact",
    },
  ],
};

describe("HandoffSummaryView", () => {
  beforeEach(() => {
    mockedHandoff.mockReset();
  });

  it("renders handoff sections, fallback notice, medication disclaimer, and expandable evidence", async () => {
    const user = userEvent.setup();
    mockedHandoff.mockResolvedValue(MOCK_HANDOFF);

    render(<HandoffSummaryView subjectId={50004} />);

    await waitFor(() => {
      expect(screen.getByText("Structured Summary")).toBeInTheDocument();
    });

    expect(
      screen.getByText(/Local Ollama timed out; deterministic SQL summary returned/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/do not confirm active home medications/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Laboratory Findings & Trends/i)).toBeInTheDocument();
    expect(screen.getByText(/Observed Trends/i)).toBeInTheDocument();
    expect(screen.getByText(/ICD-10 I10: Essential hypertension/i)).toBeInTheDocument();

    // Empty sections and dataset limitations are completely omitted from handoff view
    expect(screen.queryByText(/^ICU Stays$/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Procedures$/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/MIMIC-IV/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Dataset Limitations/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/no pgvector/i)).not.toBeInTheDocument();

    // Evidence starts collapsed and expands on click
    expect(screen.queryByText("hosp_admissions:hadm_id=91001")).not.toBeInTheDocument();
    const toggleBtn = screen.getByRole("button", {
      name: /Supporting Evidence & Source Records/i,
    });
    await user.click(toggleBtn);

    expect(screen.getByText("hosp_admissions:hadm_id=91001")).toBeInTheDocument();
    expect(screen.getByText(/^Cited$/i)).toBeInTheDocument();
  });
});
