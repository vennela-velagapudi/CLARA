export type UserRole = "doctor" | "admin" | "auditor";

export interface AuthenticatedUser {
  user_id: number;
  email: string;
  full_name: string;
  role: UserRole;
  department: string | null;
  is_active: boolean;
  last_login_at: string | null;
  password_changed_at: string | null;
  created_at: string;
}

export interface AuthSessionResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  refresh_expires_in: number;
  session_id: string;
  csrf_token: string;
  user: AuthenticatedUser;
}

export interface LogoutResponse {
  status: string;
  revoked_sessions: number;
  detail: string;
}

export type AuthStatus = "loading" | "authenticated" | "unauthenticated";

export interface AuthContextValue {
  status: AuthStatus;
  user: AuthenticatedUser | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  sessionVersion: number;
  sessionMessage: string | null;
  login: (email: string, password: string) => Promise<AuthenticatedUser>;
  logout: () => Promise<void>;
  logoutAll: () => Promise<void>;
  refreshSession: () => Promise<boolean>;
  clearSessionMessage: () => void;
}

/**
 * Prevent open redirects by allowing only safe internal relative application paths.
 */
export function sanitizeRedirectPath(rawPath: string | null | undefined): string {
  if (!rawPath) return "/dashboard";
  const trimmed = rawPath.trim();
  if (!trimmed.startsWith("/")) return "/dashboard";
  if (trimmed.startsWith("//") || trimmed.includes("\\")) return "/dashboard";
  if (/^\/(?:login)(?:\/|\?|$)/i.test(trimmed)) return "/dashboard";
  if (/[\r\n]/.test(trimmed)) return "/dashboard";
  return trimmed;
}
