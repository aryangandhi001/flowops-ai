import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setToken } from "../api/client";
import type { EscalationRow } from "../api/types";
import { AuthProvider } from "../auth";
import { EscalationActions } from "../views/Escalations";
import { mockFetch, renderWithProviders } from "./render";

afterEach(() => {
  vi.unstubAllGlobals();
  setToken(null);
});

const ROW: EscalationRow = {
  id: 5, workflow_run_id: null, entity_type: "support_ticket", entity_id: "TKT-1", reason_code: "ambiguous_match",
  details: { summary: "two orders match" }, assigned_role: "support_agent", status: "open",
  created_at: "2026-10-20T10:00:00Z", resolved_at: null, resolution_note: null,
};
const me = (role: string, permissions: string[] = []) => ({
  id: 1, email: "x@y.z", display_name: "X", role, permissions, must_change_password: false,
});

async function renderAs(role: string, permissions: string[] = [], row = ROW, ...more: { status: number; body: unknown }[]) {
  setToken("tok");
  const calls = mockFetch({ status: 200, body: me(role, permissions) }, ...more);
  renderWithProviders(<AuthProvider><EscalationActions row={row} /></AuthProvider>);
  await waitFor(() => expect(calls.length).toBeGreaterThan(0));
  return calls;
}

describe("escalation actions", () => {
  it("lets the queue's role resolve with an outcome and a note", async () => {
    const calls = await renderAs("support_agent", [], ROW, { status: 201, body: { status: "succeeded" } });
    await userEvent.click(await screen.findByRole("button", { name: "Resolve…" }));
    await userEvent.selectOptions(screen.getByLabelText("Outcome"), "duplicate");
    await userEvent.type(screen.getByLabelText("What was done"), "same as TKT-0");
    await userEvent.click(screen.getByRole("button", { name: "Resolve" }));
    await waitFor(() => expect(calls.length).toBe(2));
    expect(calls[1]?.url).toBe("/api/v1/escalations/5/resolve");
    expect(JSON.parse(String(calls[1]?.init.body))).toEqual({ outcome: "duplicate", resolution_note: "same as TKT-0" });
  });

  it("acknowledges an open escalation", async () => {
    const calls = await renderAs("support_agent", [], ROW, { status: 201, body: { status: "succeeded" } });
    await userEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
    await waitFor(() => expect(calls[1]?.url).toBe("/api/v1/escalations/5/acknowledge"));
  });

  it("hides the actions from another queue", async () => {
    await renderAs("finance_analyst");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Resolve…" })).not.toBeInTheDocument());
  });

  it("shows them to a manager with escalation.resolve", async () => {
    await renderAs("finance_manager", ["escalation.resolve"]);
    expect(await screen.findByRole("button", { name: "Resolve…" })).toBeInTheDocument();
  });

  it("shows the note instead of buttons once resolved", async () => {
    await renderAs("support_agent", [], { ...ROW, status: "resolved", resolution_note: "fixed it" });
    expect(await screen.findByText("fixed it")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
