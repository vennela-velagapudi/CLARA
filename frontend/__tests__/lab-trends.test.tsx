import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import { LabTrendChart } from "@/components/charts/LabTrendChart";
import { LabTrendsView } from "@/components/clinical/LabTrendsView";
import {
  getLabTestTrend,
  getPatientAdmissions,
  listLabTrends,
} from "@/lib/api/client";
import type { LabTestTrendResponse } from "@/lib/types/api";

jest.mock("@/lib/api/client", () => {
  const actual = jest.requireActual("@/lib/api/client");
  return {
    ...actual,
    getPatientAdmissions: jest.fn(),
    listLabTrends: jest.fn(),
    getLabTestTrend: jest.fn(),
  };
});

const mockedAdmissions = getPatientAdmissions as jest.MockedFunction<typeof getPatientAdmissions>;
const mockedCatalog = listLabTrends as jest.MockedFunction<typeof listLabTrends>;
const mockedTrend = getLabTestTrend as jest.MockedFunction<typeof getLabTestTrend>;

const BASE_TREND: LabTestTrendResponse = {
  subject_id: 50003,
  itemid: 50912,
  label: "Creatinine",
  fluid: "Blood",
  category: "Chemistry",
  total_measurements: 2,
  numeric_measurements: 2,
  missing_numeric_count: 0,
  duplicate_timestamp_count: 0,
  source_abnormal_count: 1,
  units_observed: ["mg/dL"],
  unit_consistency: "consistent",
  earliest_charttime: "2150-01-01T06:00:00",
  latest_charttime: "2150-01-02T06:00:00",
  earliest_valuenum: 1.0,
  latest_valuenum: 1.8,
  derived_absolute_delta: 0.8,
  derived_trend_direction: "increased",
  missing_data_notes: [],
  pagination: { total: 2, limit: 150, offset: 0, has_more: false },
  points: [
    {
      labevent_id: 101,
      subject_id: 50003,
      hadm_id: 90010,
      charttime: "2150-01-01T06:00:00",
      storetime: "2150-01-01T07:00:00",
      value: "1.0",
      valuenum: 1.0,
      valueuom: "mg/dL",
      ref_range_lower: 0.5,
      ref_range_upper: 1.2,
      source_abnormal_flag: null,
      derived_range_status: "within_source_ref_range",
      is_missing_numeric: false,
      has_duplicate_charttime: false,
      source_reference: "hosp_labevents:labevent_id=101",
    },
    {
      labevent_id: 102,
      subject_id: 50003,
      hadm_id: null,
      charttime: "2150-01-02T06:00:00",
      storetime: "2150-01-02T07:00:00",
      value: "1.8",
      valuenum: 1.8,
      valueuom: "mg/dL",
      ref_range_lower: 0.5,
      ref_range_upper: 1.2,
      source_abnormal_flag: "abnormal",
      derived_range_status: "above_source_ref_range",
      is_missing_numeric: false,
      has_duplicate_charttime: false,
      source_reference: "hosp_labevents:labevent_id=102",
    },
  ],
};

describe("LabTrendChart & LabTrendsView", () => {
  beforeEach(() => {
    jest.clearAllMocks();
  });

  it("renders a Recharts line chart container for consistent numeric trends", () => {
    render(<LabTrendChart trend={BASE_TREND} />);
    expect(screen.getByTestId("lab-trend-chart")).toBeInTheDocument();
    expect(screen.getByText(/Creatinine — Longitudinal Numeric Trend/i)).toBeInTheDocument();
  });

  it("suppresses the line chart when mixed units are detected", () => {
    render(
      <LabTrendChart
        trend={{
          ...BASE_TREND,
          unit_consistency: "mixed_units",
          units_observed: ["mg/dL", "umol/L"],
        }}
      />,
    );

    expect(screen.queryByTestId("lab-trend-chart")).not.toBeInTheDocument();
    expect(
      screen.getByText(/Continuous Trend Chart Suppressed — Mixed Units Detected/i),
    ).toBeInTheDocument();
  });

  it("renders explicit empty-chart notice when no numeric measurements exist", () => {
    render(
      <LabTrendChart
        trend={{
          ...BASE_TREND,
          numeric_measurements: 0,
          missing_numeric_count: 2,
          points: BASE_TREND.points.map((p) => ({
            ...p,
            valuenum: null,
            is_missing_numeric: true,
          })),
        }}
      />,
    );

    expect(screen.queryByTestId("lab-trend-chart")).not.toBeInTheDocument();
    expect(screen.getByText(/No Numeric Values Available to Plot/i)).toBeInTheDocument();
  });

  it("loads lab catalog and distinguishes source abnormal flags from derived range status", async () => {
    mockedAdmissions.mockResolvedValue({
      items: [],
      pagination: { total: 0, limit: 100, offset: 0, has_more: false },
    });
    mockedCatalog.mockResolvedValue({
      items: [
        {
          itemid: 50912,
          label: "Creatinine",
          fluid: "Blood",
          category: "Chemistry",
          measurement_count: 2,
          numeric_count: 2,
          source_abnormal_count: 1,
          earliest_charttime: "2150-01-01T06:00:00",
          latest_charttime: "2150-01-02T06:00:00",
          latest_value: "1.8",
          latest_valuenum: 1.8,
          latest_unit: "mg/dL",
        },
      ],
      pagination: { total: 1, limit: 200, offset: 0, has_more: false },
    });
    mockedTrend.mockResolvedValue(BASE_TREND);

    render(<LabTrendsView subjectId={50003} />);

    await waitFor(() => {
      expect(screen.getByTestId("lab-trend-chart")).toBeInTheDocument();
    });

    expect(screen.getByText("abnormal")).toBeInTheDocument();
    expect(screen.getByText(/Above reference range/i)).toBeInTheDocument();
    expect(screen.getByText(/Outpatient \/ unlinked/i)).toBeInTheDocument();
    expect(screen.queryByText(/MIMIC-IV/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/hosp_labevents/i)).not.toBeInTheDocument();
  });
});
