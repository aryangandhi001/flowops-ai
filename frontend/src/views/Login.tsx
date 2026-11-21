import { useState, type FormEvent } from "react";
import { useAuth } from "../auth";
import { ErrorBox } from "../components/states";

// Development auth (04 §1): the API issues a token for a seeded user's email. The suggestions are
// the documented seed accounts, offered for convenience; any active seeded email works.
const SEED_ACCOUNTS = [
  "support.agent1@flowops.local",
  "finance.analyst1@flowops.local",
  "finance.manager1@flowops.local",
  "sales.rep1@flowops.local",
  "sales.manager1@flowops.local",
  "admin@flowops.local",
];

export function Login() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email.trim());
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login">
      <h1>FlowOps AI</h1>
      <p className="dev-note">Development sign-in: no passwords, seeded users only. Not production auth.</p>
      <form onSubmit={submit}>
        <label>
          Email
          <input list="seed-accounts" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <datalist id="seed-accounts">
          {SEED_ACCOUNTS.map((a) => <option key={a} value={a} />)}
        </datalist>
        <button disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
      {error !== null && <ErrorBox error={error} />}
    </div>
  );
}
