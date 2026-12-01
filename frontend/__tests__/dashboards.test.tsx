import React from "react";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DashboardView } from "@/components/dashboard/DashboardView";
import { AdminConsoleView } from "@/components/admin/AdminConsoleView";
import { deriveOperationalStatuses } from "@/components/admin/AdminOperationsPanels";
import { AuthContext } from "@/lib/auth/auth-context";
import type { AuthContextValue, AuthenticatedUser } from "@/lib/auth/types";

const mockPush = jest.fn();
const mockReplace = jest.fn();
const mockGetSearchParam = jest.fn();

jest.mock("next/navigation", () => ({
  useRouter: () => ({ push: mockPush, replace: mockReplace }),
  useSearchParams: () => ({ get: (key: string) => mockGetSearchParam(key) }),
}));

const DOCTOR_USER: AuthenticatedUser = {
  user_id: 21,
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
  email: "admin@clara-hospital.org",
  full_name: "CLARA Administrator",
  role: "admin",
  department: "Clinical Informatics",
};

function makeAuthCtx(user: AuthenticatedUser): AuthContextValue {
  return {
    status: "authenticated",
    user,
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
  };
}

function jsonResponse(status: number, payload: unknown) {
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers({ "content-type": "application/json" }),
    json: async () => payload,
  };
}

const SAMPLE_APP_HEALTH = {
  status: "ok",
  service: "CLARA Backend API",
  version: "0.3.0",
  environment: "local",
  dataset: "MIMIC-IV Clinical Database Demo 2.2",
  notes_module_available: false,
  local_only_inference: true,
  external_llm_enabled: false,
};

const SAMPLE_DB_HEALTH = {
  status: "healthy",
  connected: true,
  database: "clara_db",
  server_version: "PostgreSQL 16.16 on x86_64",
  clinical_tables_expected: 22,
  clinical_tables_accessible: 22,
  pgvector: {
    available_on_server: true,
    available_version: "0.8.7",
    enabled_in_database: true,
    enabled_version: "0.8.7",
    clinical_embeddings_vector_column_type: "vector(768)",
    vector_search_ready: true,
    status_note: "pgvector HNSW index ready for cosine similarity queries.",
  },
  detail: "PostgreSQL is connected and all 22 clinical tables are accessible.",
};

const SAMPLE_LLM_ONLINE = {
  status: "healthy",
  provider: "ollama",
  base_url: "http://127.0.0.1:11434",
  reachable: true,
  configured_model: "llama3.2:latest",
  configured_model_available: true,
  configured_embedding_model: "nomic-embed-text:latest",
  configured_embedding_model_available: true,
  available_models: ["llama3.2:latest", "nomic-embed-text:latest"],
  deterministic_fallback_enabled: true,
  external_llm_enabled: false,
  detail: "Local Ollama reachable.",
};

const SAMPLE_EMBEDDINGS = {
  embedding_model: "nomic-embed-text:latest",
  embedding_dimension: 768,
  total_eligible: 38883,
  total_embedded: 38883,
  total_coverage_pct: 100.0,
  distinct_patients_covered: 100,
  notes_module_available: false,
  by_table: [
    {
      source_table: "admissions",
      eligible_count: 275,
      embedded_count: 275,
      distinct_patients: 100,
      coverage_pct: 100.0,
    },
    {
      source_table: "diagnoses_icd",
      eligible_count: 4506,
      embedded_count: 4506,
      distinct_patients: 100,
      coverage_pct: 100.0,
    },
  ],
};

function createAdminFetchMock(llmPayload = SAMPLE_LLM_ONLINE) {
  return jest.fn(async (url: string) => {
    if (url.endsWith("/api/v1/admin/overview")) {
      return jsonResponse(200, {
        total_accounts: 3,
        active_accounts: 3,
        inactive_accounts: 0,
        locked_accounts: 0,
        accounts_by_role: { admin: 1, doctor: 1, auditor: 1 },
        active_sessions: 2,
        auth_enabled: true,
        jwt_configured: true,
        rbac_enforced: true,
        patient_assignment_enforced: true,
      });
    }
    if (url.includes("/api/v1/admin/users/21/assignments")) {
      return jsonResponse(200, {
        items: [],
        pagination: { total: 100, limit: 1, offset: 0, has_more: true },
      });
    }
    if (url.includes("/api/v1/admin/users/30/assignments")) {
      return jsonResponse(200, {
        items: [],
        pagination: { total: 5, limit: 1, offset: 0, has_more: true },
      });
    }
    if (url.includes("/api/v1/admin/users")) {
      return jsonResponse(200, {
        items: [
          {
            user_id: 1,
            email: "admin@clara-hospital.org",
            full_name: "CLARA Administrator",
            role: "admin",
            department: "Clinical Informatics",
            is_active: true,
            failed_login_attempts: 0,
            is_locked: false,
            locked_until: null,
            last_login_at: "2026-12-01T10:00:00Z",
            password_changed_at: null,
            created_at: "2026-12-01T08:00:00Z",
            updated_at: "2026-12-01T10:00:00Z",
            active_sessions: 1,
          },
          {
            user_id: 21,
            email: "dr.patel@hospital.org",
            full_name: "Dr. Maya Patel",
            role: "doctor",
            department: "Internal Medicine",
            is_active: true,
            failed_login_attempts: 0,
            is_locked: false,
            locked_until: null,
            last_login_at: "2026-12-01T10:05:00Z",
            password_changed_at: null,
            created_at: "2026-12-01T09:00:00Z",
            updated_at: "2026-12-01T10:05:00Z",
            active_sessions: 1,
          },
          {
            user_id: 30,
            email: "auditor@hospital.org",
            full_name: "Alex Compliance",
            role: "auditor",
            department: "Compliance",
            is_active: true,
            failed_login_attempts: 0,
            is_locked: false,
            locked_until: null,
            last_login_at: null,
            password_changed_at: null,
            created_at: "2026-12-01T09:30:00Z",
            updated_at: "2026-12-01T09:30:00Z",
            active_sessions: 0,
          },
        ],
        pagination: { total: 3, limit: 100, offset: 0, has_more: false },
      });
    }
    if (url.includes("/api/v1/admin/assignments")) {
      return jsonResponse(200, {
        items: [
          {
            assignment_id: 501,
            doctor_user_id: 21,
            doctor_email: "dr.patel@hospital.org",
            doctor_full_name: "Dr. Maya Patel",
            doctor_role: "doctor",
            subject_id: 10000032,
            assigned_by_user_id: 1,
            assigned_at: "2026-12-01T09:00:00Z",
            revoked_at: null,
            is_active: true,
            created_at: "2026-12-01T09:00:00Z",
            updated_at: "2026-12-01T09:00:00Z",
          },
        ],
        pagination: { total: 105, limit: 25, offset: 0, has_more: true },
      });
    }
    if (url.includes("/api/v1/patients")) {
      return jsonResponse(200, {
        items: [
          {
            subject_id: 10000032,
            gender: "F",
            anchor_age: 52,
            anchor_year: 2180,
            anchor_year_group: "2014 - 2016",
            dod: null,
            admission_count: 4,
            icu_stay_count: 1,
          },
        ],
        pagination: { total: 100, limit: 20, offset: 0, has_more: true },
      });
    }
    if (url.endsWith("/health")) {
      return jsonResponse(200, SAMPLE_APP_HEALTH);
    }
    if (url.endsWith("/api/v1/health/database")) {
      return jsonResponse(200, SAMPLE_DB_HEALTH);
    }
    if (url.endsWith("/api/v1/health/llm")) {
      return jsonResponse(200, llmPayload);
    }
    if (url.endsWith("/api/v1/health/embeddings")) {
      return jsonResponse(200, SAMPLE_EMBEDDINGS);
    }
    if (url.endsWith("/api/v1/security/audit-logs/verify")) {
      return jsonResponse(200, {
        valid: true,
        checked_count: 42,
        latest_event_id: "evt-42",
        latest_event_hash: "abcdef1234567890abcdef1234567890",
        first_invalid_id: null,
        first_invalid_event_id: null,
        failure_reason: null,
        verified_at: "2026-12-01T11:00:00Z",
        chain_limitation_note: "Database-local SHA-256 chain verified.",
      });
    }
    if (url.includes("/api/v1/security/audit-logs")) {
      const isFailure = url.includes("auth.login.failure");
      const isDenied = url.includes("outcome=denied");
      const isRate = url.includes("security.rate_limit.exceeded");
      return jsonResponse(200, {
        items: [
          {
            id: 42,
            event_id: "evt-42",
            occurred_at: "2026-12-01T10:30:00Z",
            actor_user_id: 1,
            actor_role: "admin",
            action: "auth.login.success",
            resource_type: "auth_session",
            resource_id: "sess-1",
            subject_id: null,
            outcome: "success",
            http_status: 200,
            request_id: "req-1234567890ab",
            ip_address: "127.0.0.1",
            user_agent: "jest",
            details: {},
            previous_hash: "0000",
            event_hash: "abcdef1234567890",
          },
        ],
        pagination: {
          total: isFailure ? 3 : isDenied ? 2 : isRate ? 1 : 42,
          limit: 25,
          offset: 0,
          has_more: false,
        },
      });
    }
    return jsonResponse(404, { detail: "Not found" });
  });
}

describe("Doctor & Admin Dashboard Separation", () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    mockPush.mockReset();
    mockReplace.mockReset();
    mockGetSearchParam.mockReset();
    mockGetSearchParam.mockReturnValue(null);
  });

  afterEach(() => {
    global.fetch = originalFetch;
    jest.restoreAllMocks();
  });

  it("renders the unified Doctor Dashboard with Welcome, Patient Overview, Quick Lookup, Recent Patients, and Complete Directory on one page", async () => {
    const user = userEvent.setup();
    const recordedOpens: string[] = [];
    const tenMinutesAgo = new Date(Date.now() - 10 * 60 * 1000).toISOString();

    global.fetch = jest.fn(async (url: string, init?: RequestInit) => {
      if (url.includes("/api/v1/patients/recent")) {
        return jsonResponse(200, {
          items: [
            {
              activity_id: 1,
              subject_id: 10000084,
              gender: "M",
              anchor_age: 72,
              anchor_year: 2160,
              anchor_year_group: "2017 - 2019",
              dod: null,
              admission_count: 2,
              icu_stay_count: 0,
              last_opened_at: tenMinutesAgo,
            },
          ],
          total: 1,
        });
      }
      if (url.includes("/open") && init?.method === "POST") {
        recordedOpens.push(url);
        return jsonResponse(200, {
          activity_id: 2,
          subject_id: 10000032,
          gender: "F",
          anchor_age: 52,
          anchor_year: 2180,
          anchor_year_group: "2014 - 2016",
          dod: null,
          admission_count: 4,
          icu_stay_count: 1,
          last_opened_at: new Date().toISOString(),
        });
      }
      if (url.includes("/api/v1/patients")) {
        return jsonResponse(200, {
          items: [
            {
              subject_id: 10000032,
              gender: "F",
              anchor_age: 52,
              anchor_year: 2180,
              anchor_year_group: "2014 - 2016",
              dod: null,
              admission_count: 4,
              icu_stay_count: 1,
            },
          ],
          pagination: { total: 100, limit: 20, offset: 0, has_more: true },
        });
      }
      return jsonResponse(404, {});
    }) as unknown as typeof fetch;

    localStorage.clear();
    sessionStorage.clear();

    render(
      <AuthContext.Provider value={makeAuthCtx(DOCTOR_USER)}>
        <DashboardView />
      </AuthContext.Provider>,
    );

    // Section 1 — Welcome
    expect(await screen.findByText(/Welcome back, Dr\. Maya Patel/i)).toBeInTheDocument();
    expect(screen.getByText("Internal Medicine")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Review patient histories, monitor clinical trends and access evidence-grounded clinical assistance.",
      ),
    ).toBeInTheDocument();

    // Section 2 — Patient Overview (live backend total 100)
    const overviewSection = screen.getByRole("region", { name: /Patient Overview/i });
    expect(await within(overviewSection).findByText("100")).toBeInTheDocument();

    // Section 4 — Recently Opened Patients (personalized card + relative time)
    expect(await screen.findByText("Patient #10000084")).toBeInTheDocument();
    expect(screen.getByText(/Opened 10 minutes ago/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open Record/i })).toHaveAttribute(
      "href",
      "/patients/10000084",
    );

    // Section 5 — Complete Patient Directory integrated on the same page with plain-English columns
    const directoryTable = screen.getByRole("table");
    expect(within(directoryTable).getByText("Patient ID")).toBeInTheDocument();
    expect(within(directoryTable).getByText("Care Period")).toBeInTheDocument();
    expect(within(directoryTable).getByText("Recorded Death Date")).toBeInTheDocument();
    expect(within(directoryTable).getByText("10000032")).toBeInTheDocument();
    expect(within(directoryTable).getByText("2014 - 2016")).toBeInTheDocument();

    // Directory Review link records recent activity
    const reviewLink = screen.getByRole("link", { name: /Review/i });
    expect(reviewLink).toHaveAttribute("href", "/patients/10000032");
    await user.click(reviewLink);
    expect(recordedOpens.some((u) => u.endsWith("/api/v1/patients/10000032/open"))).toBe(true);

    // Quick Lookup validates invalid input and updates recent activity on valid ID
    await user.type(screen.getByLabelText(/Search patient by subject_id/i), "abc");
    await user.click(screen.getByRole("button", { name: /Open Patient/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/valid positive numeric/i);

    await user.clear(screen.getByLabelText(/Search patient by subject_id/i));
    await user.type(screen.getByLabelText(/Search patient by subject_id/i), "10000084");
    await user.click(screen.getByRole("button", { name: /Open Patient/i }));
    expect(mockPush).toHaveBeenCalledWith("/patients/10000084");
    expect(recordedOpens.some((u) => u.endsWith("/api/v1/patients/10000084/open"))).toBe(true);

    // Recent activity NEVER stored in browser storage
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);

    // Forbidden technical/admin information MUST NOT appear on Doctor Dashboard
    for (const forbidden of [
      /PostgreSQL/i,
      /pgvector/i,
      /Ollama/i,
      /MIMIC-IV/i,
      /API Version/i,
      /Structured Tables/i,
      /System Verification Status/i,
      /note\//i,
      /Deterministic Fallback/i,
    ]) {
      expect(screen.queryByText(forbidden)).not.toBeInTheDocument();
    }
  });

  it("shows the required empty state in Recently Opened Patients for a doctor with no opened records", async () => {
    global.fetch = jest.fn(async (url: string) => {
      if (url.includes("/api/v1/patients/recent")) {
        return jsonResponse(200, { items: [], total: 0 });
      }
      if (url.includes("/api/v1/patients")) {
        return jsonResponse(200, {
          items: [],
          pagination: { total: 100, limit: 20, offset: 0, has_more: false },
        });
      }
      return jsonResponse(404, {});
    }) as unknown as typeof fetch;

    render(
      <AuthContext.Provider value={makeAuthCtx(DOCTOR_USER)}>
        <DashboardView />
      </AuthContext.Provider>,
    );

    expect(
      await screen.findByText(
        "You haven't opened any patient records yet. Select a patient from the directory to get started.",
      ),
    ).toBeInTheDocument();
  });

  it("renders Admin Dashboard overview, doctor assignments, health, AI retrieval, security audit, and research sections from real API data", async () => {
    const user = userEvent.setup();
    global.fetch = createAdminFetchMock() as unknown as typeof fetch;

    // 1. Overview
    mockGetSearchParam.mockReturnValue("overview");
    const { rerender } = render(
      <AuthContext.Provider value={makeAuthCtx(ADMIN_USER)}>
        <AdminConsoleView />
      </AuthContext.Provider>,
    );

    expect(await screen.findByText(/Admin Dashboard — Overview/i)).toBeInTheDocument();
    expect(screen.getByText("Total Registered Users")).toBeInTheDocument();
    expect(screen.getByText("Total Patients in DB")).toBeInTheDocument();
    expect(screen.getByText("100")).toBeInTheDocument();
    expect(screen.getByText("105")).toBeInTheDocument();

    // 2. Doctor Assignments (per-clinician real count + demo policy)
    mockGetSearchParam.mockReturnValue("assignments");
    rerender(
      <AuthContext.Provider value={makeAuthCtx(ADMIN_USER)}>
        <AdminConsoleView />
      </AuthContext.Provider>,
    );
    expect(await screen.findByText(/Academic Demo Auto-Assignment Policy/i)).toBeInTheDocument();
    expect(screen.getByText("100 / 100")).toBeInTheDocument();
    expect(screen.getByText("5 / 100")).toBeInTheDocument();

    // 3. System Health
    mockGetSearchParam.mockReturnValue("health");
    rerender(
      <AuthContext.Provider value={makeAuthCtx(ADMIN_USER)}>
        <AdminConsoleView />
      </AuthContext.Provider>,
    );
    expect(await screen.findByText(/Live Service & Runtime Checks/i)).toBeInTheDocument();
    expect(screen.getAllByText(/llama3\.2:latest/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/nomic-embed-text:latest/i)).toBeInTheDocument();

    // 4. AI & Retrieval (truthful Hybrid Online)
    mockGetSearchParam.mockReturnValue("ai-retrieval");
    rerender(
      <AuthContext.Provider value={makeAuthCtx(ADMIN_USER)}>
        <AdminConsoleView />
      </AuthContext.Provider>,
    );
    expect(await screen.findByText(/Live Retrieval Pipeline Status/i)).toBeInTheDocument();
    expect(screen.getByText(/38,883 \/ 38,883 \(100\.0%\)/i)).toBeInTheDocument();

    // 5. Security & Audit + Hash Chain Verification
    mockGetSearchParam.mockReturnValue("security");
    rerender(
      <AuthContext.Provider value={makeAuthCtx(ADMIN_USER)}>
        <AdminConsoleView />
      </AuthContext.Provider>,
    );
    expect(await screen.findByText(/Tamper-Evident Security Audit Trail/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Verify Hash Chain/i }));
    expect(
      await screen.findByText(/Hash Chain Verified Intact \(42 events checked\)/i),
    ).toBeInTheDocument();

    // 6. System & Compliance Information (hides underlying dataset name/details)
    mockGetSearchParam.mockReturnValue("research");
    rerender(
      <AuthContext.Provider value={makeAuthCtx(ADMIN_USER)}>
        <AdminConsoleView />
      </AuthContext.Provider>,
    );
    expect(
      await screen.findByText(/Local Clinical Evaluation Environment — Not Approved for Production Clinical Care/i),
    ).toBeInTheDocument();
    expect(screen.getByText("22 / 22")).toBeInTheDocument();
    expect(screen.getByText("diagnoses_icd")).toBeInTheDocument();
    expect(screen.queryByText(/MIMIC-IV/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Demo 2\.2/i)).not.toBeInTheDocument();
  });

  it("derives truthful Degraded/Offline hybrid retrieval statuses when local Ollama is unreachable", () => {
    const online = deriveOperationalStatuses({
      appHealth: SAMPLE_APP_HEALTH,
      dbHealth: SAMPLE_DB_HEALTH,
      llmHealth: SAMPLE_LLM_ONLINE,
      embHealth: SAMPLE_EMBEDDINGS,
    });
    expect(online.sqlStatus).toBe("Online");
    expect(online.vectorStatus).toBe("Online");
    expect(online.hybridStatus).toBe("Online");

    const offlineOllama = deriveOperationalStatuses({
      appHealth: SAMPLE_APP_HEALTH,
      dbHealth: SAMPLE_DB_HEALTH,
      llmHealth: {
        ...SAMPLE_LLM_ONLINE,
        status: "unavailable",
        reachable: false,
        configured_model_available: false,
        configured_embedding_model_available: false,
      },
      embHealth: SAMPLE_EMBEDDINGS,
    });
    expect(offlineOllama.sqlStatus).toBe("Online");
    expect(offlineOllama.llmStatus).toBe("Offline");
    expect(offlineOllama.vectorStatus).toBe("Degraded");
    expect(offlineOllama.hybridStatus).toBe("Degraded");
  });
});
