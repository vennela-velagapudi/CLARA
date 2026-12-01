"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  clearInMemoryAuthTokens,
  configureAuthHandlers,
  getCurrentClinicianProfile,
  loginClinician,
  logoutAllClinicianSessions,
  logoutClinician,
  refreshAuthSession,
  registerDoctorAccount,
} from "@/lib/api/client";
import { AuthContext } from "@/lib/auth/auth-context";
import type { AuthStatus, AuthenticatedUser } from "@/lib/auth/types";

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<AuthenticatedUser | null>(null);
  const [sessionVersion, setSessionVersion] = useState<number>(0);
  const [sessionMessage, setSessionMessage] = useState<string | null>(null);
  const mountedRef = useRef(true);

  const resetLocalAuthState = useCallback((message?: string) => {
    clearInMemoryAuthTokens();
    if (!mountedRef.current) return;
    setUser(null);
    setStatus("unauthenticated");
    setSessionVersion((v) => v + 1);
    if (message) {
      setSessionMessage(message);
    }
  }, []);

  const refreshSession = useCallback(async (): Promise<boolean> => {
    const refreshed = await refreshAuthSession();
    if (!refreshed) {
      return false;
    }
    try {
      const profile = await getCurrentClinicianProfile();
      if (!mountedRef.current) return true;
      setUser(profile);
      setStatus("authenticated");
      return true;
    } catch {
      clearInMemoryAuthTokens();
      if (mountedRef.current) {
        setUser(null);
        setStatus("unauthenticated");
      }
      return false;
    }
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    configureAuthHandlers({
      onRefresh: refreshSession,
      onSessionExpired: (reason?: string) => {
        resetLocalAuthState(reason ?? "Your session has expired. Please sign in again.");
      },
    });

    // Safe single startup refresh using HttpOnly refresh cookie + CSRF cookie
    let cancelled = false;
    void (async () => {
      const ok = await refreshSession();
      if (cancelled || !mountedRef.current) return;
      if (!ok) {
        setUser(null);
        setStatus("unauthenticated");
      }
    })();

    return () => {
      cancelled = true;
      mountedRef.current = false;
      configureAuthHandlers({ onRefresh: null, onSessionExpired: null });
    };
  }, [refreshSession, resetLocalAuthState]);

  const login = useCallback(async (email: string, password: string): Promise<AuthenticatedUser> => {
    setSessionMessage(null);
    const issued = await loginClinician(email, password);
    let verifiedProfile = issued.user;
    try {
      verifiedProfile = await getCurrentClinicianProfile();
    } catch {
      // If /me fails right after login, clear tokens and propagate failure
      clearInMemoryAuthTokens();
      throw new Error("Unable to verify clinician profile after login.");
    }
    if (mountedRef.current) {
      setUser(verifiedProfile);
      setStatus("authenticated");
      setSessionVersion((v) => v + 1);
    }
    return verifiedProfile;
  }, []);

  const registerDoctor = useCallback(
    async (payload: {
      full_name: string;
      email: string;
      password: string;
      department?: string | null;
    }): Promise<AuthenticatedUser> => {
      setSessionMessage(null);
      const issued = await registerDoctorAccount(payload);
      let verifiedProfile = issued.user;
      try {
        verifiedProfile = await getCurrentClinicianProfile();
      } catch {
        clearInMemoryAuthTokens();
        throw new Error("Account created, but unable to verify clinician session. Please sign in.");
      }
      if (mountedRef.current) {
        setUser(verifiedProfile);
        setStatus("authenticated");
        setSessionVersion((v) => v + 1);
      }
      return verifiedProfile;
    },
    [],
  );

  const logout = useCallback(async (): Promise<void> => {
    try {
      await logoutClinician();
    } catch {
      // Backend revocation is best-effort if network/session already dropped; always clear locally
    } finally {
      resetLocalAuthState();
      router.replace("/login");
    }
  }, [resetLocalAuthState, router]);

  const logoutAll = useCallback(async (): Promise<void> => {
    try {
      await logoutAllClinicianSessions();
    } catch {
      // Always clear local state even if session was already revoked
    } finally {
      resetLocalAuthState("Signed out of all active sessions.");
      router.replace("/login");
    }
  }, [resetLocalAuthState, router]);

  const clearSessionMessage = useCallback(() => {
    setSessionMessage(null);
  }, []);

  const value = useMemo(
    () => ({
      status,
      user,
      isAuthenticated: status === "authenticated" && user !== null,
      isLoading: status === "loading",
      sessionVersion,
      sessionMessage,
      login,
      registerDoctor,
      logout,
      logoutAll,
      refreshSession,
      clearSessionMessage,
    }),
    [
      status,
      user,
      sessionVersion,
      sessionMessage,
      login,
      registerDoctor,
      logout,
      logoutAll,
      refreshSession,
      clearSessionMessage,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
