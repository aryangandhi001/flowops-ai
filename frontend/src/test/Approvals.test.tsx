import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ApprovalView } from "../api/types";
import { ApprovalCard } from "../views/Approvals";
import { mockFetch, renderWithProviders } from "./render";

const approval: ApprovalView = {
  id: "aa000000-0000-4000-8000-000000000002", status: "pending", action_type: "refund.process",
  entity_type: "refund_request", entity_id: 1, amount: "14160.00",
  reason: "cumulative refunds 14160.00 exceed the limit 10000.00", policy_refs: [], payload: {},
  required_role: "finance_manager", requested_by_user_id: 6, requested_by_run_id: "3f8c1b52-0000-4000-8000-000000000001",
  decided_by_user_id: null, decided_at: null, expires_at: "2026-10-22T10:00:00Z", executed_at: null,
};

afterEach(() => vi.unstubAllGlobals());

describe("approval actions", () => {
  it("approves with the note and shows the resumed run", async () => {
    const calls = mockFetch({ status: 200, body: { ...approval, status: "approved",
      run: { id: approval.requested_by_run_id, status: "completed", outcome: {} } } });
    renderWithProviders(<ApprovalCard approval={approval} />);
    await userEvent.type(screen.getByLabelText("Note"), "photos checked");
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/Approved/)).toBeInTheDocument();
    expect(screen.getByText("Completed")).toBeInTheDocument();
    const [call] = calls;
    expect(call?.url).toBe(`/api/v1/approvals/${approval.id}/decision`);
    expect(JSON.parse(String(call?.init.body))).toEqual({ decision: "approve", note: "photos checked" });
    expect((call?.init.headers as Record<string, string>)["Idempotency-Key"]).toMatch(/[0-9a-f-]{36}/);
  });

  it("rejects without a note", async () => {
    const calls = mockFetch({ status: 200, body: { ...approval, status: "rejected", run: null } });
    renderWithProviders(<ApprovalCard approval={approval} />);
    await userEvent.click(screen.getByRole("button", { name: "Reject" }));
    expect(await screen.findByText("Rejected")).toBeInTheDocument();
    expect(JSON.parse(String(calls[0]?.init.body))).toEqual({ decision: "reject", note: null });
  });

  it("shows the API's reason when the decision is refused, and keeps the buttons", async () => {
    mockFetch({ status: 403, body: { code: "SELF_APPROVAL_FORBIDDEN", detail: "the requester cannot approve their own request" } });
    renderWithProviders(<ApprovalCard approval={approval} />);
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("SELF_APPROVAL_FORBIDDEN");
    expect(alert).toHaveTextContent("cannot approve their own request");
    expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled();
  });
});
