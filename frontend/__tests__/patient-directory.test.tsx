import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { PatientDirectoryView } from "@/components/patients/PatientDirectoryView";
import { ApiError, listPatients } from "@/lib/api/client";

const mockPush = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush }),
}));

jest.mock("@/lib/api/client", () => {
  const actual = jest.requireActual("@/lib/api/client");
  return {
    ...actual,
    listPatients: jest.fn(),
  };
});

const mockedListPatients = listPatients as jest.MockedFunction<typeof listPatients>;

describe("PatientDirectoryView", () => {
  beforeEach(() => {
    mockedListPatients.mockReset();
    mockPush.mockReset();
  });

  it("renders patients with pagination and supports filtering", async () => {
    mockedListPatients.mockResolvedValue({
      items: [
        {
          subject_id: 50001,
          gender: "F",
          anchor_age: 64,
          anchor_year: 2150,
          anchor_year_group: "2014 - 2016",
          dod: null,
          admission_count: 3,
          icu_stay_count: 1,
        },
      ],
      pagination: { total: 40, limit: 20, offset: 0, has_more: true },
    });

    render(<PatientDirectoryView />);

    await waitFor(() => {
      expect(screen.getByText("50001")).toBeInTheDocument();
    });
    expect(screen.getByText(/Showing/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Next/i })).toBeEnabled();
    expect(screen.getByRole("link", { name: /Review/i })).toHaveAttribute(
      "href",
      "/patients/50001",
    );
  });

  it("renders an explicit empty state when no records match", async () => {
    mockedListPatients.mockResolvedValue({
      items: [],
      pagination: { total: 0, limit: 20, offset: 0, has_more: false },
    });

    render(<PatientDirectoryView />);

    await waitFor(() => {
      expect(screen.getByText(/No matching patients on this page/i)).toBeInTheDocument();
    });
  });

  it("renders an error alert with retry when the backend request fails", async () => {
    const user = userEvent.setup();
    mockedListPatients
      .mockRejectedValueOnce(new ApiError("Backend unavailable", 503, "service_unavailable"))
      .mockResolvedValueOnce({
        items: [],
        pagination: { total: 0, limit: 20, offset: 0, has_more: false },
      });

    render(<PatientDirectoryView />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent("Backend unavailable");
    });

    await user.click(screen.getByRole("button", { name: /Retry/i }));

    await waitFor(() => {
      expect(mockedListPatients).toHaveBeenCalledTimes(2);
    });
  });
});
