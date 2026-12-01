"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  ShieldCheck,
  Stethoscope,
} from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-context";
import { sanitizeRedirectPath } from "@/lib/auth/types";

function LoginFormContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { status, isAuthenticated, login, sessionMessage, clearSessionMessage } = useAuth();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorKind, setErrorKind] = useState<"credentials" | "locked" | "network" | "validation" | null>(
    null,
  );

  const safeNextPath = sanitizeRedirectPath(searchParams?.get("next"));

  useEffect(() => {
    if (status === "authenticated" && isAuthenticated) {
      router.replace(safeNextPath);
    }
  }, [status, isAuthenticated, router, safeNextPath]);

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    clearSessionMessage();
    setErrorMessage(null);
    setErrorKind(null);

    const trimmedEmail = email.trim();
    if (!trimmedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setErrorKind("validation");
      setErrorMessage("Enter a valid clinician email address.");
      return;
    }
    if (!password) {
      setErrorKind("validation");
      setErrorMessage("Enter your account password.");
      return;
    }

    setSubmitting(true);
    try {
      await login(trimmedEmail, password);
      setPassword("");
      router.replace(safeNextPath);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 423) {
          setErrorKind("locked");
          setErrorMessage(
            err.message ||
              "This account is temporarily locked due to repeated failed sign-in attempts. Please try again later.",
          );
        } else if (err.status === 401) {
          setErrorKind("credentials");
          setErrorMessage(err.message || "Invalid email or password.");
        } else if (err.status === 0 || err.status >= 500) {
          setErrorKind("network");
          setErrorMessage(
            err.message || "Unable to reach the CLARA authentication service. Try again shortly.",
          );
        } else {
          setErrorKind("validation");
          setErrorMessage(err.message || "Unable to sign in with the provided credentials.");
        }
      } else {
        setErrorKind("network");
        setErrorMessage(
          err instanceof Error ? err.message : "An unexpected error occurred during sign-in.",
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-clinical-bg px-4 py-12 text-clinical-ink">
      <div className="w-full max-w-md space-y-6">
        <div className="flex flex-col items-center text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-clinical-accent text-white shadow-sm">
            <Stethoscope className="h-6 w-6" />
          </div>
          <h1 className="mt-4 text-2xl font-semibold tracking-tight text-clinical-ink">CLARA</h1>
          <p className="mt-1 text-sm text-clinical-muted">
            Clinical Longitudinal Analysis &amp; Retrieval Assistant
          </p>
        </div>

        <div className="rounded-xl border border-clinical-border bg-clinical-surface p-6 shadow-sm">
          <div className="mb-5">
            <h2 className="text-base font-semibold text-clinical-ink">Clinician Sign In</h2>
            <p className="mt-1 text-xs text-clinical-muted">
              Sign in with your assigned clinician, auditor, or administrator credentials.
            </p>
          </div>

          {sessionMessage ? (
            <div
              role="status"
              className="mb-4 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
              <span>{sessionMessage}</span>
            </div>
          ) : null}

          {errorMessage ? (
            <div
              role="alert"
              className={`mb-4 flex items-start gap-2 rounded-lg border px-3 py-2.5 text-xs ${
                errorKind === "locked"
                  ? "border-amber-300 bg-amber-50 text-amber-950"
                  : "border-rose-200 bg-rose-50 text-rose-900"
              }`}
            >
              {errorKind === "locked" ? (
                <Lock className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
              ) : (
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" />
              )}
              <span>{errorMessage}</span>
            </div>
          ) : null}

          <form onSubmit={handleSubmit} noValidate className="space-y-4">
            <div>
              <label
                htmlFor="clara-login-email"
                className="mb-1.5 block text-xs font-medium text-clinical-ink"
              >
                Email Address
              </label>
              <input
                id="clara-login-email"
                name="email"
                type="email"
                autoComplete="email"
                required
                disabled={submitting}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="clinician@hospital.org"
                className="w-full rounded-lg border border-clinical-border bg-white px-3 py-2 text-sm text-clinical-ink outline-none transition focus:border-clinical-accent focus:ring-2 focus:ring-clinical-accent/20 disabled:bg-clinical-subtle"
              />
            </div>

            <div>
              <label
                htmlFor="clara-login-password"
                className="mb-1.5 block text-xs font-medium text-clinical-ink"
              >
                Password
              </label>
              <div className="relative">
                <input
                  id="clara-login-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  required
                  disabled={submitting}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  className="w-full rounded-lg border border-clinical-border bg-white py-2 pl-3 pr-10 text-sm text-clinical-ink outline-none transition focus:border-clinical-accent focus:ring-2 focus:ring-clinical-accent/20 disabled:bg-clinical-subtle"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  disabled={submitting}
                  className="absolute inset-y-0 right-0 flex items-center px-3 text-clinical-muted hover:text-clinical-ink"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting || status === "loading"}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-clinical-accent px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-clinical-accent-dark focus:outline-none focus:ring-2 focus:ring-clinical-accent/40 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  <span>Signing in...</span>
                </>
              ) : (
                <span>Sign In</span>
              )}
            </button>
          </form>

          <div className="mt-5 border-t border-clinical-border pt-4 text-[11px] leading-relaxed text-clinical-muted">
            <div className="flex items-center gap-1.5 font-semibold text-clinical-ink">
              <ShieldCheck className="h-3.5 w-3.5 text-clinical-accent" />
              <span>Authorized Clinical Access Only</span>
            </div>
            <p className="mt-1">
              Accounts are provisioned by local CLARA administrators. Access tokens are held in
              memory only; refresh sessions are protected by HttpOnly cookies and CSRF verification.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <div className="flex min-h-screen items-center justify-center bg-clinical-bg text-sm text-clinical-muted">
          <Loader2 className="mr-2 h-5 w-5 animate-spin text-clinical-accent" />
          <span>Loading sign-in...</span>
        </div>
      }
    >
      <LoginFormContent />
    </Suspense>
  );
}
