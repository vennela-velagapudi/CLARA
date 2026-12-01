import React from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AppShell } from "@/components/layout/AppShell";

const mockUsePathname = jest.fn();

jest.mock("next/navigation", () => ({
  usePathname: () => mockUsePathname(),
}));

describe("AppShell navigation and responsive drawer", () => {
  beforeEach(() => {
    mockUsePathname.mockReset();
  });

  it("renders a single Dashboard Workspace item, preserves Patient Review, and displays clean footer", () => {
    mockUsePathname.mockReturnValue("/dashboard");

    render(
      <AppShell>
        <div>Dashboard Content</div>
      </AppShell>,
    );

    expect(screen.getAllByText("CLARA").length).toBeGreaterThan(0);
    expect(screen.getByText("Workspace")).toBeInTheDocument();

    const mainNav = screen.getByRole("navigation", { name: /Main navigation/i });
    const dashboardLink = within(mainNav).getByRole("link", { name: /^Dashboard$/i });
    expect(dashboardLink).toHaveAttribute("href", "/dashboard");
    expect(dashboardLink).toHaveAttribute("aria-current", "page");

    // No separate Assigned Patients / Patients item under Workspace
    expect(within(mainNav).queryByRole("link", { name: /Assigned Patients/i })).not.toBeInTheDocument();
    expect(within(mainNav).queryByRole("link", { name: /^Patients$/i })).not.toBeInTheDocument();

    // Patient Review section remains unchanged
    expect(screen.getByText("Patient Review")).toBeInTheDocument();
    expect(
      screen.getByText("Select a patient from the directory to open clinical views."),
    ).toBeInTheDocument();
    expect(screen.getByText("Patient Profile")).toBeInTheDocument();
    expect(screen.getByText("Clinical Timeline")).toBeInTheDocument();
    expect(screen.getByText("Lab Trends")).toBeInTheDocument();
    expect(screen.getByText("Handoff Summary")).toBeInTheDocument();
    expect(screen.getByText("Clinical Assistant")).toBeInTheDocument();

    // Exact clean footer copy
    expect(
      screen.getByText("CLARA — Clinical Longitudinal Analysis and Retrieval Assistant"),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Local Research Environment").length).toBeGreaterThanOrEqual(1);

    expect(screen.getByText("Dashboard Content")).toBeInTheDocument();
  });

  it("displays all five patient-scoped navigation links and active indicator on patient routes", () => {
    mockUsePathname.mockReturnValue("/patients/50001/labs");

    render(
      <AppShell>
        <div>Labs Panel</div>
      </AppShell>,
    );

    expect(screen.getByText(/Patient 50001/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Patient Profile/i })).toHaveAttribute(
      "href",
      "/patients/50001",
    );
    expect(screen.getByRole("link", { name: /Clinical Timeline/i })).toHaveAttribute(
      "href",
      "/patients/50001/timeline",
    );
    expect(screen.getByRole("link", { name: /Lab Trends/i })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: /Handoff Summary/i })).toHaveAttribute(
      "href",
      "/patients/50001/handoff",
    );
    expect(screen.getByRole("link", { name: /Clinical Assistant/i })).toHaveAttribute(
      "href",
      "/patients/50001/assistant",
    );
  });

  it("opens and closes the responsive mobile navigation drawer", async () => {
    const user = userEvent.setup();
    mockUsePathname.mockReturnValue("/dashboard");

    render(
      <AppShell>
        <div>Directory</div>
      </AppShell>,
    );

    const openBtn = screen.getByRole("button", { name: /Open navigation menu/i });
    await user.click(openBtn);

    const closeBtn = screen.getByRole("button", { name: /Close navigation menu/i });
    expect(closeBtn).toBeInTheDocument();

    await user.click(closeBtn);
    expect(screen.queryByRole("button", { name: /Close navigation menu/i })).not.toBeInTheDocument();
  });
});
