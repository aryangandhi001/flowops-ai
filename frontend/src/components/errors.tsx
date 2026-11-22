// Friendly error states: inline alerts, full-page 404/403, a crash guard, and an offline banner.
import { AlertTriangle, Home, Lock, RefreshCw, SearchX, ShieldAlert, WifiOff } from "lucide-react";
import { Component, useEffect, useState, type ErrorInfo as ReactErrorInfo, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { describeError } from "../lib/errors";
import { Button } from "./ui";

/** An inline alert for a failed request or action, with a retry when it can help. */
export function ErrorAlert({ error, onRetry, compact }: { error: unknown; onRetry?: () => void; compact?: boolean }) {
  const info = describeError(error);
  const Icon = info.status === 0 ? WifiOff : info.status === 403 ? Lock : AlertTriangle;
  const reference = [info.code, info.requestId ? `request ${info.requestId}` : null].filter(Boolean).join(" · ");
  return (
    <div className={`alert ${info.tone}`} role="alert">
      <Icon aria-hidden="true" />
      <div>
        <div className="alert-title">{info.title}</div>
        {!compact && <div className="alert-text">{info.message}</div>}
        {reference && <div className="alert-meta">Reference: {reference}</div>}
        {onRetry && info.retryable && (
          <div className="alert-actions">
            <Button size="sm" variant="secondary" icon={RefreshCw} onClick={onRetry}>Try again</Button>
          </div>
        )}
      </div>
    </div>
  );
}

function StatePage({ code, title, children, actions }: { code: string; title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <div className="state-page">
      <div>
        <div className="code" aria-hidden="true">{code}</div>
        <h1>{title}</h1>
        <p>{children}</p>
        <div className="actions">
          {actions ?? <Link to="/" className="btn btn-primary"><Home aria-hidden="true" />Back to overview</Link>}
        </div>
      </div>
    </div>
  );
}

export function NotFoundPage({ what }: { what?: string }) {
  return (
    <StatePage code="404" title={what ? `${what} not found` : "Page not found"}>
      The link may be wrong, or the record no longer exists. Use search at the top to find what you need.
    </StatePage>
  );
}

export function ForbiddenPage() {
  return (
    <StatePage code="403" title="You don't have access to this page">
      Your role does not include this area. If you need it for your work, ask an administrator to change your role.
    </StatePage>
  );
}

/** A page-level failure: 404 and 403 get their own page; everything else an alert with retry. */
export function PageError({ error, onRetry, what }: { error: unknown; onRetry?: () => void; what?: string }) {
  const info = describeError(error);
  if (info.status === 404) return <NotFoundPage what={what} />;
  if (info.status === 403) return <ForbiddenPage />;
  return <ErrorAlert error={error} onRetry={onRetry} />;
}

/** Full-page state while the session can't be checked because the server is busy or restarting.
 *  The caller retries by itself; the button only does it sooner. */
export function UnavailablePage({ error }: { error: unknown }) {
  const info = describeError(error);
  return (
    <div className="state-page" role="status" aria-live="polite">
      <div>
        <div className="code" aria-hidden="true"><RefreshCw size={56} /></div>
        <h1>{info.title}</h1>
        <p>{info.message}</p>
        <p className="small muted">You are still signed in. This page tries again by itself.</p>
        <div className="actions">
          <Button icon={RefreshCw} onClick={() => window.location.reload()}>Try now</Button>
        </div>
        {info.requestId && <p className="small subtle">Reference: {info.code} · {info.requestId}</p>}
      </div>
    </div>
  );
}

type BoundaryState = { error: Error | null };

/** A render crash shows a recoverable page instead of a blank screen. */
export class ErrorBoundary extends Component<{ children: ReactNode }, BoundaryState> {
  state: BoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): BoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ReactErrorInfo): void {
    console.error("render error", error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="state-page">
        <div>
          <div className="code" aria-hidden="true"><ShieldAlert size={56} /></div>
          <h1>This page ran into a problem</h1>
          <p>Nothing was changed. Reload the page; if it happens again, tell your administrator what you were doing.</p>
          <div className="actions">
            <Button icon={RefreshCw} onClick={() => window.location.reload()}>Reload</Button>
            <a className="btn btn-secondary" href="/"><Home aria-hidden="true" />Overview</a>
          </div>
        </div>
      </div>
    );
  }
}

export function OfflineBanner() {
  const [online, setOnline] = useState(typeof navigator === "undefined" ? true : navigator.onLine);
  useEffect(() => {
    const up = () => setOnline(true);
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
    };
  }, []);
  if (online) return null;
  return (
    <div className="banner offline" role="status">
      <WifiOff aria-hidden="true" /> You are offline. Changes can't be saved until the connection is back.
    </div>
  );
}

export function NoResults({ children }: { children: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-icon"><SearchX aria-hidden="true" /></div>
      <p>{children}</p>
    </div>
  );
}
