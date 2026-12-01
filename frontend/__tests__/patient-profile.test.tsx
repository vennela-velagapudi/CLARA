import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import { PatientProfileView } from "@/components/patients/PatientProfileView";
import {
  ApiError,
  getPatientAdmissions,
  getPatientChatHistory,
  getPatientDetail,
} from "@/lib/api/client";

jest.mock("@/lib/api/client", () => {
  const actual = jest.requireActual("@/lib/api/client");
  return {
    ...actual,
    getPatientDetail: jest.fn(),
    getPatientAdmissions: jest.fn(),
    getPatientChatHistory: jest.fn(),
  };
});

const mockedDetail = getPatientDetail as jest.MockedFunction<typeof getPatientDetail>;
const mockedAdmissions = getPatientAdmissions as jest.MockedFunction<typeof getPatientAdmissions>;
const mockedChatHistory = getPatientChatHistory as jest.MockedFunction<typeof getPatientChatHistory>;

describe("PatientProfileView", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockedChatHistory.mockResolvedValue({
      session_id: 1,
      subject_id: 50002,
      created_at: "2026-12-01T00:00:00Z",
      updated_at: "2026-12-01T00:00:00Z",
      message_count: 0,
      messages: [],
      dataset_limitations: [],
    });
  });

  it("shows loading skeleton initially and renders structured patient domains and admissions", async () => {
    mockedDetail.mockResolvedValue({
      subject_id: 50002,
      gender: "M",
      anchor_age: 71,
      anchor_year: 2152,
      anchor_year_group: "2017 - 2019",
      dod: null,
      domain_counts: {
        admissions: 1,
        icustays: 1,
        diagnoses_icd: 4,
        drgcodes: 1,
        labevents: 12,
        prescriptions: 3,
        emar: 2,
        pharmacy: 1,
        procedures_icd: 0,
        icu_procedureevents: 0,
        transfers: 2,
        services: 1,
        microbiologyevents: 0,
        omr: 0,
      },
      notes_module_available: false,
      missing_data_notices: [
        "No MIMIC-IV note/ module is available in this demo dataset.",
      ],
    });

    mockedAdmissions.mockResolvedValue({
      items: [
        {
          hadm_id: 90001,
          subject_id: 50002,
          admittime: "2152-03-01T08:00:00",
          dischtime: "2152-03-04T15:00:00",
          deathtime: null,
          admission_type: "EW EMER.",
          admission_location: "EMERGENCY ROOM",
          discharge_location: "HOME",
          insurance: "Medicare",
          language: "ENGLISH",
          marital_status: "MARRIED",
          race: "UNKNOWN",
          edregtime: null,
          edouttime: null,
          hospital_expire_flag: 0,
          is_edouttime_before_edregtime: false,
          source_reference: "hosp_admissions:hadm_id=90001",
        },
      ],
      pagination: { total: 1, limit: 5, offset: 0, has_more: false },
    });

    render(<PatientProfileView subjectId={50002} />);

    expect(screen.getByRole("status", { name: /Loading clinical data/i })).toBeInTheDocument();

    expect(await screen.findByRole("heading", { name: /Patient #50002/i })).toBeInTheDocument();
    expect(await screen.findByText(/Clinical Records on File/i)).toBeInTheDocument();
    expect(screen.getByText("#90001")).toBeInTheDocument();
    expect(screen.getByText("Emergency")).toBeInTheDocument();
    expect(screen.getByText("Home")).toBeInTheDocument();
    expect(screen.queryByText(/MIMIC-IV/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/note\//i)).not.toBeInTheDocument();
    expect(screen.queryByText(/PostgreSQL/i)).not.toBeInTheDocument();
    expect(screen.getByText("Ask CLARA about this Patient")).toBeInTheDocument();
  });

  it("displays an error state when patient detail returns 404", async () => {
    mockedDetail.mockRejectedValue(new ApiError("Patient not found", 404, "not_found"));
    mockedAdmissions.mockRejectedValue(new ApiError("Patient not found", 404, "not_found"));

    render(<PatientProfileView subjectId={999999} />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Patient not found");
    });
  });
});
