// A small typed fetch client: Bearer token, problem+json errors, Retry-After, request ids, and an
// Idempotency-Key on every write.
//
// Idempotency (04 §3): a *submission* has one key. A caller that may retry the same submission
// (a timeout, a 503, the user pressing the button again) passes the same `idempotencyKey`, so the
// API runs it once and replays the stored outcome. `useSubmissionKey()` gives a form that key.

const TOKEN_KEY = "flowops.token";

export function getToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

/** An RFC 9457 problem from the API, or a network failure (status 0). */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    readonly detail: string,
    readonly body: Record<string, unknown> = {},
    readonly requestId: string | null = null,
    readonly retryAfter: number | null = null,
  ) {
    super(`${code}: ${detail}`);
  }
}

export type RequestOptions = { idempotencyKey?: string; signal?: AbortSignal };

function retryAfterSeconds(header: string | null): number | null {
  if (!header) return null;
  const seconds = Number(header);
  if (Number.isFinite(seconds)) return Math.max(0, seconds);
  const at = Date.parse(header);
  return Number.isNaN(at) ? null : Math.max(0, Math.round((at - Date.now()) / 1000));
}

async function request<T>(method: string, path: string, body?: unknown, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET") headers["Idempotency-Key"] = options.idempotencyKey ?? crypto.randomUUID();
  let response: Response;
  try {
    response = await fetch(`/api/v1${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: options.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") throw err;
    throw new ApiError(0, "NETWORK_ERROR", "the server could not be reached");
  }
  // A 401 on a signed-in request means the token expired or was revoked (password changed,
  // signed out elsewhere, account deactivated): drop it and return to the sign-in page.
  if (response.status === 401 && token && !path.startsWith("/auth/")) {
    setToken(null);
    window.dispatchEvent(new CustomEvent("flowops:signed-out", { detail: { expired: true } }));
  }
  const text = await response.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      // A proxy's HTML error page (502/503/504 while the API restarts) is not JSON.
      data = null;
    }
  }
  const requestId = response.headers.get("X-Request-ID");
  if (!response.ok) {
    const problem = (data && typeof data === "object" ? data : {}) as Record<string, unknown>;
    throw new ApiError(
      response.status,
      String(problem.code ?? problem.error_code ?? (response.status >= 500 ? "SERVICE_UNAVAILABLE" : "HTTP_ERROR")),
      String(problem.detail ?? response.statusText ?? ""),
      problem,
      requestId,
      retryAfterSeconds(response.headers.get("Retry-After")),
    );
  }
  return data as T;
}

export const api = {
  get: <T>(path: string, options?: RequestOptions) => request<T>("GET", path, undefined, options),
  post: <T>(path: string, body?: unknown, options?: RequestOptions) => request<T>("POST", path, body ?? {}, options),
  patch: <T>(path: string, body: unknown, options?: RequestOptions) => request<T>("PATCH", path, body, options),
};

/** Query string from defined values only. */
export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "");
  return entries.length ? `?${new URLSearchParams(entries.map(([k, v]) => [k, String(v)]))}` : "";
}

/** Retry rule for reads: network failures, 5xx and 429 (after Retry-After), at most 3 times;
 *  never a 4xx, which would only fail again. Writes are never retried automatically. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;
  const transient = error.status === 0 || error.status === 429 || error.status >= 500;
  return transient && failureCount < 3;
}

export function retryDelay(attempt: number, error: unknown): number {
  if (error instanceof ApiError && error.retryAfter !== null) return Math.min(error.retryAfter, 30) * 1000;
  return Math.min(1000 * 2 ** attempt, 8000);
}
