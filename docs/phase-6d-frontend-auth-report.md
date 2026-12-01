# CLARA — Phase 6D Report: Frontend Clinician Authentication & Secure Session Integration

## 1. Pre-Implementation Audit Summary

Before modifying code, both the frontend and backend authentication boundaries were audited:

1. **Backend Gaps Found:** Phase 6A returned `refresh_token` in JSON (`TokenPairResponse`) and expected `refresh_token` in the JSON body of `POST /api/v1/auth/refresh`, with no `HttpOnly` cookies, no CSRF verification, and `allow_credentials=False` in `backend/main.py` CORS middleware.
2. **Frontend Gaps Found:** `frontend/lib/api/client.ts` did not pass `credentials: "include"`, did not attach Bearer or CSRF headers, and had no single-flight refresh handler. There was no `AuthProvider`, `ProtectedRoute`, `/login` page, role-aware navigation, `/admin` console, `/security` overview, or revoked-assignment UI handling.

---

## 2. Backend HttpOnly Refresh Cookie & CSRF Contract

Upgraded in `backend/core/config.py`, `backend/main.py`, `backend/schemas/auth.py`, `backend/services/auth_service.py`, and `backend/api/v1/auth.py` without creating duplicate endpoints or weakening JWT validation, rotation, or replay detection:

- **Access Token:** Short-lived signed Bearer JWT returned only in JSON responses of `/login` and `/refresh` and held strictly in frontend memory.
- **HttpOnly Refresh Cookie (`clara_refresh_token`):** Never returned in JSON response bodies. Set exclusively via `Set-Cookie` with `HttpOnly=True`, `Path=/api/v1/auth`, `SameSite=Lax`, and `Max-Age=REFRESH_TOKEN_EXPIRE_DAYS * 86400`.
- **Double-Submit CSRF Protection (`clara_csrf_token` + `X-CSRF-Token`):** Login and refresh set a matching non-HttpOnly `clara_csrf_token` cookie (`Path=/`, `SameSite=Lax`) and return `csrf_token` in JSON. Cookie-authenticated `/refresh`, `/logout`, and `/logout-all` verify `Origin`/`Referer` against explicit `CORS_ORIGINS` and perform constant-time `hmac.compare_digest` comparison between cookie and `X-CSRF-Token` header (`403 Forbidden` on failure).
- **Cookie Clearing & Replay Handling:** Logout, logout-all, and `401` refresh failures (missing, expired, revoked, or replayed refresh cookie) immediately clear both cookies (`Max-Age=0`). Refresh replay continues to revoke the entire `token_family_id`.
- **Development vs. Production Cookie Settings:**
  - `development` / `test`: `AUTH_COOKIE_SECURE` defaults to `false` for local HTTP (`127.0.0.1`), `SameSite=Lax`.
  - `production` / non-dev: `AUTH_COOKIE_SECURE` defaults to `true` (HTTPS required); `validate_security_posture()` fails closed at startup if `AUTH_COOKIE_SECURE=false` or if wildcard `*` is present in `CORS_ORIGINS`.

---

## 3. Frontend Authentication Architecture

- **Centralized API Client (`frontend/lib/api/client.ts`):** Reuses the single existing HTTP client; stores `access_token` and `csrf_token` strictly in module memory (**zero `localStorage` or `sessionStorage` usage**); passes `credentials: "include"`; automatically attaches `Authorization: Bearer` and `X-CSRF-Token`; coalesces concurrent `401` responses into a single in-flight `POST /api/v1/auth/refresh`; retries eligible requests at most once; never auto-retries `/login`, `/refresh`, `/logout`, or `/logout-all`.
- **Auth Provider (`frontend/lib/auth/AuthProvider.tsx`, `auth-context.ts`, `types.ts`):** Attempts a single safe startup refresh + `GET /api/v1/auth/me` on mount, tracks `loading`/`authenticated`/`unauthenticated` states, increments `sessionVersion` on login/logout/expiry, and exposes `login`, `logout`, and `logoutAll`.
- **Login Page (`frontend/app/login/page.tsx`):** Accessible CLARA clinician sign-in with email/password validation, show/hide password toggle, loading indicator, distinct invalid-credentials (`401`), locked-account (`423`), and network/server error handling, and open-redirect protection via `sanitizeRedirectPath()`. No public registration, no admin bootstrap, and no hardcoded/prefilled credentials.
- **Protected Routes & Role-Aware Navigation (`ProtectedRoute.tsx`, `AppShell.tsx`):**
  - Unauthenticated visitors are redirected to `/login?next=<safe-path>`.
  - `ProtectedRoute` keys children on `${user.user_id}-${sessionVersion}` so logging out or switching clinician accounts discards all prior React state.
  - **Doctor:** Dashboard, Assigned Patients, Patient Profile, Clinical Timeline, Lab Trends, Handoff Summary, Clinical Assistant.
  - **Admin:** Dashboard, All Patients, Admin Console (`/admin` — Overview, Clinician Accounts, Patient Assignments), Security Overview (`/security`), plus full clinical views.
  - **Auditor:** Dashboard, Authorized Patients, Security Overview (`/security`, read-only), and read-only patient views (Profile, Timeline, Lab Trends); Handoff Summary, Clinical Assistant, and Chatbot are hidden and blocked on both frontend and backend.
- **Revoked Assignments & Chat Isolation:** `PatientProfileView.tsx` renders a clear "Patient Access Denied" card on HTTP `403`, hides `PatientChatbotSection` for auditors, and keys chat state by `${activeUserId}-${subjectId}`. `PatientDirectoryView.tsx` displays assignment-aware empty states.

---

## 4. Verification Results

| Check | Command / Scope | Observed Result |
| :--- | :--- | :--- |
| **Backend Pytest Suite** | `.venv\Scripts\python.exe -m pytest tests/ -v` (`test_phase6d_cookie_csrf.py` + all 95 existing tests) | **98 passed, 0 failed** (`52.16s`) |
| **Frontend TypeScript Typecheck** | `npm --prefix frontend run typecheck` | **0 errors** |
| **Frontend ESLint** | `npm --prefix frontend run lint` | **0 errors, 0 warnings** |
| **Frontend Jest Suite** | `npm --prefix frontend run test:ci` (`__tests__/auth-flow.test.tsx` + 8 existing suites) | **9/9 suites, 30/30 tests passed** |
| **Next.js Production Build** | `npm --prefix frontend run build` | **Compiled & built cleanly** |
| **Live PostgreSQL Cookie/CSRF Smoke** | Seed doctor -> login (`HttpOnly` + `SameSite=Lax` cookies, no JSON `refresh_token`) -> missing CSRF `403` -> evil Origin `403` -> cookie refresh rotation `200` -> replay family revocation `401` + cookie clear -> re-login & logout `200` + cookie clear -> cleanup | **ALL_PASSED** (`patients=100`, `embeddings=38,883`, `legacy_chat_sessions=9`, `users=0`, `auth_sessions=0`, `alembic=0005_patient_access_and_chat`) |

---

## 5. Deployment Notes & Remaining Phase 6 Scope

- **Local Cookie Topology Note:** Because cookies use `SameSite=Lax`, run and open the frontend and backend on matching hostnames locally (e.g., `http://127.0.0.1:3000` with `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000`, or `http://localhost:3000` with `http://localhost:8000`). In production, deploy behind a shared parent domain over HTTPS with `AUTH_COOKIE_SECURE=true`.
- **Remaining Phase 6 Phases (Not Started):**
  - **Phase 6E:** Persistent tamper-evident audit logging (`audit_logs`).
  - **Phase 6F:** Rate limiting, security response headers (CSP/HSTS/X-Frame-Options), and end-to-end security hardening.
