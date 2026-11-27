import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { setToken } from "../api/client";
import type { RefundDetail } from "../api/types";
import { AuthProvider } from "../auth";
import { RefundDrawer } from "../views/Finance";
import { renderWithProviders } from "./render";

afterEach(() => {
  vi.unstubAllGlobals();
  setToken(null);
});

const DUE: RefundDetail = {
  id: 18, refund_number: "RF-1018", invoice_number: "INV-1001", customer_number: "CUST-1001", company: "ABC Technologies",
  ticket_number: "TKT-1042", amount: "14160.00", reason_code: "damaged_item", status: "processing", gateway_reference: null,
  failure_reason: null, created_at: "2026-10-20T09:00:00Z", processed_at: null, awaiting_payout: true, payout: null,
  paid_with: [{ payment_reference: "HDFC-IN-778812", method: "bank_transfer", payer_name: "ABC Technologies Pvt Ltd",
    amount: "141600.00", received_at: "2026-10-10T06:30:00Z" }],
};
const PAID: RefundDetail = {
  ...DUE, status: "processed", awaiting_payout: false, gateway_reference: "HDFCN52026102012345678",
  processed_at: "2026-10-20T10:00:00Z",
  payout: { reference: "HDFCN52026102012345678", method: "neft", amount: "14160.00", paid_on: "2026-10-20", note: null,
    recorded_by_name: "Farah Analyst", created_at: "2026-10-20T10:00:00Z" },
};
const me = (role: string, permissions: string[]) => ({
  id: 1, email: "x@y.z", display_name: "X", role, permissions, must_change_password: false,
});
const ANALYST = ["finance.read", "refund.process"];
const MANAGER = [...ANALYST, "refund.approve"];

/** Answer by URL (the drawer loads the user, the server config and the refund in parallel). */
function serve(routes: Record<string, unknown>, posts: { url: string; body: unknown }[] = []) {
  vi.stubGlobal("fetch", vi.fn(async (url: string, init: RequestInit) => {
    if ((init.method ?? "GET") !== "GET") {
      posts.push({ url, body: JSON.parse(String(init.body ?? "{}")) });
      return new Response(JSON.stringify({ status: "succeeded", run_id: "r1", tool: "record_refund_payout", result: {} }), { status: 201 });
    }
    const key = Object.keys(routes).find((k) => url.startsWith(k));
    return new Response(JSON.stringify(key ? routes[key] : { detail: "no mock" }), { status: key ? 200 : 500, headers: { "Content-Type": "application/json" } });
  }));
  return posts;
}

function open(refund: RefundDetail, role: string, permissions: string[], mode = "manual") {
  setToken("tok");
  const posts = serve({
    "/api/v1/me": me(role, permissions),
    "/api/v1/auth/config": { password_login: true, dev_login: false, version: "1.1.0", payout_mode: mode, business_date: "2026-10-20" },
    [`/api/v1/finance/refunds/${refund.refund_number}`]: refund,
  });
  renderWithProviders(<AuthProvider><RefundDrawer refund={refund} onClose={() => undefined} /></AuthProvider>);
  return posts;
}

describe("refund payouts (manual mode)", () => {
  it("shows what to pay and how the customer paid", async () => {
    open(DUE, "finance_analyst", ANALYST);
    expect(await screen.findByText("Approved: pay it from your bank")).toBeInTheDocument();
    expect(screen.getAllByText("Payout due").length).toBeGreaterThan(0);
    expect(await screen.findByText("HDFC-IN-778812")).toBeInTheDocument();
    expect(screen.getByLabelText("Amount paid")).toHaveValue("₹14,160.00");
  });

  it("records the UTR after a confirmation that repeats it", async () => {
    const posts = open(DUE, "finance_analyst", ANALYST);
    await userEvent.type(await screen.findByLabelText("Bank reference (UTR)"), "hdfcn5 2026-1020 12345678");
    await userEvent.selectOptions(screen.getByLabelText("Paid by"), "rtgs");
    await userEvent.click(screen.getByRole("button", { name: "Record payout" }));
    const dialog = await screen.findByRole("dialog", { name: "Record the payout for RF-1018?" });
    expect(within(dialog).getByText("HDFCN52026102012345678")).toBeInTheDocument();
    expect(posts).toHaveLength(0);
    await userEvent.click(within(dialog).getByRole("button", { name: "Yes, mark it paid" }));
    await waitFor(() => expect(posts).toHaveLength(1));
    expect(posts[0]?.url).toBe("/api/v1/finance/refunds/RF-1018/payout");
    expect(posts[0]?.body).toEqual({ reference: "HDFCN52026102012345678", method: "rtgs", amount: "14160.00", paid_on: "2026-10-20" });
  });

  it("refuses a reference that cannot be a UTR before asking", async () => {
    const posts = open(DUE, "finance_analyst", ANALYST);
    await userEvent.type(await screen.findByLabelText("Bank reference (UTR)"), "12-34");
    await userEvent.click(screen.getByRole("button", { name: "Record payout" }));
    expect(await screen.findByText(/6 to 22 letters and digits/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: /Record the payout/ })).not.toBeInTheDocument();   // the drawer is a dialog too
    expect(posts).toHaveLength(0);
  });

  it("shows the recorded payout; only a finance manager may correct it", async () => {
    open(PAID, "finance_manager", MANAGER);
    expect(await screen.findByText("Bank payout")).toBeInTheDocument();
    expect(screen.getAllByText("HDFCN52026102012345678").length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Correct reference" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Bank reference (UTR)")).not.toBeInTheDocument();
  });

  it("hides the correction from an analyst", async () => {
    open(PAID, "finance_analyst", ANALYST);
    expect(await screen.findByText("Bank payout")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Correct reference" })).not.toBeInTheDocument();
  });
});

describe("refunds in simulated mode", () => {
  it("keeps the payout status check and no payout form", async () => {
    open({ ...DUE, awaiting_payout: false, paid_with: [] }, "finance_analyst", ANALYST, "simulated");
    expect(await screen.findByRole("button", { name: "Check payout status" })).toBeInTheDocument();
    expect(screen.queryByLabelText("Bank reference (UTR)")).not.toBeInTheDocument();
  });
});
