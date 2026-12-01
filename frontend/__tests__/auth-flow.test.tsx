import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  clearInMemoryAuthTokens,
  configureAuthHandlers,
  getInMemoryAccessToken,
  getPatientDetail,
  refreshAuthSession,
  setInMemoryAuthTokens,
} from "@/lib/api/client";
import { AuthProvider } from "@/lib/auth/AuthProvider";
import { AuthContext } from "@/lib/auth/auth-context";
import { sanitizeRedirectPath, type AuthContextValue, type AuthenticatedUser } from "@/lib/auth/types";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { AppShell } from "@/components/layout/AppShell";
import { PatientProfileView } from "@/components/patients/PatientProfileView";
import LoginPage from "@/app/login/page";

const mockReplace = jest.fn();
const mockPush = jest.fn();
const mockUsePathname = jest.fn();
const mockGetSearchParam = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ replace: mockReplace, push: mockPush }),
  usePathname: () => mockUsePathname(),
  useSearchParams: () => ({ get: (key: string) => mockGetSearchParam(key) }),
}));

const DOCTOR_USER: AuthenticatedUser = {
  user_id: 10,
  email: "dr.patel@hospital.org",
  full_name: "Dr. Maya Patel",
  role: "doctor",
  department: "Internal Medicine",
  is_active: true,
  last_login_at: "2026-12-01T10:00:00Z",
  password_changed_at: null,
  created_at: "2026-12-01T09:00:00Z",
};

const ADMIN_USER: AuthenticatedUser = {
  ...DOCTOR_USER,
  user_id: 1,
  email: "admin@hospital.org",
  full_name: "System Admin",
  role: "admin",
  department: "Clinical Informatics",
};

const AUDITOR_USER: AuthenticatedUser = {
  ...DOCTOR_USER,
  user_id: 20,
  email: "auditor@hospital.org",
  full_name: "Alex Compliance",
  role: "auditor",
  department: "Compliance",
};

function jsonResponse(status: number, payload: unknown) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ "content-type": "application/json" }),
    json: async () => payload,
  };
}

function makeAuthCtx(overrides: Partial<AuthContextValue>): AuthContextValue {
  return {
    status: "authenticated",
    user: DOCTOR_USER,
    isAuthenticated: true,
    isLoading: false,
    sessionVersion: 1,
    sessionMessage: null,
    login: jest.fn(),
    logout: jest.fn().mockResolvedValue(undefined),
    logoutAll: jest.fn().mockResolvedValue(undefined),
    refreshSession: jest.fn().mockResolvedValue(true),
    clearSessionMessage: jest.fn(),
    ...overrides,
  };
}

describe("Phase 6D Frontend Authentication, Cookies, CSRF & RBAC", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    clearInMemoryAuthTokens();
    configureAuthHandlers({ onRefresh: null, onSessionExpired: null });
    localStorage.clear();
    sessionStorage.clear();
    mockReplace.mockReset();
    mockPush.mockReset();
    mockUsePathname.mockReset();
    mockGetSearchParam.mockReset();
    mockUsePathname.mockReturnValue("/login");
    mockGetSearchParam.mockReturnValue(null);
  });

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("sanitizes redirect paths to prevent open redirects", () => {
    expect(sanitizeRedirectPath("/patients/10001")).toBe("/patients/10001");
    expect(sanitizeRedirectPath("https://evil.example/phish")).toBe("/dashboard");
    expect(sanitizeRedirectPath("//evil.example/phish")).toBe("/dashboard");
    expect(sanitizeRedirectPath("/login")).toBe("/dashboard");
    expect(sanitizeRedirectPath(null)).toBe("/dashboard");
  });

  it("completes login, keeps tokens strictly in memory (never browser storage), and redirects safely", async () => {
    const user = userEvent.setup();
    mockGetSearchParam.mockReturnValue("/patients/10001");

    const fetchMock = jest.fn(async (url: string) => {
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse(401, { detail: "No session" });
      }
      if (url.endsWith("/api/v1/auth/login")) {
        return jsonResponse(200, {
          access_token: "in-memory-jwt-access-123",
          token_type: "bearer",
          expires_in: 900,
          refresh_expires_in: 604800,
          session_id: "sess-1",
          csrf_token: "csrf-abc",
          user: DOCTOR_USER,
        });
      }
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse(200, DOCTOR_USER);
      }
      return jsonResponse(404, { detail: "Not found" });
    });
    global.fetch = fetchMock as unknown as typeof fetch;

    render(
      <AuthProvider>
        <LoginPage />
      </AuthProvider>,
    );

    await waitFor(() => expect(screen.getByRole("button", { name: /^Sign In$/i })).not.toBeDisabled());

    await user.type(screen.getByLabelText(/Email Address/i), "dr.patel@hospital.org");
    await user.type(screen.getByLabelText("Password"), "ClaraClinician!2026#Secure");

    // Toggle show/hide password control
    const toggleBtn = screen.getByRole("button", { name: /Show password/i });
    await user.click(toggleBtn);
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "text");

    await user.click(screen.getByRole("button", { name: /^Sign In$/i }));

    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/patients/10001"));
    expect(getInMemoryAccessToken()).toBe("in-memory-jwt-access-123");
    // Verify ZERO tokens persisted in localStorage or sessionStorage
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it("displays clear invalid credentials (401) and locked account (423) messages on login", async () => {
    const user = userEvent.setup();
    let attempt = 0;

    const fetchMock = jest.fn(async (url: string) => {
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse(401, { detail: "No session" });
      }
      if (url.endsWith("/api/v1/auth/login")) {
        attempt += 1;
        if (attempt === 1) {
          return jsonResponse(401, { detail: "Invalid email or password." });
        }
        return jsonResponse(423, { detail: "Account is temporarily locked." });
      }
      return jsonResponse(404, {});
    });
    global.fetch = fetchMock as unknown as typeof fetch;

    render(
      <AuthProvider>
        <LoginPage />
      </AuthProvider>,
    );

    await waitFor(() => expect(screen.getByRole("button", { name: /^Sign In$/i })).not.toBeDisabled());

    await user.type(screen.getByLabelText(/Email Address/i), "dr.patel@hospital.org");
    await user.type(screen.getByLabelText("Password"), "WrongPass!123");
    await user.click(screen.getByRole("button", { name: /^Sign In$/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/Invalid email or password/i);

    await user.click(screen.getByRole("button", { name: /^Sign In$/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/temporarily locked/i);
  });

  it("restores clinician session on startup refresh and coalesces concurrent 401 refreshes with single retry and no loops", async () => {
    let refreshCalls = 0;
    let detailCalls = 0;

    const fetchMock = jest.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/auth/refresh")) {
        refreshCalls += 1;
        return jsonResponse(200, {
          access_token: `fresh-jwt-${refreshCalls}`,
          token_type: "bearer",
          expires_in: 900,
          refresh_expires_in: 604800,
          session_id: "sess-refreshed",
          csrf_token: "csrf-rotated",
          user: DOCTOR_USER,
        });
      }
      if (url.includes("/api/v1/patients/")) {
        detailCalls += 1;
        const authHeader = (init?.headers as Record<string, string> | undefined)?.Authorization;
        if (authHeader === "Bearer expired-jwt") {
          return jsonResponse(401, { detail: "Token expired" });
        }
        return jsonResponse(200, { subject_id: url.endsWith("/1") ? 1 : 2 });
      }
      return jsonResponse(404, {});
    });
    global.fetch = fetchMock as unknown as typeof fetch;

    setInMemoryAuthTokens("expired-jwt", "csrf-old");
    const onExpired = jest.fn();
    configureAuthHandlers({
      onRefresh: async () => (await refreshAuthSession()) !== null,
      onSessionExpired: onExpired,
    });

    // Two concurrent requests both receive 401 -> MUST trigger exactly ONE /auth/refresh and retry once each
    const [p1, p2] = await Promise.all([getPatientDetail(1), getPatientDetail(2)]);
    expect(p1.subject_id).toBe(1);
    expect(p2.subject_id).toBe(2);
    expect(refreshCalls).toBe(1);
    expect(detailCalls).toBe(4);
    expect(onExpired).not.toHaveBeenCalled();

    // Persistent 401 even after refresh MUST NOT loop infinitely
    const always401Fetch = jest.fn(async (url: string) => {
      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse(401, { detail: "Revoked" });
      }
      return jsonResponse(401, { detail: "Unauthorized" });
    });
    global.fetch = always401Fetch as unknown as typeof fetch;

    await expect(getPatientDetail(1)).rejects.toMatchObject({ status: 401 });
    expect(always401Fetch).toHaveBeenCalledTimes(2); // 1 initial + 1 refresh attempt (zero retry loops)
    expect(onExpired).toHaveBeenCalledTimes(1);
    expect(getInMemoryAccessToken()).toBeNull();
  });

  it("redirects unauthenticated users from ProtectedRoute and blocks disallowed roles", async () => {
    mockUsePathname.mockReturnValue("/patients/50001");

    const { rerender } = render(
      <AuthContext.Provider value={makeAuthCtx({ status: "unauthenticated", user: null, isAuthenticated: false })}>
        <ProtectedRoute>
          <div>Secret Clinical Data</div>
        </ProtectedRoute>
      </AuthContext.Provider>,
    );

    await waitFor(() =>
      expect(mockReplace).toHaveBeenCalledWith("/login?next=%2Fpatients%2F50001"),
    );
    expect(screen.queryByText("Secret Clinical Data")).not.toBeInTheDocument();

    // Doctor visiting admin-only route sees Access Restricted
    rerender(
      <AuthContext.Provider value={makeAuthCtx({ user: DOCTOR_USER })}>
        <ProtectedRoute allowedRoles={["admin"]}>
          <div>Admin Only Controls</div>
        </ProtectedRoute>
      </AuthContext.Provider>,
    );
    expect(screen.getByText(/Access Restricted/i)).toBeInTheDocument();
    expect(screen.queryByText("Admin Only Controls")).not.toBeInTheDocument();
  });

  it("renders role-aware navigation for doctor, admin, and auditor and triggers logout", async () => {
    const user = userEvent.setup();
    const logoutMock = jest.fn().mockResolvedValue(undefined);
    mockUsePathname.mockReturnValue("/patients/50001");

    // Doctor view
    const { rerender } = render(
      <AuthContext.Provider value={makeAuthCtx({ user: DOCTOR_USER, logout: logoutMock })}>
        <AppShell>
          <div>Clinical View</div>
        </AppShell>
      </AuthContext.Provider>,
    );
    expect(screen.getByRole("link", { name: /Assigned Patients/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Handoff Summary/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Clinical Assistant/i })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Admin Console/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Security Overview/i })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Sign Out/i }));
    expect(logoutMock).toHaveBeenCalledTimes(1);

    // Admin view
    rerender(
      <AuthContext.Provider value={makeAuthCtx({ user: ADMIN_USER })}>
        <AppShell>
          <div>Clinical View</div>
        </AppShell>
      </AuthContext.Provider>,
    );
    expect(screen.getByRole("link", { name: /All Patients/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Admin Console/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Security Overview/i })).toBeInTheDocument();

    // Auditor view (read-only: hides Handoff Summary, Clinical Assistant, and Admin Console)
    rerender(
      <AuthContext.Provider value={makeAuthCtx({ user: AUDITOR_USER })}>
        <AppShell>
          <div>Clinical View</div>
        </AppShell>
      </AuthContext.Provider>,
    );
    expect(screen.getByRole("link", { name: /Authorized Patients/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Security Overview/i })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Admin Console/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Handoff Summary/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Clinical Assistant/i })).not.toBeInTheDocument();
  });

  it("handles revoked patient assignment (403) gracefully and clears UI state when switching accounts", async () => {
    const fetchMock = jest.fn(async (url: string) => {
      if (url.includes("/api/v1/patients/90001")) {
        return jsonResponse(403, { detail: "You are not authorized to access this patient." });
      }
      return jsonResponse(404, {});
    });
    global.fetch = fetchMock as unknown as typeof fetch;

    const { rerender } = render(
      <AuthContext.Provider value={makeAuthCtx({ user: DOCTOR_USER, sessionVersion: 1 })}>
        <ProtectedRoute>
          <PatientProfileView subjectId={90001} />
        </ProtectedRoute>
      </AuthContext.Provider>,
    );

    expect(await screen.findByText(/Patient Access Denied/i)).toBeInTheDocument();
    expect(screen.getByText(/not authorized to access this patient/i)).toBeInTheDocument();

    // Switch to a second doctor account (new user_id + sessionVersion remounts cleanly with fresh fetch)
    const doc2: AuthenticatedUser = {
      ...DOCTOR_USER,
      user_id: 99,
      email: "dr.second@hospital.org",
      full_name: "Dr. Second",
    };
    const callsBeforeSwitch = fetchMock.mock.calls.length;
    rerender(
      <AuthContext.Provider value={makeAuthCtx({ user: doc2, sessionVersion: 2 })}>
        <ProtectedRoute>
          <PatientProfileView subjectId={90001} />
        </ProtectedRoute>
      </AuthContext.Provider>,
    );
    await waitFor(() => expect(fetchMock.mock.calls.length).toBeGreaterThan(callsBeforeSwitch));
  });
});
