import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { api, getToken, setToken } from "../api/client";
import { App } from "../App";
import { AuthProvider } from "../auth";
import { mockFetch, renderWithProviders } from "./render";

afterEach(() => {
  vi.unstubAllGlobals();
  setToken(null);
});

const USER = {
  id: 7, email: "ops@acme.example", display_name: "Ops", role: "support_agent",
  permissions: ["support.read"], must_change_password: false,
};
const issued = (user = USER) => ({ access_token: "tok-1", token_type: "bearer", expires_in: 28800, user });

describe("a restart while signed in (gap P14)", () => {
  it("keeps the session, says the server is restarting, and recovers by itself", async () => {
    setToken("tok-kept");
    mockFetch(
      { status: 503, body: { code: "SERVICE_UNAVAILABLE", detail: "FlowOps is restarting or under maintenance; retry shortly" } },
      { status: 200, body: USER },
    );   // later dashboard reads get the 500 fallback; not under test
    renderWithProviders(<AuthProvider><App /></AuthProvider>);
    expect(await screen.findByRole("heading", { name: "FlowOps is restarting" })).toBeInTheDocument();
    expect(screen.getByText(/You are still signed in/)).toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Sign in" })).not.toBeInTheDocument();
    expect(getToken()).toBe("tok-kept");
    // retried after the backoff (no Retry-After here: 1 s), then the workspace opens
    expect(await screen.findByRole("complementary", { name: "Main navigation" }, { timeout: 4000 })).toBeInTheDocument();
  });
});

describe("sign-in", () => {
  it("signs in with email and password, and hides development sign-in in production", async () => {
    const calls = mockFetch(
      { status: 200, body: { password_login: true, dev_login: false } },
      { status: 200, body: issued() },
    );   // later dashboard reads get the 500 fallback and show an error box; not under test
    renderWithProviders(<AuthProvider><App /></AuthProvider>);
    expect(await screen.findByRole("form", { name: "Sign in" })).toBeInTheDocument();
    await waitFor(() => expect(calls.length).toBe(1));
    expect(screen.queryByText(/Development sign-in/)).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Email"), "ops@acme.example");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse battery staple");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(getToken()).toBe("tok-1"));
    const login = calls[1];
    expect(login?.url).toBe("/api/v1/auth/login");
    expect(JSON.parse(String(login?.init.body))).toEqual({ email: "ops@acme.example", password: "correct horse battery staple" });
  });

  it("offers development sign-in only when the API says so", async () => {
    mockFetch({ status: 200, body: { password_login: true, dev_login: true } });
    renderWithProviders(<AuthProvider><App /></AuthProvider>);
    expect(await screen.findByText(/Development sign-in/)).toBeInTheDocument();
  });

  it("shows the API's error for a wrong password", async () => {
    mockFetch(
      { status: 200, body: { password_login: true, dev_login: false } },
      { status: 401, body: { code: "UNAUTHENTICATED", detail: "invalid email or password, or the account is temporarily locked" } },
    );
    renderWithProviders(<AuthProvider><App /></AuthProvider>);
    await userEvent.type(await screen.findByLabelText("Email"), "ops@acme.example");
    await userEvent.type(screen.getByLabelText("Password"), "wrong wrong wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("temporarily locked");
    expect(getToken()).toBeNull();
  });

  it("forces a new password before anything else, then continues", async () => {
    const calls = mockFetch(
      { status: 200, body: { password_login: true, dev_login: false } },
      { status: 200, body: issued({ ...USER, must_change_password: true }) },
      { status: 200, body: { ...issued(), access_token: "tok-2" } },
    );
    renderWithProviders(<AuthProvider><App /></AuthProvider>);
    await userEvent.type(await screen.findByLabelText("Email"), "ops@acme.example");
    await userEvent.type(screen.getByLabelText("Password"), "temporary passphrase 1");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("heading", { name: "Choose a new password" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Current password"), "temporary passphrase 1");
    await userEvent.type(screen.getByLabelText("New password"), "my own long passphrase");
    await userEvent.type(screen.getByLabelText("Repeat new password"), "my own long passphrase");
    await userEvent.click(screen.getByRole("button", { name: "Save new password" }));
    await waitFor(() => expect(getToken()).toBe("tok-2"));
    expect(calls[2]?.url).toBe("/api/v1/auth/change-password");
  });

  it("refuses mismatched new passwords without calling the API", async () => {
    const calls = mockFetch(
      { status: 200, body: { password_login: true, dev_login: false } },
      { status: 200, body: issued({ ...USER, must_change_password: true }) },
    );
    renderWithProviders(<AuthProvider><App /></AuthProvider>);
    await userEvent.type(await screen.findByLabelText("Email"), "ops@acme.example");
    await userEvent.type(screen.getByLabelText("Password"), "temporary passphrase 1");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await userEvent.type(await screen.findByLabelText("Current password"), "temporary passphrase 1");
    await userEvent.type(screen.getByLabelText("New password"), "my own long passphrase");
    await userEvent.type(screen.getByLabelText("Repeat new password"), "something else entirely");
    await userEvent.click(screen.getByRole("button", { name: "Save new password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("differ");
    expect(calls.length).toBe(2);
  });
});

describe("revoked or expired token", () => {
  it("drops the token on a 401 so the app returns to sign-in", async () => {
    setToken("old");
    const seen = vi.fn();
    window.addEventListener("flowops:signed-out", seen);
    mockFetch({ status: 401, body: { code: "UNAUTHENTICATED", detail: "token was revoked" } });
    await expect(api.get("/support/tickets")).rejects.toMatchObject({ status: 401 });
    expect(getToken()).toBeNull();
    expect(seen).toHaveBeenCalledOnce();
    window.removeEventListener("flowops:signed-out", seen);
  });
});
