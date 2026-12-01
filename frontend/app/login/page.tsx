"use client";

import React, { Suspense, useEffect, useId, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  AlertCircle,
  Eye,
  EyeOff,
  HelpCircle,
  Loader2,
  Lock,
  Mail,
  ShieldCheck,
  Stethoscope,
} from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-context";
import { resolvePostLoginRedirect } from "@/lib/auth/types";

const REMEMBERED_EMAIL_STORAGE_KEY = "clara_remembered_email";

function readRememberedEmail(): string {
  if (typeof window === "undefined") return "";
  try {
    return window.localStorage.getItem(REMEMBERED_EMAIL_STORAGE_KEY)?.trim() ?? "";
  } catch {
    return "";
  }
}

function writeRememberedEmail(value: string | null): void {
  if (typeof window === "undefined") return;
  try {
    if (value) {
      window.localStorage.setItem(REMEMBERED_EMAIL_STORAGE_KEY, value);
    } else {
      window.localStorage.removeItem(REMEMBERED_EMAIL_STORAGE_KEY);
    }
  } catch {
    // Ignore restricted browser storage environments
  }
}

type LoginErrorKind = "credentials" | "locked" | "rate_limited" | "network" | "validation" | null;

function LoginFormContent() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { status, user, isAuthenticated, login, sessionMessage, clearSessionMessage } = useAuth();

  const emailErrorId = useId();
  const passwordErrorId = useId();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [rememberEmail, setRememberEmail] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [errorKind, setErrorKind] = useState<LoginErrorKind>(null);
  const [emailFieldError, setEmailFieldError] = useState<string | null>(null);
  const [passwordFieldError, setPasswordFieldError] = useState<string | null>(null);
  const [helpPanel, setHelpPanel] = useState<"recovery" | "access" | null>(null);

  const rawNextParam = searchParams?.get("next");

  useEffect(() => {
    let cancelled = false;
    void Promise.resolve().then(() => {
      if (cancelled) return;
      const saved = readRememberedEmail();
      if (saved) {
        setEmail(saved);
        setRememberEmail(true);
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (status === "authenticated" && isAuthenticated && user) {
      router.replace(resolvePostLoginRedirect(rawNextParam, user.role));
    }
  }, [status, isAuthenticated, user, router, rawNextParam]);

  const handleRememberToggle = (checked: boolean) => {
    setRememberEmail(checked);
    if (!checked) {
      writeRememberedEmail(null);
    }
  };

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    clearSessionMessage();
    setErrorMessage(null);
    setErrorKind(null);
    setEmailFieldError(null);
    setPasswordFieldError(null);

    const trimmedEmail = email.trim();
    let hasValidationError = false;

    if (!trimmedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      setEmailFieldError("Enter a valid email address.");
      hasValidationError = true;
    }
    if (!password) {
      setPasswordFieldError("Enter your account password.");
      hasValidationError = true;
    }

    if (hasValidationError) {
      setErrorKind("validation");
      setErrorMessage(
        !trimmedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)
          ? "Enter a valid email address."
          : "Enter your account password.",
      );
      return;
    }

    setSubmitting(true);
    try {
      const authenticatedUser = await login(trimmedEmail, password);
      if (rememberEmail) {
        writeRememberedEmail(trimmedEmail);
      } else {
        writeRememberedEmail(null);
      }
      setPassword("");
      router.replace(resolvePostLoginRedirect(rawNextParam, authenticatedUser.role));
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 423) {
          setErrorKind("locked");
          setErrorMessage(
            err.message ||
              "Your account is temporarily locked due to repeated failed sign-in attempts. Please wait or contact your CLARA administrator.",
          );
        } else if (err.status === 429) {
          setErrorKind("rate_limited");
          setErrorMessage(
            err.message || "Too many sign-in attempts. Please wait a moment before trying again.",
          );
        } else if (err.status === 401) {
          setErrorKind("credentials");
          setErrorMessage(err.message || "Invalid email or password.");
        } else if (err.status === 0 || err.status >= 500) {
          setErrorKind("network");
          setErrorMessage(
            err.message || "Unable to reach the CLARA sign-in service. Please try again shortly.",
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
    <main className="flex min-h-screen flex-col items-center justify-center bg-clinical-bg px-4 py-10 text-clinical-ink sm:px-6">
      <div className="w-full max-w-[420px] space-y-6">
        {/* Brand Header */}
        <header className="flex flex-col items-center text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-clinical-accent text-white shadow-sm ring-1 ring-clinical-accent-dark/15">
            <Stethoscope className="h-6 w-6" aria-hidden="true" />
          </div>
          <div className="mt-4 flex items-center gap-2">
            <span className="text-xl font-semibold tracking-tight text-clinical-ink">CLARA</span>
            <span className="rounded-full bg-clinical-accent-soft px-2 py-0.5 text-[11px] font-medium text-clinical-accent-dark">
              Clinical Portal
            </span>
          </div>
          <p className="mt-1 text-xs text-clinical-muted">
            Clinical Longitudinal Analysis &amp; Retrieval Assistant
          </p>
        </header>

        {/* Sign-In Card */}
        <section
          aria-labelledby="clara-login-heading"
          className="rounded-2xl border border-clinical-border bg-clinical-surface p-6 shadow-sm sm:p-8"
        >
          <div className="mb-6">
            <h1
              id="clara-login-heading"
              className="text-xl font-semibold tracking-tight text-clinical-ink"
            >
              Welcome back
            </h1>
            <p className="mt-1 text-sm text-clinical-muted">
              Sign in to access your clinical workspace.
            </p>
          </div>

          {sessionMessage ? (
            <div
              role="status"
              aria-live="polite"
              className="mb-5 flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs leading-relaxed text-amber-900"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
              <span>{sessionMessage}</span>
            </div>
          ) : null}

          {errorMessage ? (
            <div
              role="alert"
              aria-live="assertive"
              className={`mb-5 flex items-start gap-2.5 rounded-lg border px-3.5 py-2.5 text-xs leading-relaxed ${
                errorKind === "locked" || errorKind === "rate_limited"
                  ? "border-amber-300 bg-amber-50 text-amber-950"
                  : "border-rose-200 bg-rose-50 text-rose-900"
              }`}
            >
              {errorKind === "locked" ? (
                <Lock className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
              ) : (
                <AlertCircle
                  className={`mt-0.5 h-4 w-4 shrink-0 ${
                    errorKind === "rate_limited" ? "text-amber-700" : "text-rose-700"
                  }`}
                  aria-hidden="true"
                />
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
              <div className="relative">
                <Mail
                  className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-clinical-muted"
                  aria-hidden="true"
                />
                <input
                  id="clara-login-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  disabled={submitting}
                  aria-invalid={emailFieldError ? "true" : "false"}
                  aria-describedby={emailFieldError ? emailErrorId : undefined}
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (emailFieldError) setEmailFieldError(null);
                  }}
                  placeholder="name@hospital.org"
                  className={`w-full rounded-lg border bg-white py-2.5 pl-9 pr-3 text-sm text-clinical-ink outline-none transition focus:ring-2 disabled:cursor-not-allowed disabled:bg-clinical-subtle ${
                    emailFieldError
                      ? "border-rose-300 focus:border-rose-500 focus:ring-rose-200"
                      : "border-clinical-border focus:border-clinical-accent focus:ring-clinical-accent/20"
                  }`}
                />
              </div>
              {emailFieldError ? (
                <p id={emailErrorId} className="mt-1 text-xs text-rose-700">
                  {emailFieldError}
                </p>
              ) : null}
            </div>

            <div>
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <label
                  htmlFor="clara-login-password"
                  className="block text-xs font-medium text-clinical-ink"
                >
                  Password
                </label>
                <button
                  type="button"
                  onClick={() =>
                    setHelpPanel((prev) => (prev === "recovery" ? null : "recovery"))
                  }
                  aria-expanded={helpPanel === "recovery"}
                  className="text-xs font-medium text-clinical-accent transition hover:text-clinical-accent-dark hover:underline focus:outline-none focus:underline"
                >
                  Forgot password?
                </button>
              </div>
              <div className="relative">
                <input
                  id="clara-login-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  required
                  disabled={submitting}
                  aria-invalid={passwordFieldError ? "true" : "false"}
                  aria-describedby={passwordFieldError ? passwordErrorId : undefined}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (passwordFieldError) setPasswordFieldError(null);
                  }}
                  placeholder="Enter your password"
                  className={`w-full rounded-lg border bg-white py-2.5 pl-3 pr-10 text-sm text-clinical-ink outline-none transition focus:ring-2 disabled:cursor-not-allowed disabled:bg-clinical-subtle ${
                    passwordFieldError
                      ? "border-rose-300 focus:border-rose-500 focus:ring-rose-200"
                      : "border-clinical-border focus:border-clinical-accent focus:ring-clinical-accent/20"
                  }`}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  disabled={submitting}
                  className="absolute inset-y-0 right-0 flex items-center px-3 text-clinical-muted transition hover:text-clinical-ink focus:outline-none focus:text-clinical-ink disabled:opacity-50"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
              </div>
              {passwordFieldError ? (
                <p id={passwordErrorId} className="mt-1 text-xs text-rose-700">
                  {passwordFieldError}
                </p>
              ) : null}
            </div>

            <div className="flex items-center justify-between pt-0.5">
              <label
                htmlFor="clara-remember-email"
                className="inline-flex cursor-pointer items-center gap-2 text-xs text-clinical-muted select-none"
              >
                <input
                  id="clara-remember-email"
                  type="checkbox"
                  checked={rememberEmail}
                  disabled={submitting}
                  onChange={(e) => handleRememberToggle(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-clinical-border text-clinical-accent focus:ring-clinical-accent/30"
                />
                <span>Remember email on this device</span>
              </label>
            </div>

            <button
              type="submit"
              disabled={submitting || status === "loading"}
              className="mt-1 flex w-full items-center justify-center gap-2 rounded-lg bg-clinical-accent px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-clinical-accent-dark focus:outline-none focus:ring-2 focus:ring-clinical-accent/40 focus:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  <span>Signing in...</span>
                </>
              ) : (
                <span>Sign In</span>
              )}
            </button>
          </form>

          {/* Doctor Self-Registration & Admin Access Links */}
          <div className="mt-5 space-y-2 border-t border-clinical-border pt-4 text-center text-xs text-clinical-muted">
            <div>
              <span>New doctor?</span>
              <Link
                href="/signup"
                className="ml-1.5 font-semibold text-clinical-accent transition hover:text-clinical-accent-dark hover:underline"
              >
                Create Doctor Account
              </Link>
            </div>
            <div>
              <span>Need administrator or auditor access?</span>
              <button
                type="button"
                onClick={() => setHelpPanel((prev) => (prev === "access" ? null : "access"))}
                aria-expanded={helpPanel === "access"}
                className="ml-1.5 inline-flex items-center gap-1 font-medium text-clinical-accent transition hover:text-clinical-accent-dark hover:underline focus:outline-none focus:underline"
              >
                <span>Contact Administrator</span>
              </button>
            </div>
          </div>

          {helpPanel === "recovery" ? (
            <div
              role="note"
              className="mt-3 rounded-lg border border-clinical-border bg-clinical-subtle/70 px-3.5 py-2.5 text-xs leading-relaxed text-clinical-muted"
            >
              <div className="flex items-center gap-1.5 font-medium text-clinical-ink">
                <HelpCircle className="h-3.5 w-3.5 text-clinical-accent" aria-hidden="true" />
                <span>Password Recovery</span>
              </div>
              <p className="mt-1">
                For account security, password resets and account unlocks are handled by your
                CLARA administrator. Please reach out to your clinical IT administrator to reset
                your credentials.
              </p>
            </div>
          ) : null}

          {helpPanel === "access" ? (
            <div
              role="note"
              className="mt-3 rounded-lg border border-clinical-border bg-clinical-subtle/70 px-3.5 py-2.5 text-xs leading-relaxed text-clinical-muted"
            >
              <div className="flex items-center gap-1.5 font-medium text-clinical-ink">
                <HelpCircle className="h-3.5 w-3.5 text-clinical-accent" aria-hidden="true" />
                <span>Administrator &amp; Auditor Provisioning</span>
              </div>
              <p className="mt-1">
                Public registration is limited to doctor accounts for the local academic demo.
                Administrator and auditor accounts are provisioned exclusively by an authorized
                CLARA administrator.
              </p>
            </div>
          ) : null}

          {/* User-Friendly Security Notice */}
          <div className="mt-5 rounded-lg border border-clinical-border/80 bg-clinical-bg/70 px-3.5 py-3 text-xs leading-relaxed text-clinical-muted">
            <div className="flex items-center gap-1.5 font-semibold text-clinical-ink">
              <ShieldCheck className="h-4 w-4 text-clinical-accent" aria-hidden="true" />
              <span>Secure Clinical Access</span>
            </div>
            <p className="mt-1">
              Sign in using your CLARA account credentials. Access is provided by your CLARA
              administrator.
            </p>
          </div>
        </section>
      </div>
    </main>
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
