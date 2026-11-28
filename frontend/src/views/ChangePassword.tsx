import { CheckCircle2 } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useAuth } from "../auth";
import { ErrorAlert } from "../components/errors";
import { Field } from "../components/forms";
import { Button, Card, PageHeader } from "../components/ui";
import { AuthFrame } from "./Login";
import { MfaCard } from "./Mfa";

/** Own password change. ``forced``: shown instead of the app until a temporary password is replaced. */
export function ChangePassword({ forced = false }: { forced?: boolean }) {
  const { changePassword, logout } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const mismatch = repeat.length > 0 && next !== repeat;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setDone(false);
    if (next !== repeat) {
      setError(new Error("The two new passwords differ."));
      return;
    }
    setBusy(true);
    try {
      await changePassword(current, next);
      setCurrent("");
      setNext("");
      setRepeat("");
      setDone(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const form = (
    <form onSubmit={submit} aria-label="Change password" className="stack">
      <Field label="Current password">
        {(id) => <input id={id} type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required />}
      </Field>
      <Field label="New password" hint="At least 12 characters. A phrase of several words works well.">
        {(id, d) => <input id={id} aria-describedby={d} type="password" autoComplete="new-password" minLength={12} value={next} onChange={(e) => setNext(e.target.value)} required />}
      </Field>
      <Field label="Repeat new password" error={mismatch ? "The two new passwords differ." : undefined}>
        {(id, d) => <input id={id} aria-describedby={d} aria-invalid={mismatch || undefined} type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} required />}
      </Field>
      {error !== null && <ErrorAlert error={error} />}
      {done && <div className="alert success" role="status"><CheckCircle2 aria-hidden="true" /><div className="alert-title">Password changed.</div></div>}
      <div className="form-actions" style={{ justifyContent: "flex-start" }}>
        <Button type="submit" loading={busy}>{busy ? "Saving…" : "Save new password"}</Button>
        {forced && <Button type="button" variant="secondary" onClick={() => void logout()}>Sign out</Button>}
      </div>
    </form>
  );

  if (forced) {
    return (
      <AuthFrame>
        <h1>Choose a new password</h1>
        <p className="intro">Your account has a temporary password. Pick your own to continue. Changing it signs out your other sessions.</p>
        {form}
      </AuthFrame>
    );
  }
  return (
    <>
      <PageHeader title="Your account" description="Your password and two-step sign-in. Changing either signs out your other sessions." />
      <div className="stack" style={{ maxWidth: 560 }}>
        <Card title="Password">{form}</Card>
        <MfaCard />
      </div>
    </>
  );
}
