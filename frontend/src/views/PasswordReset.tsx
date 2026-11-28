// Forgot password by email (Phase 12): ask for a link, then choose a new password from it.
// Both pages are public and sit in the sign-in frame. The request page always says the same
// thing, whether or not the email has an account.
import { CheckCircle2, MailCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { ErrorAlert } from "../components/errors";
import { Field } from "../components/forms";
import { Button } from "../components/ui";
import { fieldErrors } from "../lib/errors";
import { AuthFrame } from "./Login";

type Message = { detail: string };

export function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setSent((await api.post<Message>("/auth/password-reset/request", { email: email.trim() })).detail);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  return (
    <AuthFrame>
      <h1>Forgot your password?</h1>
      {sent ? (
        <div className="stack">
          <div className="alert success" role="status"><MailCheck aria-hidden="true" /><div><div className="alert-title">Check your email</div><div className="alert-text">{sent}</div></div></div>
          <p className="muted small">No email after a few minutes? Check spam, or ask an administrator to reset your password.</p>
          <Link to="/">Back to sign in</Link>
        </div>
      ) : (
        <form onSubmit={submit} aria-label="Request a password reset" className="stack">
          <p className="intro">Enter the email you sign in with. We'll send a link to choose a new password.</p>
          <Field label="Email">
            {(id) => <input id={id} type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />}
          </Field>
          {error !== null && <ErrorAlert error={error} />}
          <Button type="submit" loading={busy} style={{ width: "100%", height: 42 }}>Send the link</Button>
          <Link to="/" className="small">Back to sign in</Link>
        </form>
      )}
    </AuthFrame>
  );
}

export function ResetPassword() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const mismatch = repeat.length > 0 && repeat !== password ? "The two passwords differ." : undefined;
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (mismatch) return;
    setBusy(true);
    setError(null);
    try {
      setDone((await api.post<Message>("/auth/password-reset/confirm", { token, new_password: password })).detail);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  const errors = fieldErrors(error);
  return (
    <AuthFrame>
      <h1>Choose a new password</h1>
      {!token ? (
        <div className="stack">
          <div className="alert warning" role="status"><div><div className="alert-title">This link is incomplete</div><div className="alert-text">Open the link from the email again, or ask for a new one.</div></div></div>
          <Link to="/forgot-password">Ask for a new link</Link>
        </div>
      ) : done ? (
        <div className="stack">
          <div className="alert success" role="status"><CheckCircle2 aria-hidden="true" /><div><div className="alert-title">Password changed</div><div className="alert-text">{done}</div></div></div>
          <Button onClick={() => navigate("/", { replace: true })}>Sign in</Button>
        </div>
      ) : (
        <form onSubmit={submit} aria-label="Choose a new password" className="stack">
          <p className="intro">At least 12 characters; a few words you will remember work well. Every device signed in to your account will be signed out.</p>
          <Field label="New password" error={errors.new_password}>
            {(id, d) => <input id={id} aria-describedby={d} type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={12} autoFocus />}
          </Field>
          <Field label="Repeat new password" error={mismatch}>
            {(id, d) => <input id={id} aria-describedby={d} type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} required />}
          </Field>
          {error !== null && !errors.new_password && <ErrorAlert error={error} />}
          <Button type="submit" loading={busy} disabled={Boolean(mismatch)} style={{ width: "100%", height: 42 }}>Save new password</Button>
          <Link to="/forgot-password" className="small">Link expired? Ask for a new one</Link>
        </form>
      )}
    </AuthFrame>
  );
}
