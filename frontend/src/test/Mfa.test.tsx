import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { getToken, setToken } from "../api/client";
import { App } from "../App";
import { AuthProvider } from "../auth";
import { mockFetch, renderWithProviders } from "./render";

afterEach(() => {
  vi.unstubAllGlobals();
  setToken(null);
});

const MANAGER = {
  id: 9, email: "fm@acme.example", display_name: "Farah", role: "finance_manager",
  permissions: ["finance.read", "refund.approve"], must_change_password: false, mfa_enabled: false, mfa_required: true,
};
const CONFIG = { status: 200, body: { password_login: true, dev_login: false } };
const issued = (user: object, token = "tok-1") => ({ access_token: token, token_type: "bearer", expires_in: 28800, user });

async function signIn() {
  await userEvent.type(await screen.findByLabelText("Email"), "fm@acme.example");
  await userEvent.type(screen.getByLabelText("Password"), "my own long passphrase");
  await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("two-step sign-in", () => {
  it("asks for the code after the password and sends it with the ticket", async () => {
    const calls = mockFetch(
      CONFIG,
      { status: 200, body: { mfa_required: true, ticket: "ticket-abc", expires_in: 300 } },
      { status: 200, body: issued({ ...MANAGER, mfa_enabled: true }) },
    );
    renderWithProviders(<AuthProvider><App /></AuthProvider>);
    await signIn();
    expect(await screen.findByRole("heading", { name: "Two-step sign-in" })).toBeInTheDocument();
    expect(getToken()).toBeNull();                         // no session before the code
    const verify = screen.getByRole("button", { name: "Verify" });
    expect(verify).toBeDisabled();
    await userEvent.type(screen.getByLabelText("6-digit code"), "12 34 56");
    await userEvent.click(verify);
    await waitFor(() => expect(getToken()).toBe("tok-1"));
    expect(calls[2]?.url).toBe("/api/v1/auth/mfa/verify");
    expect(JSON.parse(String(calls[2]?.init.body))).toEqual({ ticket: "ticket-abc", code: "123456" });
  });

  it("accepts a recovery code instead, and shows a wrong code's error", async () => {
    const calls = mockFetch(
      CONFIG,
      { status: 200, body: { mfa_required: true, ticket: "ticket-abc", expires_in: 300 } },
      { status: 401, body: { code: "UNAUTHENTICATED", detail: "that code is not right" } },
    );
    renderWithProviders(<AuthProvider><App /></AuthProvider>);
    await signIn();
    await userEvent.click(await screen.findByRole("button", { name: /Use a recovery code/ }));
    await userEvent.type(screen.getByLabelText("Recovery code"), "abcd-efgh-ijkl-mnop");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("that code is not right");
    expect(JSON.parse(String(calls[2]?.init.body))).toEqual({ ticket: "ticket-abc", recovery_code: "abcd-efgh-ijkl-mnop" });
    expect(getToken()).toBeNull();
  });

  it("makes an approver set it up first, then shows the recovery codes once", async () => {
    const codes = Array.from({ length: 10 }, (_, i) => `AAAA-BBBB-CCCC-DD${String(i).padStart(2, "0")}`);
    const calls = mockFetch(
      CONFIG,
      { status: 200, body: issued(MANAGER) },
      { status: 200, body: { secret: "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP", otpauth_uri: "otpauth://totp/FlowOps:fm@acme.example?secret=JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP&issuer=FlowOps" } },
      { status: 200, body: { ...issued({ ...MANAGER, mfa_enabled: true }, "tok-2"), recovery_codes: codes } },
    );
    renderWithProviders(<AuthProvider><App /></AuthProvider>);
    await signIn();
    expect(await screen.findByRole("heading", { name: "Set up two-step sign-in" })).toBeInTheDocument();
    expect(screen.queryByRole("complementary", { name: "Main navigation" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Start set-up" }));
    expect(await screen.findByRole("img", { name: "QR code for your authenticator app" })).toBeInTheDocument();
    expect(screen.getByText("JBSW Y3DP EHPK 3PXP JBSW Y3DP EHPK 3PXP")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("6-digit code from the app"), "654321");
    await userEvent.click(screen.getByRole("button", { name: "Turn on two-step sign-in" }));
    expect(await screen.findByRole("list", { name: "Recovery codes" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem").filter((li) => li.textContent?.startsWith("AAAA"))).toHaveLength(10);
    expect(getToken()).toBe("tok-2");                      // the old session was signed out
    const go = screen.getByRole("button", { name: "Continue" });
    expect(go).toBeDisabled();                             // not before the codes are saved
    await userEvent.click(screen.getByLabelText(/I have saved these codes/));
    await userEvent.click(go);
    expect(await screen.findByRole("complementary", { name: "Main navigation" })).toBeInTheDocument();
    expect(JSON.parse(String(calls[3]?.init.body))).toEqual({ code: "654321" });
  });
});
