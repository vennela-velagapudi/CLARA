"use client";

import React, { useEffect, useId, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  Building2,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Mail,
  ShieldCheck,
  Stethoscope,
  UserRound,
} from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { useAuth } from "@/lib/auth/auth-context";
import { resolvePostLoginRedirect } from "@/lib/auth/types";

function validateStrongPassword(password: string): string | null {
  if (password.length < 12) {
    return "Password must be at least 12 characters long.";
  }
  if (password.trim() !== password) {
    return "Password must not start or end with spaces.";
  }
  if (!/[A-Z]/.test(password)) {
    return "Password must include at least one uppercase letter.";
  }
  if (!/[a-z]/.test(password)) {
    return "Password must include at least one lowercase letter.";
  }
  if (!/\d/.test(password)) {
    return "Password must include at least one number.";
  }
  if (!/[^A-Za-z0-9\s]/.test(password)) {
    return "Password must include at least one special character.";
  }
  return null;
}

export default function DoctorSignupPage() {
  const router = useRouter();
  const { status, user, isAuthenticated, registerDoctor } = useAuth();

  const nameErrorId = useId();
  const emailErrorId = useId();
  const deptErrorId = useId();
  const passwordErrorId = useId();
  const confirmErrorId = useId();

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [department, setDepartment] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const [nameError, setNameError] = useState<string | null>(null);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [deptError, setDeptError] = useState<string | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [confirmError, setConfirmError] = useState<string | null>(null);

  useEffect(() => {
    if (status === "authenticated" && isAuthenticated && user) {
      router.replace(resolvePostLoginRedirect(null, user.role));
    }
  }, [status, isAuthenticated, user, router]);

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setErrorMessage(null);
    setSuccessMessage(null);
    setNameError(null);
    setEmailError(null);
    setDeptError(null);
    setPasswordError(null);
    setConfirmError(null);

    const trimmedName = fullName.trim();
    const trimmedEmail = email.trim();
    const trimmedDept = department.trim();

    let firstError: string | null = null;
    if (!trimmedName) {
      const msg = "Enter your full name.";
      setNameError(msg);
      firstError = firstError ?? msg;
    }
    if (!trimmedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      const msg = "Enter a valid email address.";
      setEmailError(msg);
      firstError = firstError ?? msg;
    }
    if (!trimmedDept) {
      const msg = "Enter your clinical department.";
      setDeptError(msg);
      firstError = firstError ?? msg;
    }
    const pwErr = validateStrongPassword(password);
    if (pwErr) {
      setPasswordError(pwErr);
      firstError = firstError ?? pwErr;
    }
    if (password !== confirmPassword) {
      const msg = "Passwords do not match.";
      setConfirmError(msg);
      firstError = firstError ?? msg;
    }

    if (firstError) {
      setErrorMessage(firstError);
      return;
    }

    setSubmitting(true);
    try {
      const createdDoctor = await registerDoctor({
        full_name: trimmedName,
        email: trimmedEmail,
        password,
        department: trimmedDept,
      });
      setPassword("");
      setConfirmPassword("");
      setSuccessMessage("Doctor account created successfully. Opening your clinical workspace...");
      router.replace(resolvePostLoginRedirect(null, createdDoctor.role));
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 409) {
          setEmailError("An account with this email address already exists.");
          setErrorMessage(err.message || "An account with this email address already exists.");
        } else if (err.status === 429) {
          setErrorMessage(
            err.message || "Too many registration attempts. Please try again later.",
          );
        } else if (err.status === 422) {
          setErrorMessage(err.message || "Please check your registration details and try again.");
        } else if (err.status === 0 || err.status >= 500) {
          setErrorMessage(
            err.message || "Unable to reach the CLARA registration service. Please try again.",
          );
        } else {
          setErrorMessage(err.message || "Unable to complete registration.");
        }
      } else {
        setErrorMessage(
          err instanceof Error ? err.message : "An unexpected error occurred during registration.",
        );
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-clinical-bg px-4 py-10 text-clinical-ink sm:px-6">
      <div className="w-full max-w-[440px] space-y-6">
        {/* Brand Header */}
        <header className="flex flex-col items-center text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-clinical-accent text-white shadow-sm ring-1 ring-clinical-accent-dark/15">
            <Stethoscope className="h-6 w-6" aria-hidden="true" />
          </div>
          <div className="mt-4 flex items-center gap-2">
            <span className="text-xl font-semibold tracking-tight text-clinical-ink">CLARA</span>
            <span className="rounded-full bg-clinical-accent-soft px-2 py-0.5 text-[11px] font-medium text-clinical-accent-dark">
              Doctor Registration
            </span>
          </div>
          <p className="mt-1 text-xs text-clinical-muted">
            Clinical Longitudinal Analysis &amp; Retrieval Assistant
          </p>
        </header>

        {/* Signup Card */}
        <section
          aria-labelledby="clara-signup-heading"
          className="rounded-2xl border border-clinical-border bg-clinical-surface p-6 shadow-sm sm:p-8"
        >
          <div className="mb-6">
            <h1
              id="clara-signup-heading"
              className="text-xl font-semibold tracking-tight text-clinical-ink"
            >
              Create Doctor Account
            </h1>
            <p className="mt-1 text-sm text-clinical-muted">
              Register to access the CLARA clinical workspace and review patient records.
            </p>
          </div>

          {successMessage ? (
            <div
              role="status"
              aria-live="polite"
              className="mb-5 flex items-start gap-2.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs leading-relaxed text-emerald-900"
            >
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
              <span>{successMessage}</span>
            </div>
          ) : null}

          {errorMessage ? (
            <div
              role="alert"
              aria-live="assertive"
              className="mb-5 flex items-start gap-2.5 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs leading-relaxed text-rose-900"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-700" aria-hidden="true" />
              <span>{errorMessage}</span>
            </div>
          ) : null}

          <form onSubmit={handleSubmit} noValidate className="space-y-4">
            {/* Full Name */}
            <div>
              <label
                htmlFor="clara-signup-name"
                className="mb-1.5 block text-xs font-medium text-clinical-ink"
              >
                Full Name
              </label>
              <div className="relative">
                <UserRound
                  className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-clinical-muted"
                  aria-hidden="true"
                />
                <input
                  id="clara-signup-name"
                  name="full_name"
                  type="text"
                  autoComplete="name"
                  required
                  disabled={submitting}
                  aria-invalid={nameError ? "true" : "false"}
                  aria-describedby={nameError ? nameErrorId : undefined}
                  value={fullName}
                  onChange={(e) => {
                    setFullName(e.target.value);
                    if (nameError) setNameError(null);
                  }}
                  placeholder="Dr. Maya Patel"
                  className={`w-full rounded-lg border bg-white py-2.5 pl-9 pr-3 text-sm text-clinical-ink outline-none transition focus:ring-2 disabled:cursor-not-allowed disabled:bg-clinical-subtle ${
                    nameError
                      ? "border-rose-300 focus:border-rose-500 focus:ring-rose-200"
                      : "border-clinical-border focus:border-clinical-accent focus:ring-clinical-accent/20"
                  }`}
                />
              </div>
              {nameError ? (
                <p id={nameErrorId} className="mt-1 text-xs text-rose-700">
                  {nameError}
                </p>
              ) : null}
            </div>

            {/* Email */}
            <div>
              <label
                htmlFor="clara-signup-email"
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
                  id="clara-signup-email"
                  name="email"
                  type="email"
                  autoComplete="email"
                  required
                  disabled={submitting}
                  aria-invalid={emailError ? "true" : "false"}
                  aria-describedby={emailError ? emailErrorId : undefined}
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (emailError) setEmailError(null);
                  }}
                  placeholder="doctor@hospital.org"
                  className={`w-full rounded-lg border bg-white py-2.5 pl-9 pr-3 text-sm text-clinical-ink outline-none transition focus:ring-2 disabled:cursor-not-allowed disabled:bg-clinical-subtle ${
                    emailError
                      ? "border-rose-300 focus:border-rose-500 focus:ring-rose-200"
                      : "border-clinical-border focus:border-clinical-accent focus:ring-clinical-accent/20"
                  }`}
                />
              </div>
              {emailError ? (
                <p id={emailErrorId} className="mt-1 text-xs text-rose-700">
                  {emailError}
                </p>
              ) : null}
            </div>

            {/* Department */}
            <div>
              <label
                htmlFor="clara-signup-department"
                className="mb-1.5 block text-xs font-medium text-clinical-ink"
              >
                Department
              </label>
              <div className="relative">
                <Building2
                  className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-clinical-muted"
                  aria-hidden="true"
                />
                <input
                  id="clara-signup-department"
                  name="department"
                  type="text"
                  required
                  disabled={submitting}
                  aria-invalid={deptError ? "true" : "false"}
                  aria-describedby={deptError ? deptErrorId : undefined}
                  value={department}
                  onChange={(e) => {
                    setDepartment(e.target.value);
                    if (deptError) setDeptError(null);
                  }}
                  placeholder="Internal Medicine"
                  className={`w-full rounded-lg border bg-white py-2.5 pl-9 pr-3 text-sm text-clinical-ink outline-none transition focus:ring-2 disabled:cursor-not-allowed disabled:bg-clinical-subtle ${
                    deptError
                      ? "border-rose-300 focus:border-rose-500 focus:ring-rose-200"
                      : "border-clinical-border focus:border-clinical-accent focus:ring-clinical-accent/20"
                  }`}
                />
              </div>
              {deptError ? (
                <p id={deptErrorId} className="mt-1 text-xs text-rose-700">
                  {deptError}
                </p>
              ) : null}
            </div>

            {/* Password */}
            <div>
              <label
                htmlFor="clara-signup-password"
                className="mb-1.5 block text-xs font-medium text-clinical-ink"
              >
                Password
              </label>
              <div className="relative">
                <input
                  id="clara-signup-password"
                  name="password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
                  required
                  disabled={submitting}
                  aria-invalid={passwordError ? "true" : "false"}
                  aria-describedby={passwordError ? passwordErrorId : undefined}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (passwordError) setPasswordError(null);
                  }}
                  placeholder="At least 12 characters"
                  className={`w-full rounded-lg border bg-white py-2.5 pl-3 pr-10 text-sm text-clinical-ink outline-none transition focus:ring-2 disabled:cursor-not-allowed disabled:bg-clinical-subtle ${
                    passwordError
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
                  className="absolute inset-y-0 right-0 flex items-center px-3 text-clinical-muted transition hover:text-clinical-ink"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
              </div>
              <p className="mt-1 text-[11px] text-clinical-muted">
                Use 12+ characters with uppercase, lowercase, number, and symbol.
              </p>
              {passwordError ? (
                <p id={passwordErrorId} className="mt-1 text-xs text-rose-700">
                  {passwordError}
                </p>
              ) : null}
            </div>

            {/* Confirm Password */}
            <div>
              <label
                htmlFor="clara-signup-confirm-password"
                className="mb-1.5 block text-xs font-medium text-clinical-ink"
              >
                Confirm Password
              </label>
              <div className="relative">
                <input
                  id="clara-signup-confirm-password"
                  name="confirm_password"
                  type={showConfirmPassword ? "text" : "password"}
                  autoComplete="new-password"
                  required
                  disabled={submitting}
                  aria-invalid={confirmError ? "true" : "false"}
                  aria-describedby={confirmError ? confirmErrorId : undefined}
                  value={confirmPassword}
                  onChange={(e) => {
                    setConfirmPassword(e.target.value);
                    if (confirmError) setConfirmError(null);
                  }}
                  placeholder="Re-enter your password"
                  className={`w-full rounded-lg border bg-white py-2.5 pl-3 pr-10 text-sm text-clinical-ink outline-none transition focus:ring-2 disabled:cursor-not-allowed disabled:bg-clinical-subtle ${
                    confirmError
                      ? "border-rose-300 focus:border-rose-500 focus:ring-rose-200"
                      : "border-clinical-border focus:border-clinical-accent focus:ring-clinical-accent/20"
                  }`}
                />
                <button
                  type="button"
                  onClick={() => setShowConfirmPassword((prev) => !prev)}
                  aria-label={
                    showConfirmPassword ? "Hide confirm password" : "Show confirm password"
                  }
                  aria-pressed={showConfirmPassword}
                  disabled={submitting}
                  className="absolute inset-y-0 right-0 flex items-center px-3 text-clinical-muted transition hover:text-clinical-ink"
                >
                  {showConfirmPassword ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
              </div>
              {confirmError ? (
                <p id={confirmErrorId} className="mt-1 text-xs text-rose-700">
                  {confirmError}
                </p>
              ) : null}
            </div>

            <button
              type="submit"
              disabled={submitting || status === "loading"}
              className="mt-1 flex w-full items-center justify-center gap-2 rounded-lg bg-clinical-accent px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-clinical-accent-dark focus:outline-none focus:ring-2 focus:ring-clinical-accent/40 focus:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {submitting ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                  <span>Creating account...</span>
                </>
              ) : (
                <span>Create Doctor Account</span>
              )}
            </button>
          </form>

          <div className="mt-5 border-t border-clinical-border pt-4 text-center text-xs text-clinical-muted">
            <span>Already have an account?</span>
            <Link
              href="/login"
              className="ml-1.5 font-semibold text-clinical-accent transition hover:text-clinical-accent-dark hover:underline"
            >
              Sign in
            </Link>
          </div>

          <div className="mt-5 rounded-lg border border-clinical-border/80 bg-clinical-bg/70 px-3.5 py-3 text-xs leading-relaxed text-clinical-muted">
            <div className="flex items-center gap-1.5 font-semibold text-clinical-ink">
              <ShieldCheck className="h-4 w-4 text-clinical-accent" aria-hidden="true" />
              <span>Doctor Account Access</span>
            </div>
            <p className="mt-1">
              Self-registration creates a Doctor account with access to patient records in the
              clinical workspace. Administrator and auditor accounts remain restricted to
              administrator provisioning.
            </p>
          </div>
        </section>
      </div>
    </main>
  );
}
