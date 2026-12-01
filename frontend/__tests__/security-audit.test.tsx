import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { SecurityOverviewView } from "@/components/admin/SecurityOverviewView";
import * as apiClient from "@/lib/api/client";
import nextConfig from "../next.config";

jest.mock("@/lib/api/client", () => {
  const actual = jest.requireActual("@/lib/api/client");
  return {
    ...actual,
    getSecurityOverview: jest.fn(),
    listAuditLogs: jest.fn(),
    verifyAuditLogChain: jest.fn(),
  };
});

const mockedGetSecurityOverview = apiClient.getSecurityOverview as jest.MockedFunction<
  typeof apiClient.getSecurityOverview
>;
const mockedListAuditLogs = apiClient.listAuditLogs as jest.MockedFunction<
  typeof apiClient.listAuditLogs
>;
const mockedVerifyAuditLogChain = apiClient.verifyAuditLogChain as jest.MockedFunction<
  typeof apiClient.verifyAuditLogChain
>;

describe("Phase 6E Security Audit UI & Frontend Hardening", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    window.localStorage.clear();
    window.sessionStorage.clear();

    mockedGetSecurityOverview.mockResolvedValue({
      total_accounts: 4,
      active_accounts: 4,
      inactive_accounts: 0,
      locked_accounts: 0,
      accounts_by_role: { admin: 1, doctor: 2, auditor: 1 },
      active_sessions: 2,
      auth_enabled: true,
      jwt_configured: true,
      rbac_enforced: true,
      patient_assignment_enforced: true,
    });

    mockedListAuditLogs.mockResolvedValue({
      items: [
        {
          id: 12,
          event_id: "evt-00012",
          occurred_at: "2026-12-01T11:10:00Z",
          actor_user_id: 1,
          actor_role: "admin",
          action: "auth.login.success",
          resource_type: "auth_session",
          resource_id: "sess-abc123456789",
          subject_id: null,
          outcome: "success",
          http_status: 200,
          request_id: "req-1234567890ab",
          ip_address: "127.0.0.1",
          user_agent: "Jest",
          details: {},
          previous_hash: "0".repeat(64),
          event_hash: "a".repeat(64),
        },
        {
          id: 11,
          event_id: "evt-00011",
          occurred_at: "2026-12-01T11:09:00Z",
          actor_user_id: 2,
          actor_role: "doctor",
          action: "authz.patient_access.denied",
          resource_type: "patient",
          resource_id: "10001",
          subject_id: 10001,
          outcome: "denied",
          http_status: 403,
          request_id: "req-denied-0001",
          ip_address: "127.0.0.1",
          user_agent: "Jest",
          details: { reason: "no_active_assignment" },
          previous_hash: "0".repeat(64),
          event_hash: "b".repeat(64),
        },
      ],
      pagination: { total: 2, limit: 25, offset: 0, has_more: false },
    });
  });

  test("renders read-only audit trail, verifies intact hash chain, and exposes zero delete/edit controls", async () => {
    mockedVerifyAuditLogChain.mockResolvedValue({
      valid: true,
      checked_count: 12,
      latest_event_id: "evt-00012",
      latest_event_hash: "a".repeat(64),
      first_invalid_id: null,
      first_invalid_event_id: null,
      failure_reason: null,
      verified_at: "2026-12-01T11:11:00Z",
      chain_limitation_note: "Database-local SHA-256 hash chaining detects post-hoc row edits.",
    });

    render(<SecurityOverviewView />);

    await waitFor(() => {
      expect(screen.getByText("Tamper-Evident Security Audit Trail")).toBeInTheDocument();
    });

    expect(screen.getByText("auth.login.success")).toBeInTheDocument();
    expect(screen.getByText("authz.patient_access.denied")).toBeInTheDocument();

    // Strictly read-only: no delete, edit, or clear controls exist
    expect(screen.queryByRole("button", { name: /delete/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /edit/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /clear/i })).not.toBeInTheDocument();

    // Verify Hash Chain button calls read-only verification endpoint and displays intact status
    fireEvent.click(screen.getByRole("button", { name: /verify hash chain/i }));

    await waitFor(() => {
      expect(mockedVerifyAuditLogChain).toHaveBeenCalledTimes(1);
      expect(screen.getByText(/Hash Chain Verified Intact \(12 events checked\)/i)).toBeInTheDocument();
    });

    // Zero tokens in browser Web Storage
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
  });

  test("displays integrity failure alert when hash-chain verification reports tampering", async () => {
    mockedVerifyAuditLogChain.mockResolvedValue({
      valid: false,
      checked_count: 7,
      latest_event_id: "evt-00006",
      latest_event_hash: "c".repeat(64),
      first_invalid_id: 7,
      first_invalid_event_id: "evt-00007",
      failure_reason: "event_hash_mismatch",
      verified_at: "2026-12-01T11:12:00Z",
      chain_limitation_note: "External anchoring recommended for production.",
    });

    render(<SecurityOverviewView />);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /verify hash chain/i })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: /verify hash chain/i }));

    await waitFor(() => {
      expect(
        screen.getByText(/Hash Chain Integrity Failure at Event #7 \(event_hash_mismatch\)/i),
      ).toBeInTheDocument();
    });
  });

  test("next.config.ts defines defensive security headers without X-Powered-By", async () => {
    expect(nextConfig.poweredByHeader).toBe(false);
    expect(typeof nextConfig.headers).toBe("function");
    const rules = await nextConfig.headers!();
    expect(rules.length).toBeGreaterThanOrEqual(1);
    const headerMap = Object.fromEntries(rules[0].headers.map((h) => [h.key, h.value]));

    expect(headerMap["X-Content-Type-Options"]).toBe("nosniff");
    expect(headerMap["X-Frame-Options"]).toBe("DENY");
    expect(headerMap["Referrer-Policy"]).toBe("strict-origin-when-cross-origin");
    expect(headerMap["Permissions-Policy"]).toContain("camera=()");
    expect(headerMap["Content-Security-Policy"]).toContain("frame-ancestors 'none'");
  });
});
