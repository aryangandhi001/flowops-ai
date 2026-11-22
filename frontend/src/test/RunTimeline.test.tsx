import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { RunDetail } from "../api/types";
import { RunTimelineView } from "../views/RunTimeline";
import { renderWithProviders } from "./render";

// A test fixture typed by the generated API types; it is never shown by the application.
const run: RunDetail = {
  id: "3f8c1b52-0000-4000-8000-000000000001",
  status: "completed",
  system_config: "flowops",
  workflow_type: "support",
  intent: "support.refund_request",
  error_code: null,
  started_at: "2026-10-20T10:00:00Z",
  finished_at: "2026-10-20T10:00:03Z",
  request_text: "One scanner kit on ORD-1001 arrived cracked; refund it.",
  outcome: {
    decision: "refund",
    summary: "Refund RF-1001 of ₹14160.00 paid (GW-1).",
    explanation: "Refunded. <img src=x onerror=alert(1)>",
    explanation_source: "llm",
  },
  steps: [
    { seq: 1, node: "understand", status: "succeeded", input: null, output: { source: "llm", category: "damaged_item" }, duration_ms: 1830 },
    { seq: 2, node: "execute", status: "succeeded", input: null, output: { remedy: "refund" }, duration_ms: 49 },
    { seq: 3, node: "verify", status: "succeeded", input: null, output: { verified: true, problems: [] }, duration_ms: 6 },
  ],
  tool_executions: [
    { id: 11, tool: "request_refund", status: "succeeded", error_code: null, args: {}, result: {},
      policy: { policy_refs: [{ key: "support.return_window_days", version: 1 }] } },
    { id: 12, tool: "process_refund", status: "approval_required", error_code: null, args: {}, result: null,
      policy: { policy_refs: [{ key: "support.refund_auto_approve_limit_inr", version: 1 }] } },
  ],
  approvals: [{ id: "aa000000-0000-4000-8000-000000000002", status: "executed", action_type: "refund.process", amount: "14160.00" }],
  escalations: [],
};

describe("run timeline", () => {
  it("shows every step with its duration and recorded facts", () => {
    renderWithProviders(<RunTimelineView run={run} />);
    const steps = within(screen.getByRole("region", { name: "Steps" }));
    expect(steps.getByText("understand")).toBeInTheDocument();
    expect(steps.getByText(/1830 ms/)).toBeInTheDocument();
    expect(steps.getAllByText(/damaged_item/).length).toBeGreaterThan(0);   // a highlight and the technical details
  });

  it("shows tool calls with their status and the policy versions applied", () => {
    renderWithProviders(<RunTimelineView run={run} />);
    const tools = within(screen.getByRole("region", { name: "Tool executions" }));
    expect(tools.getByText("process_refund")).toBeInTheDocument();
    expect(tools.getByText("Approval required")).toBeInTheDocument();
    // the policy reads as words; the exact key and version stay on hover (title)
    expect(tools.getByText("Refund auto-approve limit (v1)")).toHaveAttribute("title", "Policy applied: support.refund_auto_approve_limit_inr@1");
  });

  it("shows the approval with its amount formatted from the string", () => {
    renderWithProviders(<RunTimelineView run={run} />);
    const approvals = within(screen.getByRole("region", { name: "Approvals" }));
    expect(approvals.getByText("₹14,160.00")).toBeInTheDocument();
  });

  it("states the verification result and renders model text as text, never HTML", () => {
    const { container } = renderWithProviders(<RunTimelineView run={run} />);
    expect(screen.getByText("Verified against the database")).toBeInTheDocument();
    expect(screen.getByText(/<img src=x onerror=alert\(1\)>/)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });

  it("says when verification failed", () => {
    const failed: RunDetail = { ...run, status: "failed", error_code: "VERIFICATION_FAILED",
      steps: [{ seq: 1, node: "verify", status: "succeeded", input: null, output: { verified: false, problems: ["refund not processed"] }, duration_ms: 5 }] };
    renderWithProviders(<RunTimelineView run={failed} />);
    expect(screen.getByText("Verification failed: refund not processed")).toBeInTheDocument();
    expect(screen.getByText(/VERIFICATION_FAILED/)).toBeInTheDocument();
  });
});
