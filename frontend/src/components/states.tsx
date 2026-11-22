// Small state helpers kept under their original names; they now render the design-system pieces.
import type { ReactNode } from "react";
import { ErrorAlert } from "./errors";
import { Spinner, StatusPill } from "./ui";

export { Money, When } from "./ui";

export function Loading({ what = "Loading" }: { what?: string }) {
  return <Spinner label={what} />;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="muted" style={{ padding: "16px 0" }}>{children}</p>;
}

/** The API's problem in words a person can act on, with the code and request id for support. */
export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  return <ErrorAlert error={error} onRetry={onRetry} />;
}

export function Status({ value }: { value: string | null | undefined }) {
  return <StatusPill value={value} />;
}
