// One error model for the whole dashboard: every failure becomes a title a person understands, a
// sentence saying what to do, and the technical reference (code, request id) for support.
import { ApiError } from "../api/client";

export type ErrorInfo = {
  title: string;
  message: string;
  tone: "danger" | "warning" | "info";
  code: string | null;
  detail: string | null;
  requestId: string | null;
  retryAfter: number | null;
  /** Worth offering a "Try again" button (the same request may work later). */
  retryable: boolean;
  status: number;
};

export function describeError(error: unknown): ErrorInfo {
  if (!(error instanceof ApiError)) {
    const message = error instanceof Error ? error.message : String(error);
    return { title: "Something went wrong", message, tone: "danger", code: null, detail: null,
      requestId: null, retryAfter: null, retryable: false, status: -1 };
  }
  const base = { code: error.code, detail: error.detail || null, requestId: error.requestId,
    retryAfter: error.retryAfter, status: error.status };
  const s = error.status;
  if (s === 0)
    return { ...base, title: "Can't reach the server", tone: "warning", retryable: true,
      message: "Check your connection. If it is fine, the server may be restarting; try again in a moment." };
  if (s === 400 || s === 422)
    return { ...base, title: s === 422 ? "Not allowed by policy" : "Please check the details", tone: "warning",
      retryable: false, message: error.detail || "Some values are missing or not valid." };
  if (s === 401)
    return { ...base, title: "Please sign in again", tone: "info", retryable: false,
      message: error.detail || "Your session has ended." };
  if (s === 403)
    return { ...base, title: "You don't have access to this", tone: "warning", retryable: false,
      message: error.detail || "Your role does not allow this action. Ask an administrator if you need it." };
  if (s === 404)
    return { ...base, title: "Not found", tone: "info", retryable: false,
      message: error.detail || "It may have been removed, or the link is wrong." };
  if (s === 409)
    return { ...base, title: error.code === "DUPLICATE_RECORD" || error.code === "POSSIBLE_DUPLICATE" ? "This already exists" : "This changed in the meantime",
      tone: "warning", retryable: false, message: error.detail || "Someone else changed it. Reload and try again." };
  if (s === 429)
    return { ...base, title: "Too many requests", tone: "warning", retryable: true,
      message: `${error.detail ? `${error.detail}. ` : ""}${error.retryAfter !== null ? `Please wait ${error.retryAfter} s and try again.` : "Please wait a moment and try again."}` };
  if (s === 502 || s === 503 || s === 504) {
    const when = error.retryAfter !== null ? `Try again in ${error.retryAfter} s.` : "Try again in a moment.";
    if (error.code === "OVERLOADED")
      return { ...base, title: "FlowOps is busy right now", tone: "warning", retryable: true,
        message: `Too many requests are being handled at once, so this one was not started. ${when}` };
    if (error.code === "SERVICE_UNAVAILABLE" || s === 502 || s === 504)
      return { ...base, title: "FlowOps is restarting", tone: "warning", retryable: true,
        message: `The service is being restarted or updated. Your data is safe. ${when}` };
    return { ...base, title: "Service temporarily unavailable", tone: "warning", retryable: true,
      message: `A service FlowOps depends on is not responding. Your data is safe. ${when}` };
  }
  return { ...base, title: "Something went wrong on our side", tone: "danger", retryable: true,
    message: "The error was recorded. If it keeps happening, send the reference below to your administrator." };
}

/** Per-field messages from a 400 (FastAPI validation errors or tool argument errors). */
export function fieldErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError)) return {};
  const raw = error.body.errors;
  if (!Array.isArray(raw)) return {};
  const out: Record<string, string> = {};
  for (const e of raw as { loc?: unknown[]; msg?: string; field?: string }[]) {
    const loc = Array.isArray(e.loc) ? e.loc.filter((p) => typeof p === "string" && p !== "body") : [];
    const key = (e.field ?? loc[loc.length - 1]) as string | undefined;
    if (key && e.msg && !out[key]) out[key] = e.msg.replace(/^Value error, /, "");
  }
  return out;
}
