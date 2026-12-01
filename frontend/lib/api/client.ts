/**
 * Centralized, strictly typed HTTP API client for CLARA FastAPI backend.
 *
 * Phase 6D Security Contract:
 * - Short-lived Bearer access token and double-submit CSRF token are held in memory ONLY
 *   (NEVER stored in localStorage or sessionStorage).
 * - Refresh tokens are managed exclusively via backend `HttpOnly` cookies (`credentials: "include"`).
 * - Implements single-flight refresh so concurrent HTTP 401 responses trigger at most one
 *   `POST /api/v1/auth/refresh` request, and retries eligible requests at most once.
 * - Never auto-retries login, logout, or refresh endpoints.
 */

import type {
  AdminAssignmentActionResponse,
  AdminCreateAssignmentRequest,
  AdminCreateUserRequest,
  AdminRevokeSessionsResponse,
  AdminUpdateUserRequest,
  AdminUserActionResponse,
  AdminUserResponse,
  AdmissionItem,
  AppHealthResponse,
  AuditChainVerificationResponse,
  AuditLogItemResponse,
  AuthSessionResponse,
  AuthenticatedUser,
  ClinicianAnswerResponse,
  ClinicianQuestionRequest,
  DatabaseHealthResponse,
  DiagnosisItem,
  DoctorPatientAssignmentResponse,
  EmbeddingCoverageResponse,
  HandoffSummaryResponse,
  LLMHealthResponse,
  LabCatalogItem,
  LabEventItem,
  LabRecentItem,
  LabTestTrendResponse,
  LogoutResponse,
  MedicationItem,
  PaginatedResponse,
  PatientChatClearResponse,
  PatientChatHistoryResponse,
  PatientChatMessageRequest,
  PatientChatTurnResponse,
  PatientDetailResponse,
  PatientSummaryItem,
  ProcedureItem,
  RecentPatientItem,
  RecentPatientsResponse,
  SecurityAccountOverviewResponse,
  TimelineEventItem,
} from "@/lib/types/api";

const CSRF_COOKIE_NAME = "clara_csrf_token";

let inMemoryAccessToken: string | null = null;
let inMemoryCsrfToken: string | null = null;
let inFlightRefreshPromise: Promise<AuthSessionResponse | null> | null = null;
let authRefreshHandler: (() => Promise<boolean>) | null = null;
let authSessionExpiredHandler: ((reason?: string) => void) | null = null;

export function getInMemoryAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function setInMemoryAuthTokens(
  accessToken: string | null,
  csrfToken?: string | null,
): void {
  inMemoryAccessToken = accessToken;
  if (csrfToken !== undefined) {
    inMemoryCsrfToken = csrfToken;
  }
}

export function clearInMemoryAuthTokens(): void {
  inMemoryAccessToken = null;
  inMemoryCsrfToken = null;
}

export function configureAuthHandlers(handlers: {
  onRefresh: (() => Promise<boolean>) | null;
  onSessionExpired: ((reason?: string) => void) | null;
}): void {
  authRefreshHandler = handlers.onRefresh;
  authSessionExpiredHandler = handlers.onSessionExpired;
}

function readCsrfCookie(): string | null {
  if (typeof document === "undefined" || !document.cookie) {
    return null;
  }
  const cookies = document.cookie.split(";");
  for (const raw of cookies) {
    const trimmed = raw.trim();
    if (trimmed.startsWith(`${CSRF_COOKIE_NAME}=`)) {
      return decodeURIComponent(trimmed.slice(CSRF_COOKIE_NAME.length + 1));
    }
  }
  return null;
}

function getEffectiveCsrfToken(): string | null {
  return inMemoryCsrfToken || readCsrfCookie();
}

function isNoRetryPath(path: string): boolean {
  const cleanPath = path.split("?")[0];
  return (
    cleanPath === "/api/v1/auth/login" ||
    cleanPath === "/api/v1/auth/refresh" ||
    cleanPath === "/api/v1/auth/logout" ||
    cleanPath === "/api/v1/auth/logout-all" ||
    cleanPath === "/health" ||
    cleanPath.startsWith("/api/v1/health/")
  );
}

function requiresCsrfHeader(path: string, method?: string): boolean {
  if (!method || method.toUpperCase() === "GET" || method.toUpperCase() === "HEAD") {
    return false;
  }
  const cleanPath = path.split("?")[0];
  return (
    cleanPath === "/api/v1/auth/refresh" ||
    cleanPath === "/api/v1/auth/logout" ||
    cleanPath === "/api/v1/auth/logout-all"
  );
}

export class ApiError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly devDetail: string | null;
  public readonly hint: string | null;

  constructor(
    message: string,
    status: number,
    code = "api_error",
    devDetail: string | null = null,
    hint: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.devDetail = devDetail;
    this.hint = hint;
  }
}

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL;
  return (configured && configured.trim() ? configured.trim() : "http://127.0.0.1:8000").replace(
    /\/+$/,
    "",
  );
}

function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") {
      search.set(key, String(value));
    }
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

interface RequestOptions {
  skipAuthHeader?: boolean;
  skipRefreshRetry?: boolean;
}

async function requestJson<T>(
  path: string,
  init?: RequestInit,
  options?: RequestOptions,
): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  let response: Response;

  const headers: Record<string, string> = {
    Accept: "application/json",
    ...(init?.body ? { "Content-Type": "application/json" } : {}),
  };

  if (init?.headers) {
    const incoming = new Headers(init.headers);
    incoming.forEach((value, key) => {
      headers[key] = value;
    });
  }

  if (!options?.skipAuthHeader && inMemoryAccessToken && !headers.Authorization) {
    headers.Authorization = `Bearer ${inMemoryAccessToken}`;
  }

  if (requiresCsrfHeader(path, init?.method)) {
    const csrf = getEffectiveCsrfToken();
    if (csrf && !headers["X-CSRF-Token"]) {
      headers["X-CSRF-Token"] = csrf;
    }
  }

  try {
    response = await fetch(url, {
      ...init,
      credentials: "include",
      headers,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      "Unable to reach the local CLARA backend API. Ensure FastAPI is running on the configured URL.",
      0,
      "network_error",
    );
  }

  // Handle expired access token with single-flight refresh + at most ONE retry
  if (
    response.status === 401 &&
    !options?.skipRefreshRetry &&
    !isNoRetryPath(path) &&
    authRefreshHandler !== null
  ) {
    const refreshed = await authRefreshHandler();
    if (refreshed) {
      return requestJson<T>(path, init, { ...options, skipRefreshRetry: true });
    }
    clearInMemoryAuthTokens();
    authSessionExpiredHandler?.("Your session expired or was revoked. Please sign in again.");
  } else if (response.status === 401 && options?.skipRefreshRetry && !isNoRetryPath(path)) {
    clearInMemoryAuthTokens();
    authSessionExpiredHandler?.("Your session is no longer active. Please sign in again.");
  }

  let body: unknown = null;
  const contentType = response.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    try {
      body = await response.json();
    } catch {
      body = null;
    }
  }

  if (!response.ok) {
    const errObj = body && typeof body === "object" ? (body as Record<string, unknown>) : null;
    const baseDetail =
      errObj && typeof errObj.detail === "string"
        ? errObj.detail
        : response.status === 401
          ? "Authentication required. Please sign in."
          : response.status === 403
            ? "You do not have permission to access this resource."
            : response.status === 404
              ? "The requested resource was not found."
              : response.status === 422
                ? "One or more request parameters are invalid."
                : response.status === 423
                  ? "This account is temporarily locked due to repeated failed sign-in attempts."
                  : response.status >= 500
                    ? "The CLARA backend reported a server error."
                    : `Request failed with HTTP ${response.status}.`;
    const devDetail = errObj && typeof errObj.dev_detail === "string" ? errObj.dev_detail : null;
    const hint = errObj && typeof errObj.hint === "string" ? errObj.hint : null;
    const isDev = process.env.NODE_ENV !== "production";
    const fullMessage =
      isDev && devDetail
        ? `${baseDetail} ${devDetail}${hint ? ` ${hint}` : ""}`
        : baseDetail;
    const code = errObj && typeof errObj.error === "string" ? errObj.error : `http_${response.status}`;
    throw new ApiError(fullMessage, response.status, code, devDetail, hint);
  }

  return body as T;
}

// --- Phase 6A & 6D Clinician Authentication ---

export async function loginClinician(
  email: string,
  password: string,
): Promise<AuthSessionResponse> {
  const data = await requestJson<AuthSessionResponse>(
    "/api/v1/auth/login",
    {
      method: "POST",
      body: JSON.stringify({ email, password }),
    },
    { skipAuthHeader: true, skipRefreshRetry: true },
  );
  setInMemoryAuthTokens(data.access_token, data.csrf_token);
  return data;
}

export async function registerDoctorAccount(payload: {
  full_name: string;
  email: string;
  password: string;
  department?: string | null;
}): Promise<AuthSessionResponse> {
  const data = await requestJson<AuthSessionResponse>(
    "/api/v1/auth/register",
    {
      method: "POST",
      body: JSON.stringify({
        full_name: payload.full_name,
        email: payload.email,
        password: payload.password,
        department: payload.department ?? null,
      }),
    },
    { skipAuthHeader: true, skipRefreshRetry: true },
  );
  setInMemoryAuthTokens(data.access_token, data.csrf_token);
  return data;
}

/**
 * Single-flight refresh backed by the HttpOnly refresh cookie + X-CSRF-Token header.
 * Simultaneous callers share the exact same in-flight refresh promise.
 */
export function refreshAuthSession(): Promise<AuthSessionResponse | null> {
  if (inFlightRefreshPromise) {
    return inFlightRefreshPromise;
  }

  inFlightRefreshPromise = (async () => {
    try {
      const data = await requestJson<AuthSessionResponse>(
        "/api/v1/auth/refresh",
        { method: "POST" },
        { skipAuthHeader: true, skipRefreshRetry: true },
      );
      setInMemoryAuthTokens(data.access_token, data.csrf_token);
      return data;
    } catch {
      clearInMemoryAuthTokens();
      return null;
    } finally {
      inFlightRefreshPromise = null;
    }
  })();

  return inFlightRefreshPromise;
}

export async function logoutClinician(): Promise<LogoutResponse | null> {
  try {
    return await requestJson<LogoutResponse>(
      "/api/v1/auth/logout",
      { method: "POST" },
      { skipRefreshRetry: true },
    );
  } finally {
    clearInMemoryAuthTokens();
  }
}

export async function logoutAllClinicianSessions(): Promise<LogoutResponse | null> {
  try {
    return await requestJson<LogoutResponse>(
      "/api/v1/auth/logout-all",
      { method: "POST" },
      { skipRefreshRetry: true },
    );
  } finally {
    clearInMemoryAuthTokens();
  }
}

export function getCurrentClinicianProfile(): Promise<AuthenticatedUser> {
  return requestJson<AuthenticatedUser>("/api/v1/auth/me");
}

export function changeClinicianPassword(payload: {
  current_password: string;
  new_password: string;
}): Promise<{ status: string; revoked_other_sessions: number; detail: string }> {
  return requestJson("/api/v1/auth/change-password", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// --- Phase 6B & 6C Admin Account, Assignment & Security Metadata ---

export function getAdminOverview(): Promise<SecurityAccountOverviewResponse> {
  return requestJson<SecurityAccountOverviewResponse>("/api/v1/admin/overview");
}

export function getSecurityOverview(): Promise<SecurityAccountOverviewResponse> {
  return requestJson<SecurityAccountOverviewResponse>("/api/v1/security/overview");
}

export function listAuditLogs(params?: {
  limit?: number;
  offset?: number;
  actor_user_id?: number | null;
  action?: string | null;
  outcome?: string | null;
  resource_type?: string | null;
  subject_id?: number | null;
  request_id?: string | null;
  start_time?: string | null;
  end_time?: string | null;
}): Promise<PaginatedResponse<AuditLogItemResponse>> {
  const qs = buildQuery({
    limit: params?.limit ?? 25,
    offset: params?.offset ?? 0,
    actor_user_id: params?.actor_user_id ?? undefined,
    action: params?.action ?? undefined,
    outcome: params?.outcome ?? undefined,
    resource_type: params?.resource_type ?? undefined,
    subject_id: params?.subject_id ?? undefined,
    request_id: params?.request_id ?? undefined,
    start_time: params?.start_time ?? undefined,
    end_time: params?.end_time ?? undefined,
  });
  return requestJson<PaginatedResponse<AuditLogItemResponse>>(`/api/v1/security/audit-logs${qs}`);
}

export function verifyAuditLogChain(): Promise<AuditChainVerificationResponse> {
  return requestJson<AuditChainVerificationResponse>("/api/v1/security/audit-logs/verify");
}

export function listAdminUsers(params?: {
  limit?: number;
  offset?: number;
  role?: string | null;
  is_active?: boolean | null;
  department?: string | null;
  search?: string | null;
}): Promise<PaginatedResponse<AdminUserResponse>> {
  const qs = buildQuery({
    limit: params?.limit ?? 20,
    offset: params?.offset ?? 0,
    role: params?.role ?? undefined,
    is_active: params?.is_active ?? undefined,
    department: params?.department ?? undefined,
    search: params?.search ?? undefined,
  });
  return requestJson<PaginatedResponse<AdminUserResponse>>(`/api/v1/admin/users${qs}`);
}

export function createAdminUser(payload: AdminCreateUserRequest): Promise<AdminUserResponse> {
  return requestJson<AdminUserResponse>("/api/v1/admin/users", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateAdminUser(
  userId: number,
  payload: AdminUpdateUserRequest,
): Promise<AdminUserResponse> {
  return requestJson<AdminUserResponse>(`/api/v1/admin/users/${userId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function activateAdminUser(userId: number): Promise<AdminUserActionResponse> {
  return requestJson<AdminUserActionResponse>(`/api/v1/admin/users/${userId}/activate`, {
    method: "POST",
  });
}

export function deactivateAdminUser(userId: number): Promise<AdminUserActionResponse> {
  return requestJson<AdminUserActionResponse>(`/api/v1/admin/users/${userId}/deactivate`, {
    method: "POST",
  });
}

export function revokeAdminUserSessions(userId: number): Promise<AdminRevokeSessionsResponse> {
  return requestJson<AdminRevokeSessionsResponse>(`/api/v1/admin/users/${userId}/revoke-sessions`, {
    method: "POST",
  });
}

export function listAdminAssignments(params?: {
  limit?: number;
  offset?: number;
  doctor_user_id?: number | null;
  subject_id?: number | null;
  is_active?: boolean | null;
}): Promise<PaginatedResponse<DoctorPatientAssignmentResponse>> {
  const qs = buildQuery({
    limit: params?.limit ?? 50,
    offset: params?.offset ?? 0,
    doctor_user_id: params?.doctor_user_id ?? undefined,
    subject_id: params?.subject_id ?? undefined,
    is_active: params?.is_active ?? undefined,
  });
  return requestJson<PaginatedResponse<DoctorPatientAssignmentResponse>>(
    `/api/v1/admin/assignments${qs}`,
  );
}

export function listAdminUserAssignments(
  userId: number,
  params?: {
    limit?: number;
    offset?: number;
    is_active?: boolean | null;
  },
): Promise<PaginatedResponse<DoctorPatientAssignmentResponse>> {
  const qs = buildQuery({
    limit: params?.limit ?? 50,
    offset: params?.offset ?? 0,
    is_active: params?.is_active ?? undefined,
  });
  return requestJson<PaginatedResponse<DoctorPatientAssignmentResponse>>(
    `/api/v1/admin/users/${userId}/assignments${qs}`,
  );
}

export function createAdminAssignment(
  payload: AdminCreateAssignmentRequest,
): Promise<DoctorPatientAssignmentResponse> {
  return requestJson<DoctorPatientAssignmentResponse>("/api/v1/admin/assignments", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function revokeAdminAssignment(assignmentId: number): Promise<AdminAssignmentActionResponse> {
  return requestJson<AdminAssignmentActionResponse>(`/api/v1/admin/assignments/${assignmentId}`, {
    method: "DELETE",
  });
}

export function restoreAdminAssignment(
  assignmentId: number,
): Promise<AdminAssignmentActionResponse> {
  return requestJson<AdminAssignmentActionResponse>(
    `/api/v1/admin/assignments/${assignmentId}/restore`,
    { method: "POST" },
  );
}

// --- Health ---

export function getAppHealth(): Promise<AppHealthResponse> {
  return requestJson<AppHealthResponse>("/health");
}

export function getDatabaseHealth(): Promise<DatabaseHealthResponse> {
  return requestJson<DatabaseHealthResponse>("/api/v1/health/database");
}

export function getLLMHealth(): Promise<LLMHealthResponse> {
  return requestJson<LLMHealthResponse>("/api/v1/health/llm");
}

export function getEmbeddingHealth(): Promise<EmbeddingCoverageResponse> {
  return requestJson<EmbeddingCoverageResponse>("/api/v1/health/embeddings");
}

// --- Patients & Clinical Domains ---

export function listPatients(params?: {
  limit?: number;
  offset?: number;
  gender?: string | null;
}): Promise<PaginatedResponse<PatientSummaryItem>> {
  const qs = buildQuery({
    limit: params?.limit ?? 20,
    offset: params?.offset ?? 0,
    gender: params?.gender ?? undefined,
  });
  return requestJson<PaginatedResponse<PatientSummaryItem>>(`/api/v1/patients${qs}`);
}

export function getRecentPatients(params?: {
  limit?: number;
}): Promise<RecentPatientsResponse> {
  const qs = buildQuery({
    limit: params?.limit ?? 6,
  });
  return requestJson<RecentPatientsResponse>(`/api/v1/patients/recent${qs}`);
}

export function recordPatientOpen(subjectId: number): Promise<RecentPatientItem> {
  return requestJson<RecentPatientItem>(`/api/v1/patients/${subjectId}/open`, {
    method: "POST",
  });
}

export function getPatientDetail(subjectId: number): Promise<PatientDetailResponse> {
  return requestJson<PatientDetailResponse>(`/api/v1/patients/${subjectId}`);
}

export function getPatientAdmissions(
  subjectId: number,
  params?: { limit?: number; offset?: number },
): Promise<PaginatedResponse<AdmissionItem>> {
  const qs = buildQuery({ limit: params?.limit ?? 50, offset: params?.offset ?? 0 });
  return requestJson<PaginatedResponse<AdmissionItem>>(
    `/api/v1/patients/${subjectId}/admissions${qs}`,
  );
}

export function getPatientDiagnoses(
  subjectId: number,
  params?: { hadm_id?: number; limit?: number; offset?: number },
): Promise<PaginatedResponse<DiagnosisItem>> {
  const qs = buildQuery({
    hadm_id: params?.hadm_id,
    limit: params?.limit ?? 50,
    offset: params?.offset ?? 0,
  });
  return requestJson<PaginatedResponse<DiagnosisItem>>(
    `/api/v1/patients/${subjectId}/diagnoses${qs}`,
  );
}

export function getPatientMedications(
  subjectId: number,
  params?: { hadm_id?: number; limit?: number; offset?: number },
): Promise<PaginatedResponse<MedicationItem>> {
  const qs = buildQuery({
    hadm_id: params?.hadm_id,
    limit: params?.limit ?? 50,
    offset: params?.offset ?? 0,
  });
  return requestJson<PaginatedResponse<MedicationItem>>(
    `/api/v1/patients/${subjectId}/medications${qs}`,
  );
}

export function getPatientProcedures(
  subjectId: number,
  params?: { hadm_id?: number; limit?: number; offset?: number },
): Promise<PaginatedResponse<ProcedureItem>> {
  const qs = buildQuery({
    hadm_id: params?.hadm_id,
    limit: params?.limit ?? 50,
    offset: params?.offset ?? 0,
  });
  return requestJson<PaginatedResponse<ProcedureItem>>(
    `/api/v1/patients/${subjectId}/procedures${qs}`,
  );
}

export function getPatientTimeline(
  subjectId: number,
  params?: { hadm_id?: number; limit?: number; offset?: number },
): Promise<PaginatedResponse<TimelineEventItem>> {
  const qs = buildQuery({
    hadm_id: params?.hadm_id,
    limit: params?.limit ?? 50,
    offset: params?.offset ?? 0,
  });
  return requestJson<PaginatedResponse<TimelineEventItem>>(
    `/api/v1/patients/${subjectId}/timeline${qs}`,
  );
}

// --- Phase 3B Laboratory Trends ---

export function getLabHistory(
  subjectId: number,
  params?: {
    start_time?: string;
    end_time?: string;
    itemid?: number;
    hadm_id?: number;
    abnormal_only?: boolean;
    ascending?: boolean;
    limit?: number;
    offset?: number;
  },
): Promise<PaginatedResponse<LabEventItem>> {
  const qs = buildQuery({
    start_time: params?.start_time,
    end_time: params?.end_time,
    itemid: params?.itemid,
    hadm_id: params?.hadm_id,
    abnormal_only: params?.abnormal_only,
    ascending: params?.ascending ?? true,
    limit: params?.limit ?? 50,
    offset: params?.offset ?? 0,
  });
  return requestJson<PaginatedResponse<LabEventItem>>(
    `/api/v1/patients/${subjectId}/labs/history${qs}`,
  );
}

export function getRecentLabs(
  subjectId: number,
  params?: { hadm_id?: number; limit?: number; offset?: number },
): Promise<PaginatedResponse<LabRecentItem>> {
  const qs = buildQuery({
    hadm_id: params?.hadm_id,
    limit: params?.limit ?? 50,
    offset: params?.offset ?? 0,
  });
  return requestJson<PaginatedResponse<LabRecentItem>>(
    `/api/v1/patients/${subjectId}/labs/recent${qs}`,
  );
}

export function listLabTrends(
  subjectId: number,
  params?: { start_time?: string; end_time?: string; hadm_id?: number; limit?: number; offset?: number },
): Promise<PaginatedResponse<LabCatalogItem>> {
  const qs = buildQuery({
    start_time: params?.start_time,
    end_time: params?.end_time,
    hadm_id: params?.hadm_id,
    limit: params?.limit ?? 100,
    offset: params?.offset ?? 0,
  });
  return requestJson<PaginatedResponse<LabCatalogItem>>(
    `/api/v1/patients/${subjectId}/labs/trends${qs}`,
  );
}

export function getLabTestTrend(
  subjectId: number,
  itemid: number,
  params?: { start_time?: string; end_time?: string; hadm_id?: number; limit?: number; offset?: number },
): Promise<LabTestTrendResponse> {
  const qs = buildQuery({
    start_time: params?.start_time,
    end_time: params?.end_time,
    hadm_id: params?.hadm_id,
    limit: params?.limit ?? 150,
    offset: params?.offset ?? 0,
  });
  return requestJson<LabTestTrendResponse>(
    `/api/v1/patients/${subjectId}/labs/trends/${itemid}${qs}`,
  );
}

// --- Phase 3B Handoff Summary & Clinician Q&A ---

export function getHandoffSummary(
  subjectId: number,
  params?: { use_llm?: boolean },
): Promise<HandoffSummaryResponse> {
  const qs = buildQuery({ use_llm: params?.use_llm ?? true });
  return requestJson<HandoffSummaryResponse>(
    `/api/v1/patients/${subjectId}/handoff-summary${qs}`,
  );
}

export function askPatientQuestion(
  subjectId: number,
  payload: ClinicianQuestionRequest,
): Promise<ClinicianAnswerResponse> {
  return requestJson<ClinicianAnswerResponse>(`/api/v1/patients/${subjectId}/ask`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

// --- Phase 3D + 6C Clinician-Owned Patient-Specific Persistent Chatbot ---

export function getPatientChatHistory(subjectId: number): Promise<PatientChatHistoryResponse> {
  return requestJson<PatientChatHistoryResponse>(`/api/v1/patients/${subjectId}/chat/history`);
}

export function sendPatientChatMessage(
  subjectId: number,
  payload: PatientChatMessageRequest,
): Promise<PatientChatTurnResponse> {
  return requestJson<PatientChatTurnResponse>(`/api/v1/patients/${subjectId}/chat`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function clearPatientChatHistory(subjectId: number): Promise<PatientChatClearResponse> {
  return requestJson<PatientChatClearResponse>(`/api/v1/patients/${subjectId}/chat/history`, {
    method: "DELETE",
  });
}
