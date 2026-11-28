// Two-step sign-in (Phase 13, gap P11): the code step at sign-in, the set-up (QR code, confirm,
// recovery codes), and the card on the Account page. Approvers and admins must set it up; the
// server enforces that (403 MFA_SETUP_REQUIRED), the dashboard shows the set-up first.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Download, ShieldCheck, Smartphone } from "lucide-react";
import { lazy, Suspense, useEffect, useState, type FormEvent } from "react";
import { api, setToken } from "../api/client";
import type { MfaEnabledResponse, MfaSetup as MfaSetupData, MfaStatus, RecoveryCodes, TokenResponse } from "../api/types";
import { useAuth } from "../auth";
import { ErrorAlert } from "../components/errors";
import { Field } from "../components/forms";
import { Button, Card, StatusPill, When } from "../components/ui";
import { AuthFrame } from "./Login";

const sixDigits = (v: string) => v.replace(/\D/g, "").slice(0, 6);
// Only the set-up screen draws a QR code: load that code (and its library) when it is needed.
const QrCode = lazy(() => import("../components/QrCode").then((m) => ({ default: m.QrCode })));

/** Second sign-in step: a code from the authenticator app, or one recovery code. */
export function MfaCodeStep() {
  const { verifyMfa, cancelMfa } = useAuth();
  const [useRecovery, setUseRecovery] = useState(false);
  const [code, setCode] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await verifyMfa(useRecovery ? { recovery_code: code.trim() } : { code });
    } catch (err) {
      setError(err);
      setCode("");
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <h1>Two-step sign-in</h1>
      <p className="intro">{useRecovery
        ? "Enter one of the recovery codes you saved when you set up two-step sign-in. Each works once."
        : "Open your authenticator app and enter the 6-digit code for FlowOps."}</p>
      <form onSubmit={submit} aria-label="Two-step sign-in" className="stack">
        {useRecovery ? (
          <Field label="Recovery code">
            {(id) => <input id={id} autoComplete="off" spellCheck={false} value={code} onChange={(e) => setCode(e.target.value)} placeholder="ABCD-EFGH-IJKL-MNOP" required autoFocus />}
          </Field>
        ) : (
          <Field label="6-digit code">
            {(id) => <input id={id} className="code-input" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(sixDigits(e.target.value))} pattern="\d{6}" required autoFocus />}
          </Field>
        )}
        {error !== null && <ErrorAlert error={error} />}
        <Button type="submit" loading={busy} disabled={!useRecovery && code.length !== 6} style={{ width: "100%", height: 42 }}>Verify</Button>
        <div className="row" style={{ justifyContent: "space-between" }}>
          <button type="button" className="link-button small" onClick={() => { setUseRecovery(!useRecovery); setCode(""); setError(null); }}>
            {useRecovery ? "Use the authenticator app instead" : "Lost your phone? Use a recovery code"}
          </button>
          <button type="button" className="link-button small" onClick={cancelMfa}>Back to sign in</button>
        </div>
      </form>
    </>
  );
}

/** The ten recovery codes, shown once, with copy and download; continue only after saving. */
function RecoveryCodesList({ codes, onDone, doneLabel }: { codes: string[]; onDone: () => void; doneLabel: string }) {
  const [saved, setSaved] = useState(false);
  const [copied, setCopied] = useState(false);
  const text = `FlowOps recovery codes (each works once)\n\n${codes.join("\n")}\n`;
  const [download, setDownload] = useState("");
  useEffect(() => {          // one blob URL per list, released when the list goes away
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain" }));
    setDownload(url);
    return () => URL.revokeObjectURL(url);
  }, [text]);
  return (
    <div className="stack">
      <div className="alert warning" role="status"><div><div className="alert-title">Save these recovery codes now</div>
        <div className="alert-text">If you lose your phone, each code signs you in once. They are not shown again.</div></div></div>
      <ul className="recovery-codes" aria-label="Recovery codes">{codes.map((c) => <li key={c}><code>{c}</code></li>)}</ul>
      <div className="row">
        <Button type="button" variant="secondary" icon={Copy} onClick={() => void navigator.clipboard?.writeText(text).then(() => setCopied(true))}>{copied ? "Copied" : "Copy"}</Button>
        <a className="btn btn-secondary" href={download} download="flowops-recovery-codes.txt"><Download aria-hidden="true" />Download</a>
      </div>
      <label className="checkbox"><input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} /> I have saved these codes somewhere safe</label>
      <Button type="button" disabled={!saved} onClick={onDone}>{doneLabel}</Button>
    </div>
  );
}

/** Scan, confirm with one code, save the recovery codes. ``onEnabled`` gets the fresh session
 *  (turning MFA on signs out every older one). */
function SetupSteps({ onEnabled, onCancel }: { onEnabled: (issued: TokenResponse) => void; onCancel?: () => void }) {
  const [setup, setSetup] = useState<MfaSetupData | null>(null);
  const [issued, setIssued] = useState<MfaEnabledResponse | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  async function step<T>(action: () => Promise<T>, then: (value: T) => void) {
    setBusy(true);
    setError(null);
    try {
      then(await action());
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  if (issued) {
    return <RecoveryCodesList codes={issued.recovery_codes} doneLabel="Continue" onDone={() => onEnabled(issued)} />;
  }
  if (!setup) {
    return (
      <div className="stack">
        <ol className="steps-list">
          <li><Smartphone aria-hidden="true" />Install an authenticator app on your phone: Google Authenticator, Microsoft Authenticator or similar.</li>
          <li><ShieldCheck aria-hidden="true" />Scan the QR code FlowOps shows next, then type the 6-digit code the app gives you.</li>
        </ol>
        {error !== null && <ErrorAlert error={error} />}
        <div className="form-actions" style={{ justifyContent: "flex-start" }}>
          <Button loading={busy} onClick={() => void step(() => api.post<MfaSetupData>("/auth/mfa/setup"), setSetup)}>Start set-up</Button>
          {onCancel && <Button variant="secondary" onClick={onCancel}>Cancel</Button>}
        </div>
      </div>
    );
  }
  return (
    <form className="stack" aria-label="Confirm two-step sign-in" onSubmit={(e) => {
      e.preventDefault();
      void step(() => api.post<MfaEnabledResponse>("/auth/mfa/confirm", { code }), (r) => {
        setToken(r.access_token);    // older sessions (including this page's) were just signed out
        setIssued(r);
      });
    }}>
      <div className="mfa-scan">
        <Suspense fallback={<div className="qr" style={{ width: 184, height: 184 }} aria-hidden="true" />}>
          <QrCode value={setup.otpauth_uri} label="QR code for your authenticator app" />
        </Suspense>
        <div className="stack-sm">
          <div className="small muted">Can't scan? Enter this key in the app (time-based):</div>
          <code className="secret-key">{setup.secret.match(/.{1,4}/g)?.join(" ")}</code>
        </div>
      </div>
      <Field label="6-digit code from the app">
        {(id) => <input id={id} className="code-input" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(sixDigits(e.target.value))} pattern="\d{6}" required autoFocus />}
      </Field>
      {error !== null && <ErrorAlert error={error} />}
      <div className="form-actions" style={{ justifyContent: "flex-start" }}>
        <Button type="submit" loading={busy} disabled={code.length !== 6}>Turn on two-step sign-in</Button>
        {onCancel && <Button type="button" variant="secondary" onClick={onCancel}>Cancel</Button>}
      </div>
    </form>
  );
}

/** Shown instead of the app to approvers and admins who have not set it up yet. */
export function MfaSetupRequired() {
  const { acceptSession, logout } = useAuth();
  return (
    <AuthFrame>
      <h1>Set up two-step sign-in</h1>
      <p className="intro">Your role approves money or manages users, so FlowOps asks for a code from your phone as well as your password. It takes about a minute.</p>
      <SetupSteps onEnabled={acceptSession} />
      <button type="button" className="link-button small" style={{ marginTop: 16 }} onClick={() => void logout()}>Sign out</button>
    </AuthFrame>
  );
}

/** Account page card: status, set-up, new recovery codes, turning it off where allowed. */
export function MfaCard() {
  const { acceptSession } = useAuth();
  const client = useQueryClient();
  const q = useQuery({ queryKey: ["mfa-status"], queryFn: () => api.get<MfaStatus>("/auth/mfa") });
  const [mode, setMode] = useState<"idle" | "setup" | "codes" | "off">("idle");
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const refresh = () => { void client.invalidateQueries({ queryKey: ["mfa-status"] }); };
  const reset = () => { setMode("idle"); setCode(""); setError(null); };
  async function withCode(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "codes") setCodes((await api.post<RecoveryCodes>("/auth/mfa/recovery-codes", { code })).recovery_codes);
      else { acceptSession(await api.post<TokenResponse>("/auth/mfa/disable", { code })); reset(); }
      refresh();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }
  const s = q.data;
  return (
    <Card title="Two-step sign-in" hint="A code from your phone at every sign-in">
      {q.isPending ? null : q.isError ? <ErrorAlert error={q.error} onRetry={() => void q.refetch()} /> : codes ? (
        <RecoveryCodesList codes={codes} doneLabel="Done" onDone={() => { setCodes(null); reset(); }} />
      ) : mode === "setup" ? (
        <SetupSteps onCancel={reset} onEnabled={(issued) => { acceptSession(issued); reset(); refresh(); }} />
      ) : mode === "idle" ? (
        <div className="stack">
          <div className="row">
            <StatusPill tone={s?.enabled ? "success" : s?.required ? "danger" : "neutral"}>{s?.enabled ? "On" : "Off"}</StatusPill>
            {s?.required && <span className="small muted">Required for your role.</span>}
          </div>
          {s?.enabled ? (
            <>
              <p className="small muted">On since <When at={s.enabled_at} />. {s.recovery_codes_left} recovery code{s.recovery_codes_left === 1 ? "" : "s"} left.</p>
              <div className="row">
                <Button variant="secondary" onClick={() => setMode("codes")}>New recovery codes</Button>
                {!s.required && <Button variant="ghost" onClick={() => setMode("off")}>Turn off</Button>}
              </div>
            </>
          ) : (
            <>
              <p className="small muted">Protect your account with a code from an authenticator app in addition to your password.</p>
              <div><Button onClick={() => setMode("setup")}>Set up two-step sign-in</Button></div>
            </>
          )}
        </div>
      ) : (
        <form className="stack" aria-label={mode === "codes" ? "New recovery codes" : "Turn off two-step sign-in"} onSubmit={withCode}>
          <p className="small muted">{mode === "codes"
            ? "New codes replace all your old ones. Enter a code from your app to continue."
            : "Turning it off signs you out on every other device. Enter a code from your app to confirm."}</p>
          <Field label="6-digit code">
            {(id) => <input id={id} className="code-input" inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(sixDigits(e.target.value))} pattern="\d{6}" required autoFocus />}
          </Field>
          {error !== null && <ErrorAlert error={error} />}
          <div className="form-actions" style={{ justifyContent: "flex-start" }}>
            <Button type="submit" loading={busy} disabled={code.length !== 6} variant={mode === "off" ? "danger" : "primary"}>{mode === "codes" ? "Show new codes" : "Turn off"}</Button>
            <Button type="button" variant="secondary" onClick={reset}>Cancel</Button>
          </div>
        </form>
      )}
    </Card>
  );
}
