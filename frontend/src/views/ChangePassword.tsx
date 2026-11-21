import { useState, type FormEvent } from "react";
import { useAuth } from "../auth";
import { ErrorBox } from "../components/states";

/** Own password change. ``forced``: shown instead of the app until a temporary password is replaced. */
export function ChangePassword({ forced = false }: { forced?: boolean }) {
  const { changePassword, logout } = useAuth();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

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

  return (
    <section className={forced ? "login" : undefined}>
      <h2>{forced ? "Choose a new password" : "Change password"}</h2>
      <p className="muted">
        {forced ? "Your account has a temporary password. Pick your own to continue. " : ""}
        At least 12 characters; a phrase of several words works well. Changing it signs out your other sessions.
      </p>
      <form onSubmit={submit} aria-label="Change password">
        <label>
          Current password
          <input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
        </label>
        <label>
          New password
          <input type="password" autoComplete="new-password" minLength={12} value={next} onChange={(e) => setNext(e.target.value)} required />
        </label>
        <label>
          Repeat new password
          <input type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} required />
        </label>
        <div className="actions">
          <button disabled={busy}>{busy ? "Saving…" : "Save new password"}</button>
          {forced && <button type="button" className="secondary" onClick={() => void logout()}>Sign out</button>}
        </div>
      </form>
      {done && <p className="decided" role="status">Password changed.</p>}
      {error !== null && <ErrorBox error={error} />}
    </section>
  );
}
