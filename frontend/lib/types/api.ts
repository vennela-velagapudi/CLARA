/**
 * TypeScript interfaces mirroring CLARA FastAPI / Pydantic v2 schemas.
 * Every field matches `backend/schemas/{common,health,clinical,intelligence}.py`.
 */

export interface PaginationMeta {
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface PaginatedResponse<T> {
  items: T[];
  pagination: PaginationMeta;
}

export interface AppHealthResponse {
  status: string;
  service: string;
  version: string;
  environment: string;
  dataset: string;
  notes_module_available: boolean;
  local_only_inference: boolean;
  external_llm_enabled: boolean;
}

export interface PgVectorStatus {
  available_on_server: boolean;
  available_version: string | null;
  enabled_in_database: boolean;
  enabled_version: string | null;
  clinical_embeddings_vector_column_type: string | null;
  vector_search_ready: boolean;
  status_note: string;
}

export interface DatabaseHealthResponse {
  status: string;
  connected: boolean;
  database: string | null;
  server_version: string | null;
  clinical_tables_expected: number;
  clinical_tables_accessible: number;
  pgvector: PgVectorStatus | null;
  detail: string | null;
}

export interface LLMHealthResponse {
  status: string;
  provider: string;
  base_url: string;
  reachable: boolean;
  configured_model: string;
  configured_model_available: boolean;
  configured_embedding_model: string;
  configured_embedding_model_available: boolean;
  available_models: string[];
  deterministic_fallback_enabled: boolean;
  external_llm_enabled: boolean;
  detail: string | null;
}

export interface EmbeddingTableCoverage {
  source_table: string;
  eligible_count: number;
  embedded_count: number;
  distinct_patients: number;
  coverage_pct: number;
}

export interface EmbeddingCoverageResponse {
  embedding_model: string;
  embedding_dimension: number;
  total_eligible: number;
  total_embedded: number;
  total_coverage_pct: number;
  distinct_patients_covered: number;
  notes_module_available: boolean;
  by_table: EmbeddingTableCoverage[];
}

export interface PatientSummaryItem {
  subject_id: number;
  gender: string;
  anchor_age: number;
  anchor_year: number;
  anchor_year_group: string;
  dod: string | null;
  admission_count: number;
  icu_stay_count: number;
}

export interface RecentPatientItem extends PatientSummaryItem {
  activity_id: number;
  last_opened_at: string;
}

export interface RecentPatientsResponse {
  items: RecentPatientItem[];
  total: number;
}

export interface PatientDomainCounts {
  admissions: number;
  icustays: number;
  diagnoses_icd: number;
  drgcodes: number;
  labevents: number;
  prescriptions: number;
  emar: number;
  pharmacy: number;
  procedures_icd: number;
  icu_procedureevents: number;
  transfers: number;
  services: number;
  microbiologyevents: number;
  omr: number;
}

export interface PatientDetailResponse {
  subject_id: number;
  gender: string;
  anchor_age: number;
  anchor_year: number;
  anchor_year_group: string;
  dod: string | null;
  domain_counts: PatientDomainCounts;
  notes_module_available: boolean;
  missing_data_notices: string[];
}

export interface AdmissionItem {
  hadm_id: number;
  subject_id: number;
  admittime: string;
  dischtime: string;
  deathtime: string | null;
  admission_type: string;
  admission_location: string;
  discharge_location: string | null;
  insurance: string;
  language: string;
  marital_status: string | null;
  race: string;
  edregtime: string | null;
  edouttime: string | null;
  hospital_expire_flag: number;
  is_edouttime_before_edregtime: boolean;
  source_reference: string;
}

export interface DiagnosisItem {
  subject_id: number;
  hadm_id: number;
  seq_num: number;
  icd_code: string;
  icd_version: number;
  long_title: string;
  admittime: string | null;
  source_reference: string;
}

export interface LabEventItem {
  labevent_id: number;
  subject_id: number;
  hadm_id: number | null;
  specimen_id: number;
  itemid: number;
  label: string | null;
  fluid: string;
  category: string;
  charttime: string;
  storetime: string | null;
  value: string | null;
  valuenum: number | null;
  valueuom: string | null;
  ref_range_lower: number | null;
  ref_range_upper: number | null;
  flag: string | null;
  priority: string | null;
  comments: string | null;
  source_reference: string;
}

export interface MedicationItem {
  prescription_id: number;
  subject_id: number;
  hadm_id: number;
  pharmacy_id: number;
  poe_id: string | null;
  starttime: string;
  stoptime: string | null;
  drug_type: string;
  drug: string;
  formulary_drug_cd: string | null;
  gsn: string | null;
  ndc: string | null;
  prod_strength: string | null;
  dose_val_rx: string | null;
  dose_unit_rx: string | null;
  form_val_disp: string | null;
  form_unit_disp: string | null;
  doses_per_24_hrs: number | null;
  route: string | null;
  is_stoptime_before_starttime: boolean;
  source_reference: string;
}

export interface ProcedureItem {
  procedure_source: string;
  subject_id: number;
  hadm_id: number;
  stay_id: number | null;
  event_date_or_time: string;
  code_or_itemid: string;
  code_system: string;
  description: string;
  seq_num: number | null;
  value: number | null;
  valueuom: string | null;
  location: string | null;
  statusdescription: string | null;
  source_reference: string;
}

export interface TimelineEventItem {
  event_type: string;
  event_time: string;
  subject_id: number;
  hadm_id: number | null;
  stay_id: number | null;
  title: string;
  details: Record<string, string | number | boolean | null>;
  source_reference: string;
}

export interface EvidenceItem {
  source_table: string;
  source_record_id: string;
  source_reference: string;
  subject_id: number;
  hadm_id: number | null;
  stay_id: number | null;
  event_time: string | null;
  description: string;
  value: string | null;
  unit: string | null;
  evidence_kind: "database_fact";
}

export interface HandoffSummaryContent {
  patient_overview: string;
  admission_history: string[];
  diagnoses_and_codes: string[];
  medication_history: string[];
  laboratory_history_and_changes: string[];
  procedures: string[];
  icu_stays: string[];
  transfers_and_services: string[];
  missing_or_unavailable_information: string[];
  derived_observations: string[];
  cited_references: string[];
}

export interface HandoffSummaryResponse {
  subject_id: number;
  generation_mode: "ollama_local" | "deterministic_fallback";
  model_used: string | null;
  fallback_reason: string | null;
  notes_module_available: boolean;
  historical_medication_disclaimer: string;
  dataset_limitations: string[];
  summary: HandoffSummaryContent;
  database_facts_summary: Record<string, number>;
  evidence: EvidenceItem[];
}

export type DerivedRangeStatus =
  | "within_source_ref_range"
  | "below_source_ref_range"
  | "above_source_ref_range"
  | "unavailable_missing_ref_range_or_numeric";

export interface LabTrendPoint {
  labevent_id: number;
  subject_id: number;
  hadm_id: number | null;
  charttime: string;
  storetime: string | null;
  value: string | null;
  valuenum: number | null;
  valueuom: string | null;
  ref_range_lower: number | null;
  ref_range_upper: number | null;
  source_abnormal_flag: string | null;
  derived_range_status: DerivedRangeStatus;
  is_missing_numeric: boolean;
  has_duplicate_charttime: boolean;
  source_reference: string;
}

export interface LabTestTrendResponse {
  subject_id: number;
  itemid: number;
  label: string | null;
  fluid: string;
  category: string;
  total_measurements: number;
  numeric_measurements: number;
  missing_numeric_count: number;
  duplicate_timestamp_count: number;
  source_abnormal_count: number;
  units_observed: string[];
  unit_consistency: "consistent" | "mixed_units" | "missing_units" | "no_measurements";
  earliest_charttime: string | null;
  latest_charttime: string | null;
  earliest_valuenum: number | null;
  latest_valuenum: number | null;
  derived_absolute_delta: number | null;
  derived_trend_direction:
    | "increased"
    | "decreased"
    | "unchanged"
    | "not_computed_insufficient_or_mixed_units";
  missing_data_notes: string[];
  pagination: PaginationMeta;
  points: LabTrendPoint[];
}

export interface LabCatalogItem {
  itemid: number;
  label: string | null;
  fluid: string;
  category: string;
  measurement_count: number;
  numeric_count: number;
  source_abnormal_count: number;
  earliest_charttime: string;
  latest_charttime: string;
  latest_value: string | null;
  latest_valuenum: number | null;
  latest_unit: string | null;
}

export interface LabRecentItem {
  labevent_id: number;
  subject_id: number;
  hadm_id: number | null;
  itemid: number;
  label: string | null;
  fluid: string;
  category: string;
  charttime: string;
  value: string | null;
  valuenum: number | null;
  valueuom: string | null;
  ref_range_lower: number | null;
  ref_range_upper: number | null;
  source_abnormal_flag: string | null;
  derived_range_status: string;
  source_reference: string;
}

export interface ClinicianQuestionRequest {
  question: string;
  hadm_id?: number | null;
  use_llm?: boolean;
}

export interface ClinicianAnswerResponse {
  subject_id: number;
  hadm_id_filter: number | null;
  routed_domains: string[];
  answer_status: "supported" | "partially_supported" | "insufficient_evidence";
  generation_mode: "ollama_local" | "deterministic_fallback" | "insufficient_evidence_guard";
  model_used: string | null;
  fallback_reason: string | null;
  answer: string;
  direct_database_facts: string[];
  derived_observations: string[];
  missing_or_unavailable_information: string[];
  cited_references: string[];
  evidence: EvidenceItem[];
  dataset_limitations: string[];
  retrieval_metadata?: Record<string, unknown> | null;
}

// --- Phase 3D Patient-Specific Persistent Chatbot ---

export interface PatientChatMessageRequest {
  message: string;
  hadm_id?: number | null;
  use_llm?: boolean;
}

export interface PatientChatMessageItem {
  message_id: number;
  session_id: number;
  subject_id: number;
  role: "user" | "assistant";
  content: string;
  answer_status: "supported" | "partially_supported" | "insufficient_evidence" | null;
  generation_mode:
    | "ollama_local"
    | "deterministic_fallback"
    | "insufficient_evidence_guard"
    | null;
  model_used: string | null;
  fallback_reason: string | null;
  routed_domains: string[];
  direct_database_facts: string[];
  derived_observations: string[];
  missing_or_unavailable_information: string[];
  cited_references: string[];
  evidence: EvidenceItem[];
  created_at: string;
}

export interface PatientChatHistoryResponse {
  session_id: number;
  subject_id: number;
  created_at: string;
  updated_at: string;
  message_count: number;
  messages: PatientChatMessageItem[];
  dataset_limitations: string[];
}

export interface PatientChatTurnResponse {
  session_id: number;
  subject_id: number;
  user_message: PatientChatMessageItem;
  assistant_message: PatientChatMessageItem;
  dataset_limitations: string[];
}

export interface PatientChatClearResponse {
  session_id: number;
  subject_id: number;
  owner_user_id?: number | null;
  cleared_messages_count: number;
  status: "cleared";
}

// --- Phase 6A–6D Clinician Authentication, RBAC & Admin Account/Assignment Types ---

export type {
  AuthenticatedUser,
  AuthSessionResponse,
  LogoutResponse,
  UserRole,
} from "@/lib/auth/types";

export interface AdminUserResponse {
  user_id: number;
  email: string;
  full_name: string;
  role: "doctor" | "admin" | "auditor";
  department: string | null;
  is_active: boolean;
  failed_login_attempts: number;
  is_locked: boolean;
  locked_until: string | null;
  last_login_at: string | null;
  password_changed_at: string | null;
  created_at: string;
  updated_at: string;
  active_sessions: number;
}

export interface AdminCreateUserRequest {
  email: string;
  full_name: string;
  role: "doctor" | "admin" | "auditor";
  department?: string | null;
  password: string;
  is_active?: boolean;
}

export interface AdminUpdateUserRequest {
  full_name?: string;
  role?: "doctor" | "admin" | "auditor";
  department?: string | null;
  unlock_account?: boolean;
}

export interface AdminUserActionResponse {
  status: string;
  detail: string;
  revoked_sessions: number;
  user: AdminUserResponse;
}

export interface AdminRevokeSessionsResponse {
  status: string;
  user_id: number;
  revoked_sessions: number;
  detail: string;
}

export interface DoctorPatientAssignmentResponse {
  assignment_id: number;
  doctor_user_id: number;
  doctor_email: string;
  doctor_full_name: string;
  doctor_role: string;
  subject_id: number;
  assigned_by_user_id: number | null;
  assigned_at: string;
  revoked_at: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface AdminCreateAssignmentRequest {
  doctor_user_id: number;
  subject_id: number;
}

export interface AdminAssignmentActionResponse {
  status: string;
  detail: string;
  assignment: DoctorPatientAssignmentResponse;
}

export interface SecurityAccountOverviewResponse {
  total_accounts: number;
  active_accounts: number;
  inactive_accounts: number;
  locked_accounts: number;
  accounts_by_role: Record<string, number>;
  active_sessions: number;
  auth_enabled: boolean;
  jwt_configured: boolean;
  rbac_enforced: boolean;
  patient_assignment_enforced: boolean;
}

export interface AuditLogItemResponse {
  id: number;
  event_id: string;
  occurred_at: string;
  actor_user_id: number | null;
  actor_role: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  subject_id: number | null;
  outcome: string;
  http_status: number | null;
  request_id: string | null;
  ip_address: string | null;
  user_agent: string | null;
  details: Record<string, unknown>;
  previous_hash: string;
  event_hash: string;
}

export interface AuditChainVerificationResponse {
  valid: boolean;
  checked_count: number;
  latest_event_id: string | null;
  latest_event_hash: string | null;
  first_invalid_id: number | null;
  first_invalid_event_id: string | null;
  failure_reason: string | null;
  verified_at: string;
  chain_limitation_note: string;
}
