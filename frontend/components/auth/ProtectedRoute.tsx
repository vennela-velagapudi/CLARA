"use client";

import React, { useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Loader2, ShieldAlert } from "lucide-react";
import { useOptionalAuth } from "@/lib/auth/auth-context";
import { sanitizeRedirectPath, type UserRole } from "@/lib/auth/types";

interface ProtectedRouteProps {
  children: React.ReactNode;
  allowedRoles?: UserRole[];
}

export function ProtectedRoute({ children, allowedRoles }: ProtectedRouteProps) {
  const auth = useOptionalAuth();
  const router = useRouter();
  const pathname = usePathname() || "/dashboard";

  useEffect(() => {
    if (!auth) return;
    if (auth.status === "unauthenticated") {
      const safeNext = sanitizeRedirectPath(pathname);
      const target =
        safeNext && safeNext !== "/dashboard"
          ? `/login?next=${encodeURIComponent(safeNext)}`
          : "/login";
      router.replace(target);
    }
  }, [auth, pathname, router]);

  // Standalone unit test compatibility when rendered outside AuthProvider
  if (!auth) {
    return <>{children}</>;
  }

  if (auth.status === "loading") {
    return (
      <div
        role="status"
        aria-live="polite"
        className="flex min-h-[50vh] flex-col items-center justify-center gap-3 text-sm text-clinical-muted"
      >
        <Loader2 className="h-6 w-6 animate-spin text-clinical-accent" />
        <p>Verifying clinician session...</p>
      </div>
    );
  }

  if (auth.status !== "authenticated" || !auth.user) {
    return (
      <div
        role="status"
        aria-live="polite"
        className="flex min-h-[50vh] flex-col items-center justify-center gap-3 text-sm text-clinical-muted"
      >
        <Loader2 className="h-5 w-5 animate-spin text-clinical-accent" />
        <p>Redirecting to clinician sign-in...</p>
      </div>
    );
  }

  if (allowedRoles && allowedRoles.length > 0 && !allowedRoles.includes(auth.user.role)) {
    return (
      <div className="mx-auto max-w-xl rounded-xl border border-rose-200 bg-rose-50/70 p-6 text-clinical-ink">
        <div className="flex items-start gap-3">
          <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-rose-700" />
          <div className="space-y-2">
            <h1 className="text-base font-semibold text-rose-900">Access Restricted</h1>
            <p className="text-sm text-rose-800">
              Your current role (<span className="font-mono font-semibold">{auth.user.role}</span>)
              does not have permission to view this section. Access permissions are enforced by the
              CLARA backend.
            </p>
            <Link
              href="/dashboard"
              className="inline-flex items-center rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-xs font-medium text-rose-900 transition hover:bg-rose-100"
            >
              Return to Dashboard
            </Link>
          </div>
        </div>
      </div>
    );
  }

  // Keyed by user_id + sessionVersion so switching accounts or re-logging in discards all prior React state
  return (
    <React.Fragment key={`${auth.user.user_id}-${auth.sessionVersion}`}>
      {children}
    </React.Fragment>
  );
}
