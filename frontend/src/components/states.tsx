import type { ReactNode } from "react";
import { ApiError } from "../api/client";

export function Loading({ what = "Loading" }: { what?: string }) {
  return <p className="muted" role="status">{what}…</p>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="muted empty">{children}</p>;
}

/** Shows the API's problem code and detail (e.g. SELF_APPROVAL_FORBIDDEN), never a stack. */
export function ErrorBox({ error }: { error: unknown }) {
  const e = error instanceof ApiError ? error : null;
  return (
    <div className="error" role="alert">
      <strong>{e ? e.code : "Error"}</strong>
      <span>{e ? e.detail : String(error)}</span>
    </div>
  );
}

export function Status({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>;
  return <span className={`badge badge-${value}`}>{value.replaceAll("_", " ")}</span>;
}

/** Money arrives as a string ("12500.00"); it is formatted, never parsed into a float. */
export function Money({ value }: { value: string | null | undefined }) {
  if (value === null || value === undefined) return <span className="muted">—</span>;
  const [rupees = "0", paise = "00"] = value.split(".");
  const negative = rupees.startsWith("-");
  const digits = negative ? rupees.slice(1) : rupees;
  const last3 = digits.slice(-3);
  const rest = digits.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return <span className="money">{negative ? "-" : ""}₹{rest ? `${rest},${last3}` : last3}.{paise}</span>;
}

export function When({ at }: { at: string | null | undefined }) {
  if (!at) return <span className="muted">—</span>;
  const d = new Date(at);
  return <time dateTime={at} title={at}>{d.toLocaleString()}</time>;
}
