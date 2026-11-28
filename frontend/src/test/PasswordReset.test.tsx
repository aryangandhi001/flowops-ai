import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ForgotPassword, ResetPassword } from "../views/PasswordReset";
import { mockFetch } from "./render";

afterEach(() => vi.unstubAllGlobals());

const TOKEN = "k3mL0Qx9_vTn7Rr2pLw8ZyA1bC4dE6fG8hJ0kL2mN4o";

function at(path: string, ui: React.ReactElement) {
  return render(<MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>);
}

describe("forgot password", () => {
  it("asks for a link and shows the same answer for any email", async () => {
    const calls = mockFetch({ status: 202, body: { detail: "If an active account uses that email, a link is on its way." } });
    at("/forgot-password", <ForgotPassword />);
    await userEvent.type(screen.getByLabelText("Email"), " meera@example.in ");
    await userEvent.click(screen.getByRole("button", { name: "Send the link" }));
    expect(await screen.findByText("Check your email")).toBeInTheDocument();
    expect(calls[0]?.url).toBe("/api/v1/auth/password-reset/request");
    expect(JSON.parse(String(calls[0]?.init.body))).toEqual({ email: "meera@example.in" });
  });
});

describe("reset password", () => {
  it("sets the new password with the token from the link", async () => {
    const calls = mockFetch({ status: 200, body: { detail: "Password changed. Sign in with the new password." } });
    at(`/reset-password?token=${TOKEN}`, <ResetPassword />);
    await userEvent.type(screen.getByLabelText("New password"), "a long new passphrase");
    await userEvent.type(screen.getByLabelText("Repeat new password"), "a long new passphrase");
    await userEvent.click(screen.getByRole("button", { name: "Save new password" }));
    expect(await screen.findByText("Password changed")).toBeInTheDocument();
    expect(calls[0]?.url).toBe("/api/v1/auth/password-reset/confirm");
    expect(JSON.parse(String(calls[0]?.init.body))).toEqual({ token: TOKEN, new_password: "a long new passphrase" });
  });

  it("does not send two different passwords", async () => {
    const calls = mockFetch();
    at(`/reset-password?token=${TOKEN}`, <ResetPassword />);
    await userEvent.type(screen.getByLabelText("New password"), "a long new passphrase");
    await userEvent.type(screen.getByLabelText("Repeat new password"), "a long new passphrasf");
    expect(screen.getByText("The two passwords differ.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save new password" })).toBeDisabled();
    expect(calls).toHaveLength(0);
  });

  it("explains an expired or used link", async () => {
    mockFetch({ status: 400, body: { code: "VALIDATION_ERROR", title: "Validation failed", detail: "this reset link is invalid, already used or expired; ask for a new one" } });
    at(`/reset-password?token=${TOKEN}`, <ResetPassword />);
    await userEvent.type(screen.getByLabelText("New password"), "a long new passphrase");
    await userEvent.type(screen.getByLabelText("Repeat new password"), "a long new passphrase");
    await userEvent.click(screen.getByRole("button", { name: "Save new password" }));
    await waitFor(() => expect(screen.getByText(/already used or expired/)).toBeInTheDocument());
  });

  it("says when the link has no token", () => {
    at("/reset-password", <ResetPassword />);
    expect(screen.getByText("This link is incomplete")).toBeInTheDocument();
  });
});
