export type AdminSectionKey =
  | "overview"
  | "users"
  | "patients"
  | "assignments"
  | "health"
  | "ai-retrieval"
  | "security"
  | "research";

export interface AdminSectionMeta {
  key: AdminSectionKey;
  label: string;
  description: string;
}

export const ADMIN_SECTIONS: AdminSectionMeta[] = [
  {
    key: "overview",
    label: "Overview",
    description: "Real-time account, session, patient cohort, and assignment totals.",
  },
  {
    key: "users",
    label: "User Management",
    description: "Create, activate, deactivate, and manage sessions for clinician and admin accounts.",
  },
  {
    key: "patients",
    label: "Patient Management",
    description: "Review the indexed patient directory and demographic summary inventory.",
  },
  {
    key: "assignments",
    label: "Doctor Assignments",
    description: "Inspect doctor-to-patient assignment counts, demo policy, and individual access grants.",
  },
  {
    key: "health",
    label: "System Health",
    description: "Live connectivity and runtime verification across FastAPI, PostgreSQL, pgvector, and Ollama.",
  },
  {
    key: "ai-retrieval",
    label: "AI & Retrieval",
    description: "Live local LLM, embedding coverage, SQL/Vector/Hybrid retrieval status, and fallback readiness.",
  },
  {
    key: "security",
    label: "Security & Audit",
    description: "Tamper-evident SHA-256 audit logs, failed-login tracking, RBAC denials, and hash-chain verification.",
  },
  {
    key: "research",
    label: "System & Compliance",
    description: "Runtime compliance metadata, clinical schema coverage, and local-only inference controls.",
  },
];

const VALID_SECTION_KEYS = new Set<string>(ADMIN_SECTIONS.map((s) => s.key));

export function parseAdminSection(raw: string | null | undefined): AdminSectionKey {
  if (raw && VALID_SECTION_KEYS.has(raw)) {
    return raw as AdminSectionKey;
  }
  return "overview";
}

export function getAdminSectionMeta(key: AdminSectionKey): AdminSectionMeta {
  return ADMIN_SECTIONS.find((s) => s.key === key) ?? ADMIN_SECTIONS[0];
}
