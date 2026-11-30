/**
 * Centralized, strictly typed HTTP API client for CLARA FastAPI backend.
 * Reads NEXT_PUBLIC_API_BASE_URL from environment configuration (never hardcodes secrets).
 */

import type {
  AdmissionItem,
  AppHealthResponse,
  ClinicianAnswerResponse,
  ClinicianQuestionRequest,
  DatabaseHealthResponse,
  DiagnosisItem,
  HandoffSummaryResponse,
  LLMHealthResponse,
  LabCatalogItem,
  LabEventItem,
  LabRecentItem,
  LabTestTrendResponse,
  MedicationItem,
  PaginatedResponse,
  PatientChatClearResponse,
  PatientChatHistoryResponse,
  PatientChatMessageRequest,
  PatientChatTurnResponse,
  PatientDetailResponse,
  PatientSummaryItem,
  ProcedureItem,
  TimelineEventItem,
} from "@/lib/types/api";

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

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getApiBaseUrl()}${path}`;
  let response: Response;

  try {
    response = await fetch(url, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(init?.headers ?? {}),
      },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(
      "Unable to reach the local CLARA backend API. Ensure FastAPI is running on the configured URL.",
      0,
      "network_error",
    );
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
        : response.status === 404
          ? "The requested resource was not found."
          : response.status === 422
            ? "One or more request parameters are invalid."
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

// --- Phase 3D Patient-Specific Persistent Chatbot ---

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
