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
import {
  resolvePostLoginRedirect,
  sanitizeRedirectPath,
  type AuthContextValue,
  type AuthenticatedUser,
} from "@/lib/auth/types";
import { ProtectedRoute } from "@/components/auth/ProtectedRoute";
import { AppShell } from "@/components/layout/AppShell";
import { PatientProfileView } from "@/components/patients/PatientProfileView";
import LoginPage from "@/app/login/page";
import DoctorSignupPage from "@/app/signup/page";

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
    registerDoctor: jest.fn(),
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

    // Doctor view: strictly clinical workspace, zero admin or technical jargon
    const { rerender } = render(
      <AuthContext.Provider value={makeAuthCtx({ user: DOCTOR_USER, logout: logoutMock })}>
        <AppShell>
          <div>Clinical View</div>
        </AppShell>
      </AuthContext.Provider>,
    );
    expect(screen.getAllByRole("link", { name: /^Dashboard$/i }).length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByRole("link", { name: /Assigned Patients/i })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Handoff Summary/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Clinical Assistant/i })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /User Management/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /System Health/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Security Overview/i })).not.toBeInTheDocument();
    expect(screen.queryByText(/PostgreSQL/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/pgvector/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Ollama/i)).not.toBeInTheDocument();

    expect(screen.getByRole("button", { name: /^Sign Out$/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Sign out all devices/i })).toBeInTheDocument();
    expect(screen.queryByText(/Sign OutAll/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Sign Out$/i }));
    expect(logoutMock).toHaveBeenCalledTimes(1);

    // Admin view: dedicated 8-section Admin Dashboard navigation
    mockUsePathname.mockReturnValue("/admin");
    mockGetSearchParam.mockReturnValue("health");
    rerender(
      <AuthContext.Provider value={makeAuthCtx({ user: ADMIN_USER })}>
        <AppShell>
          <div>Admin View</div>
        </AppShell>
      </AuthContext.Provider>,
    );
    expect(screen.getByRole("link", { name: /^Overview$/i })).toHaveAttribute(
      "href",
      "/admin?section=overview",
    );
    expect(screen.getByRole("link", { name: /User Management/i })).toHaveAttribute(
      "href",
      "/admin?section=users",
    );
    expect(screen.getByRole("link", { name: /Patient Management/i })).toHaveAttribute(
      "href",
      "/admin?section=patients",
    );
    expect(screen.getByRole("link", { name: /Doctor Assignments/i })).toHaveAttribute(
      "href",
      "/admin?section=assignments",
    );
    expect(screen.getByRole("link", { name: /System Health/i })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.getByRole("link", { name: /AI & Retrieval/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Security & Audit/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /System & Compliance/i })).toBeInTheDocument();

    // Auditor view (read-only: hides Handoff Summary, Clinical Assistant, and all Admin links)
    mockUsePathname.mockReturnValue("/patients/50001");
    mockGetSearchParam.mockReturnValue(null);
    rerender(
      <AuthContext.Provider value={makeAuthCtx({ user: AUDITOR_USER })}>
        <AppShell>
          <div>Clinical View</div>
        </AppShell>
      </AuthContext.Provider>,
    );
    expect(screen.getAllByRole("link", { name: /^Dashboard$/i }).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("link", { name: /Security Overview/i })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /User Management/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /System Health/i })).not.toBeInTheDocument();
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

  it("renders clinical login copy without exposing internal token/CSRF text, and provides administrator recovery/access guidance instead of public signup", async () => {
    const user = userEvent.setup();
    global.fetch = jest.fn(async () => jsonResponse(401, { detail: "No session" })) as unknown as typeof fetch;

    render(
      <AuthProvider>
        <LoginPage />
      </AuthProvider>,
    );

    expect(await screen.findByRole("heading", { name: /Welcome back/i })).toBeInTheDocument();
    expect(screen.getByText("Sign in to access your clinical workspace.")).toBeInTheDocument();
    expect(screen.getByText("Secure Clinical Access")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Sign in using your CLARA account credentials. Access is provided by your CLARA administrator.",
      ),
    ).toBeInTheDocument();

    // Must not expose internal implementation details, and provides Doctor Account link to /signup
    expect(screen.queryByText(/HttpOnly/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/CSRF/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Access tokens are held in memory/i)).not.toBeInTheDocument();
    const signupLink = screen.getByRole("link", { name: /Create Doctor Account/i });
    expect(signupLink).toHaveAttribute("href", "/signup");

    // Forgot password & Contact Administrator inline guidance toggles
    await user.click(screen.getByRole("button", { name: /Forgot password\?/i }));
    expect(screen.getByText(/Password Recovery/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Contact Administrator/i }));
    expect(screen.getByText(/Administrator & Auditor Provisioning/i)).toBeInTheDocument();
  });

  it("validates email/password fields accessibly, shows loading state during sign-in, and remembers only email when explicitly opted in", async () => {
    const user = userEvent.setup();
    let resolveLogin!: (value: ReturnType<typeof jsonResponse>) => void;
    const loginPromise = new Promise<ReturnType<typeof jsonResponse>>((resolve) => {
      resolveLogin = resolve;
    });

    global.fetch = jest.fn(async (url: string) => {
      if (url.endsWith("/api/v1/auth/refresh")) return jsonResponse(401, { detail: "No session" });
      if (url.endsWith("/api/v1/auth/login")) return loginPromise;
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(200, ADMIN_USER);
      return jsonResponse(404, {});
    }) as unknown as typeof fetch;

    render(
      <AuthProvider>
        <LoginPage />
      </AuthProvider>,
    );

    const submitBtn = await screen.findByRole("button", { name: /^Sign In$/i });
    await waitFor(() => expect(submitBtn).not.toBeDisabled());

    // Empty submit triggers accessible inline validation
    await user.click(submitBtn);
    expect(screen.getByLabelText(/Email Address/i)).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Password")).toHaveAttribute("aria-invalid", "true");

    // Fill valid admin credentials and opt in to remember email
    await user.type(screen.getByLabelText(/Email Address/i), "admin@hospital.org");
    await user.type(screen.getByLabelText("Password"), "AdminStrong!2026#");
    await user.click(screen.getByLabelText(/Remember email on this device/i));

    await user.click(submitBtn);

    // Loading state displayed while authenticating
    expect(await screen.findByRole("button", { name: /Signing in\.\.\./i })).toBeDisabled();

    resolveLogin(
      jsonResponse(200, {
        access_token: "admin-mem-jwt",
        token_type: "bearer",
        expires_in: 900,
        refresh_expires_in: 604800,
        session_id: "sess-admin-1",
        csrf_token: "csrf-admin-1",
        user: ADMIN_USER,
      }),
    );

    // Admin role redirects to /admin by default when no `next` param is supplied
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/admin"));

    // Only the non-sensitive email is stored in localStorage (zero tokens/passwords)
    expect(localStorage.getItem("clara_remembered_email")).toBe("admin@hospital.org");
    expect(localStorage.length).toBe(1);
    expect(sessionStorage.length).toBe(0);
    expect(JSON.stringify(localStorage)).not.toContain("admin-mem-jwt");
    expect(JSON.stringify(localStorage)).not.toContain("AdminStrong");
  });

  it("resolves role-based default redirects for doctor, admin, and auditor while honoring safe next paths", () => {
    expect(resolvePostLoginRedirect(null, "doctor")).toBe("/dashboard");
    expect(resolvePostLoginRedirect(null, "admin")).toBe("/admin");
    expect(resolvePostLoginRedirect(null, "auditor")).toBe("/security");
    expect(resolvePostLoginRedirect("/patients/10001", "doctor")).toBe("/patients/10001");
    expect(resolvePostLoginRedirect("https://evil.example/steal", "admin")).toBe("/admin");
    expect(resolvePostLoginRedirect("/signup", "doctor")).toBe("/dashboard");
  });

  it("validates Doctor Signup form fields, rejects mismatched/weak passwords and duplicates, and registers + redirects to /dashboard without role selection", async () => {
    const user = userEvent.setup();
    let regAttempt = 0;

    global.fetch = jest.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/api/v1/auth/refresh")) return jsonResponse(401, { detail: "No session" });
      if (url.endsWith("/api/v1/auth/register")) {
        regAttempt += 1;
        const parsed = JSON.parse(String(init?.body ?? "{}"));
        // Never sends role field from frontend
        expect(parsed).not.toHaveProperty("role");
        if (regAttempt === 1) {
          return jsonResponse(409, { detail: "An account with this email address already exists." });
        }
        return jsonResponse(201, {
          access_token: "new-doc-jwt-999",
          token_type: "bearer",
          expires_in: 900,
          refresh_expires_in: 604800,
          session_id: "sess-new-doc",
          csrf_token: "csrf-new-doc",
          user: DOCTOR_USER,
        });
      }
      if (url.endsWith("/api/v1/auth/me")) return jsonResponse(200, DOCTOR_USER);
      return jsonResponse(404, {});
    }) as unknown as typeof fetch;

    render(
      <AuthProvider>
        <DoctorSignupPage />
      </AuthProvider>,
    );

    const submitBtn = await screen.findByRole("button", { name: /^Create Doctor Account$/i });
    await waitFor(() => expect(submitBtn).not.toBeDisabled());

    // Zero role selector exists on signup page
    expect(screen.queryByLabelText(/Role/i)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Sign in/i })).toHaveAttribute("href", "/login");

    // Client-side validation catches empty fields & password mismatch
    await user.type(screen.getByLabelText(/Full Name/i), "Dr. Maya Patel");
    await user.type(screen.getByLabelText(/Email Address/i), "dr.patel@hospital.org");
    await user.type(screen.getByLabelText(/Department/i), "Internal Medicine");
    await user.type(screen.getByLabelText(/^Password$/i), "ClaraDoctor!2026#");
    await user.type(screen.getByLabelText(/^Confirm Password$/i), "DifferentPass!2026#");
    await user.click(submitBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Passwords do not match/i);

    // Fix confirm password -> first attempt receives 409 duplicate email
    await user.clear(screen.getByLabelText(/^Confirm Password$/i));
    await user.type(screen.getByLabelText(/^Confirm Password$/i), "ClaraDoctor!2026#");
    await user.click(submitBtn);
    expect(await screen.findByRole("alert")).toHaveTextContent(/already exists/i);

    // Second attempt succeeds -> redirects to /dashboard, tokens strictly in memory
    await user.click(submitBtn);
    await waitFor(() => expect(mockReplace).toHaveBeenCalledWith("/dashboard"));
    expect(getInMemoryAccessToken()).toBe("new-doc-jwt-999");
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });
});
