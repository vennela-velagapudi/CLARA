import React from "react";
import { render, screen } from "@testing-library/react";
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

  it("renders workspace links and breadcrumbs on the dashboard route", () => {
    mockUsePathname.mockReturnValue("/dashboard");

    render(
      <AppShell>
        <div>Dashboard Content</div>
      </AppShell>,
    );

    expect(screen.getAllByText("CLARA").length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: /Dashboard/i })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: /Patients/i })).toBeInTheDocument();
    expect(screen.getByText("Dashboard Content")).toBeInTheDocument();
  });

  it("displays patient-scoped navigation links and active indicator on patient routes", () => {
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
    mockUsePathname.mockReturnValue("/patients");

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
