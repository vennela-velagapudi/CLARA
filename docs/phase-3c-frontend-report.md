# CLARA — Phase 3C Doctor-Facing Frontend Report

**Phase:** 3C — Doctor-Facing Frontend Development  
**Dataset:** MIMIC-IV Clinical Database Demo 2.2 (100 patients, 22 structured SQL tables; no `note/` module)  
**Privacy Notice:** This report contains structural architecture, verification outcomes, and aggregate counts only. Zero raw MIMIC-IV patient records, clinical values, or screenshots of patient data are included.

---

## 1. Installed Frontend Stack & Exact Versions

Installed inside `frontend/` (`npm --prefix frontend install`, 0 vulnerabilities):

| Package | Installed Version | Role |
| :--- | :--- | :--- |
| `next` | `16.4.6` | App Router framework & Turbopack build |
| `react` / `react-dom` | `19.3.1` | UI runtime |
| `typescript` | `5.9.3` | Strict static typing (`strict: true`, zero `any`) |
| `tailwindcss` | `4.3.5` | Clinical light-neutral styling (`@theme inline`) |
| `recharts` | `2.15.4` | Longitudinal lab trend line charts |
| `lucide-react` | `0.511.0` | Clean clinical iconography |
| `jest` | `29.7.0` | Automated frontend test runner (`jest-environment-jsdom`) |
| `eslint` / `eslint-config-next` | `9.39.5` / `16.4.6` | Flat-config linting (`core-web-vitals` + `typescript`) |

---

## 2. Frontend Architecture & Route Structure

```text
frontend/
├── app/
│   ├── globals.css                         # Tailwind v4 clinical theme tokens
│   ├── layout.tsx                          # Root layout wrapped in AppShell
│   ├── page.tsx                            # / -> DashboardView
│   ├── dashboard/page.tsx                  # /dashboard -> DashboardView
│   └── patients/
│       ├── page.tsx                        # /patients -> PatientDirectoryView
│       └── [subject_id]/
│           ├── page.tsx                    # /patients/[subject_id] -> PatientProfileView
│           ├── timeline/page.tsx           # /patients/[subject_id]/timeline -> TimelineView
│           ├── labs/page.tsx               # /patients/[subject_id]/labs -> LabTrendsView
│           ├── handoff/page.tsx            # /patients/[subject_id]/handoff -> HandoffSummaryView
│           └── assistant/page.tsx          # /patients/[subject_id]/assistant -> ClinicalAssistantView
├── components/
│   ├── layout/AppShell.tsx                 # Responsive left sidebar, breadcrumbs, mobile drawer
│   ├── ui/Primitives.tsx                   # Card, Badge, PageHeader, StatCard, Skeleton, Error/Empty states, Pagination
│   ├── dashboard/DashboardView.tsx         # Live API/DB/Ollama telemetry & quick subject_id lookup
│   ├── patients/PatientDirectoryView.tsx   # Paginated patient directory, gender filter, direct lookup
│   ├── patients/PatientProfileView.tsx     # Demographics, 14-domain counts, missing-data notices, admissions
│   ├── clinical/TimelineView.tsx           # Deduplicated chronological timeline with event-type filters
│   ├── clinical/LabTrendsView.tsx          # Searchable lab catalog, Trend Analysis, Recent Results, Full History
│   ├── clinical/HandoffSummaryView.tsx     # 9-section handoff brief, LLM/fallback indicators, medication disclaimer
│   ├── clinical/EvidenceList.tsx           # Expandable traceable PostgreSQL EvidenceItem viewer
│   ├── charts/LabTrendChart.tsx            # Recharts chart with mixed-unit & missing-numeric safety guards
│   └── assistant/ClinicalAssistantView.tsx # Patient-scoped Q&A, admission scope, insufficient-evidence guard
├── lib/
│   ├── types/api.ts                        # Exact TypeScript mirrors of FastAPI Pydantic v2 schemas
│   ├── api/client.ts                       # Centralized Fetch API client with typed ApiError handling
│   └── utils/format.ts                     # Date/time, reference range, derived status helpers
├── __tests__/                              # 7 Jest test suites (20 tests) using synthetic non-MIMIC fixtures
└── .env.example                            # NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000
```

---

## 3. Backend Integration & Clinical Safety Design

- **CORS Configuration:** Updated explicit allowed origins in `backend/core/config.py` and `.env.example` to `http://localhost:3000,http://127.0.0.1:3000` (no `*` wildcard). No existing backend routes or data schemas were modified or broken.
- **Strict Local-Only Separation:** The frontend never connects directly to PostgreSQL or any external LLM provider; all requests go exclusively through `frontend/lib/api/client.ts` to the local FastAPI backend (`NEXT_PUBLIC_API_BASE_URL`).
- **Honest Clinical Visualization (`LabTrendChart` & `LabTrendsView`):**
  - Suppresses continuous line charts whenever `unit_consistency === "mixed_units"` and shows an amber warning directing clinicians to the chronological table.
  - Never converts `valuenum = NULL` to `0`; displays an explicit notice when measurements are qualitative/non-numeric.
  - Draws source reference-range lines only when consistent `ref_range_lower`/`ref_range_upper` bounds exist across points.
  - Clearly distinguishes `source_abnormal_flag` (MIMIC-IV source) from `derived_range_status` (CLARA derived check) and flags `has_duplicate_charttime` and `hadm_id: NULL`.
- **Evidence Grounding & Disclaimers (`HandoffSummaryView` & `ClinicalAssistantView`):**
  - Displays `generation_mode` (`ollama_local`, `deterministic_fallback`, `insufficient_evidence_guard`), `model_used`, and `fallback_reason` explicitly.
  - Surfaces the `historical_medication_disclaimer` prominently and separates direct database facts (`direct_database_facts` / `database_facts_summary`), derived observations (`derived_observations`), and `missing_or_unavailable_information`.
  - Provides an expandable `EvidenceList` showing `source_reference`, `source_table`, `subject_id`, `hadm_id` (`NULL` preserved), `event_time`, and whether each record was cited in the summary/answer.

---

## 4. Verification Summary

All verification commands were actually executed with observed results below:

| Check | Command | Observed Result |
| :--- | :--- | :--- |
| **TypeScript Typecheck** | `npm --prefix frontend run typecheck` | **PASSED** (`tsc --noEmit`, 0 errors) |
| **ESLint** | `npm --prefix frontend run lint` | **PASSED** (`eslint .`, 0 errors, 0 warnings) |
| **Frontend Jest Suite** | `npm --prefix frontend run test:ci` | **PASSED** (`7/7` suites, `20/20` tests passing) |
| **Next.js Production Build** | `npm --prefix frontend run build` | **PASSED** (Next.js `16.4.6` Turbopack, all 9 routes compiled) |
| **Backend Pytest Regression Suite** | `.venv\Scripts\python.exe -m pytest tests/ -v` | **PASSED** (`37/37` tests passing in `8.34s`) |
| **Live FastAPI + Next.js Integration** | Temporary local `uvicorn` (`:8000`) + `next start` (`:3000`) smoke check | **PASSED** (CORS preflight for `127.0.0.1:3000` & `localhost:3000`, `/health`, `/health/database` 22/22 tables, `/health/llm` healthy, `/patients` total=100, patient profile/timeline/lab trend/handoff/supported & unsupported Q&A, 404 check, and HTTP 200 HTML on all 8 frontend routes) |

### Jest Coverage Breakdown (`frontend/__tests__/`)
1. `api-client.test.ts` — Query serialization, HTTP 404/422/500 `ApiError` parsing, and network outage handling.
2. `app-shell.test.tsx` — Workspace navigation, `aria-current="page"`, patient-scoped sidebar links, breadcrumbs, and mobile drawer toggle.
3. `patient-directory.test.tsx` — Directory table rendering, pagination controls, empty state, and error alert with retry.
4. `patient-profile.test.tsx` — Loading skeleton transition, 14-domain coverage, recent admissions table, missing-data notices, and 404 error state.
5. `lab-trends.test.tsx` — Recharts trend chart rendering, mixed-unit chart suppression, non-numeric empty-chart notice, and source flag vs. derived range status separation.
6. `handoff-summary.test.tsx` — Deterministic fallback banner + reason, historical medication disclaimer, derived observations, and expandable `EvidenceList` provenance.
7. `clinical-assistant.test.tsx` — Minimum-length validation, supported Q&A with expandable evidence references, and distinct `insufficient_evidence` guard banner.

---

## 5. Local Startup Commands (Separate Terminals)

Prerequisites: CLARA PostgreSQL 16 running on `127.0.0.1:5433` (`clara_db`) and local Ollama running on `127.0.0.1:11434`.

**Terminal 1 — FastAPI Backend (`http://127.0.0.1:8000`):**
```powershell
.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

**Terminal 2 — Next.js Frontend (`http://127.0.0.1:3000`):**
```powershell
npm --prefix frontend run dev
```

---

## 6. Known Limitations & Remaining Work (Deferred to Future Phases)

1. **MIMIC-IV Demo 2.2 Scope:** 100 de-identified patients across 22 structured SQL tables; no `note/` module (discharge summaries, progress notes, radiology reports) exists, so note-based RAG is unavailable and transparently disclosed throughout the UI.
2. **`pgvector` Not Active on Native Windows PostgreSQL 16.16:** `clinical_embeddings.embedding` remains a compatible `_float8` placeholder column (`vector_search_ready: false`).
3. **Production Authentication Deferred:** The frontend operates in local-only research mode without a production clinician login/RBAC flow (existing backend optional API-key foundation remains intact).
4. **Local Ollama Cold-Start Latency:** When `llama3.2:latest` is cold-loaded on CPU/local hardware, a Q&A or handoff request may exceed the configured timeout and gracefully fall back to deterministic SQL output, which the UI surfaces clearly via the fallback badge and notice.
