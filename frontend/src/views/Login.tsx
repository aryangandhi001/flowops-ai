import { useQuery } from "@tanstack/react-query";
import { CirclePlay, ClipboardCheck, ScrollText, ShieldCheck } from "lucide-react";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { AuthConfig } from "../api/types";
import { useAuth } from "../auth";
import { ErrorAlert } from "../components/errors";
import { Field } from "../components/forms";
import { Button } from "../components/ui";
import { timeUntil } from "../lib/format";
import { MfaCodeStep } from "./Mfa";

// Seeded demo accounts for development sign-in only; the API refuses it in production.
const SEED_ACCOUNTS = [
  "support.agent1@flowops.local", "finance.analyst1@flowops.local", "finance.manager1@flowops.local",
  "sales.rep1@flowops.local", "sales.manager1@flowops.local", "admin@flowops.local",
];

/** The two-panel frame of the sign-in and password screens. */
export function AuthFrame({ children }: { children: ReactNode }) {
  return (
    <div className="auth">
      <aside className="auth-brand">
        <div>
          <div className="brand" style={{ padding: 0 }}>
            <div className="brand-mark" aria-hidden="true">F</div>
            <div className="brand-name" style={{ fontSize: 18 }}>FlowOps</div>
          </div>
          <h2 style={{ marginTop: 48 }}>Sales, support and finance in one controlled workspace.</h2>
          <p className="lead">Every action is checked against your policies, approved by the right person, and recorded.</p>
          <ul className="auth-points">
            <li><ShieldCheck aria-hidden="true" /><div><strong>Policy-checked actions</strong>Refunds, discounts and credits follow the limits you set.</div></li>
            <li><ClipboardCheck aria-hidden="true" /><div><strong>Approvals that cannot be skipped</strong>Above the limit, a manager decides; nobody approves their own request.</div></li>
            <li><ScrollText aria-hidden="true" /><div><strong>A tamper-evident audit trail</strong>Who did what, when, and under which policy version.</div></li>
          </ul>
        </div>
        <div className="auth-foot">Your data stays on your own server.</div>
      </aside>
      <main className="auth-panel">
        <div className="auth-card">{children}</div>
      </main>
    </div>
  );
}

/** The public demo's way in: a guest account for this visit, deleted at the next reset. */
function DemoEntry({ resetsAt, busy, error, onEnter }: { resetsAt: string; busy: boolean; error: unknown; onEnter: () => void }) {
  return (
    <section className="demo-entry" aria-labelledby="demo-entry-title">
      <h2 id="demo-entry-title">Try FlowOps without an account</h2>
      <p>Explore the sample company as a guest: start sales, support and finance work and watch every step get checked. Approvals and payments stay with staff.</p>
      {error !== null && <div style={{ marginBottom: 12 }}><ErrorAlert error={error} /></div>}
      <Button icon={CirclePlay} loading={busy} onClick={onEnter} style={{ width: "100%", height: 42 }}>{busy ? "Opening the demo…" : "Enter the demo"}</Button>
      <p className="small muted">The sample data is restored {timeUntil(resetsAt)}; what visitors do is deleted then. Please don't type personal details.</p>
    </section>
  );
}

export function Login() {
  const { login, devLogin, enterDemo, mfa } = useAuth();
  const config = useQuery({ queryKey: ["auth-config"], queryFn: () => api.get<AuthConfig>("/auth/config") });
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [devEmail, setDevEmail] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [entering, setEntering] = useState(false);
  const [demoError, setDemoError] = useState<unknown>(null);
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    if (sessionStorage.getItem("flowops.expired")) {
      setExpired(true);
      sessionStorage.removeItem("flowops.expired");
    }
  }, []);

  async function run(action: () => Promise<void>, setLoading = setBusy, setFailure = setError) {
    setLoading(true);
    setFailure(null);
    try {
      await action();
    } catch (err) {
      setFailure(err);
    } finally {
      setLoading(false);
    }
  }

  if (mfa) return <AuthFrame><MfaCodeStep /></AuthFrame>;
  return (
    <AuthFrame>
      {config.data?.demo && (
        <>
          <DemoEntry resetsAt={config.data.demo.resets_at} busy={entering} error={demoError} onEnter={() => void run(enterDemo, setEntering, setDemoError)} />
          <div className="auth-divider">or sign in as staff</div>
        </>
      )}
      <h1>Sign in</h1>
      <p className="intro">Welcome back. Use the email and password your administrator gave you.</p>
      {expired && (
        <div className="alert info" role="status" style={{ marginBottom: 16 }}>
          <div><div className="alert-title">Your session ended</div><div className="alert-text">{config.data?.demo ? "Demo sessions end when the sample data is restored. Enter again for a fresh start, or sign in." : "For your security, please sign in again."}</div></div>
        </div>
      )}
      <form onSubmit={(e: FormEvent) => { e.preventDefault(); void run(() => login(email.trim(), password)); }} aria-label="Sign in" className="stack">
        <Field label="Email">
          {(id) => <input id={id} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />}
        </Field>
        <Field label="Password">
          {(id) => <input id={id} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />}
        </Field>
        {error !== null && <ErrorAlert error={error} />}
        <Button type="submit" loading={busy} style={{ width: "100%", height: 42 }}>{busy ? "Signing in…" : "Sign in"}</Button>
        {config.data?.password_reset
          ? <Link to="/forgot-password" className="small">Forgot your password?</Link>
          : <p className="muted small">Forgot your password? Ask an administrator to reset it.</p>}
      </form>
      {config.data?.dev_login && (
        <details className="tech" style={{ marginTop: 32 }}>
          <summary>Development sign-in (seeded demo users, no password)</summary>
          <form onSubmit={(e: FormEvent) => { e.preventDefault(); void run(() => devLogin(devEmail.trim())); }} aria-label="Development sign-in" className="stack-sm" style={{ marginTop: 12 }}>
            <p className="small" style={{ color: "var(--warning)" }}>Not available in production (FLOWOPS_ENV=prod).</p>
            <Field label="Seeded email">
              {(id) => <input id={id} list="seed-accounts" value={devEmail} onChange={(e) => setDevEmail(e.target.value)} required />}
            </Field>
            <datalist id="seed-accounts">{SEED_ACCOUNTS.map((a) => <option key={a} value={a} />)}</datalist>
            <Button type="submit" variant="secondary" disabled={busy}>Use demo account</Button>
          </form>
        </details>
      )}
    </AuthFrame>
  );
}
