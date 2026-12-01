"use client";

import { createContext, useContext } from "react";
import type { AuthContextValue } from "@/lib/auth/types";

export const AuthContext = createContext<AuthContextValue | null>(null);

/**
 * Access the centralized CLARA clinician authentication context.
 * Returns null when a component is rendered standalone outside AuthProvider (e.g., isolated unit tests).
 */
export function useOptionalAuth(): AuthContextValue | null {
  return useContext(AuthContext);
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider.");
  }
  return ctx;
}
