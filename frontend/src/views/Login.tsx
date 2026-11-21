import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AuthConfig } from "../api/types";
import { useAuth } from "../auth";
import { ErrorBox } from "../components/states";

// Seeded demo accounts for development sign-in only; the API refuses it in production.
const SEED_ACCOUNTS = [
  "support.agent1@flowops.local",
  "finance.analyst1@flowops.local",
  "finance.manager1@flowops.local",
  "sales.rep1@flowops.local",
  "sales.manager1@flowops.local",
  "admin@flowops.local",
];

export function Login() {
  const { login, devLogin } = useAuth();
  const config = useQuery({ queryKey: ["auth-config"], queryFn: () => api.get<AuthConfig>("/auth/config") });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [devEmail, setDevEmail] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    void run(() => login(email.trim(), password));
  }

  function submitDev(e: FormEvent) {
    e.preventDefault();
    void run(() => devLogin(devEmail.trim()));
  }

  return (
    <div className="login">
      <h1>FlowOps AI</h1>
      <form onSubmit={submit} aria-label="Sign in">
        <label>
          Email
          <input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <label>
          Password
          <input type="password" autoComplete="current-password" value={password}
            onChange={(e) => setPassword(e.target.value)} required />
        </label>
        <button disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
        <p className="muted small">Forgot your password? Ask an administrator to reset it.</p>
      </form>
      {error !== null && <ErrorBox error={error} />}
      {config.data?.dev_login && (
        <details className="dev-login">
          <summary>Development sign-in (seeded demo users, no password)</summary>
          <form onSubmit={submitDev} aria-label="Development sign-in">
            <p className="dev-note">Not available in production (FLOWOPS_ENV=prod).</p>
            <label>
              Seeded email
              <input list="seed-accounts" value={devEmail} onChange={(e) => setDevEmail(e.target.value)} required />
            </label>
            <datalist id="seed-accounts">
              {SEED_ACCOUNTS.map((a) => <option key={a} value={a} />)}
            </datalist>
            <button className="secondary" disabled={busy}>Use demo account</button>
          </form>
        </details>
      )}
    </div>
  );
}
