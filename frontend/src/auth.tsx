import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, getToken, retryDelay, setToken } from "./api/client";
import type { MfaChallenge, TokenResponse, UserRead } from "./api/types";

type Auth = {
  user: UserRead | null;
  loading: boolean;
  /** The session could not be checked because the server is busy or restarting (not signed out);
   *  it is retried automatically until it answers. */
  unavailable: ApiError | null;
  /** Production sign-in: email + password (POST /auth/login). With two-step sign-in on, this
   *  leaves ``mfa`` set and ``verifyMfa`` finishes the sign-in. */
  login: (email: string, password: string) => Promise<void>;
  /** The password was right and the account uses two-step sign-in: a code is needed. */
  mfa: { ticket: string; expiresAt: number } | null;
  verifyMfa: (proof: { code?: string; recovery_code?: string }) => Promise<void>;
  cancelMfa: () => void;
  /** Use a token the server issued (e.g. after turning two-step sign-in on). */
  acceptSession: (issued: TokenResponse) => void;
  /** Development only: seeded user without a password (404 in production). */
  devLogin: (email: string) => Promise<void>;
  /** Public demo only: a new throw-away guest account, valid until the next reset (404 otherwise). */
  enterDemo: () => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserRead | null>(null);
  const [unavailable, setUnavailable] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(Boolean(getToken()));
  const [mfa, setMfa] = useState<{ ticket: string; expiresAt: number } | null>(null);

  useEffect(() => {
    const signedOut = (e: Event) => {
      // An expired or revoked session (not a deliberate sign-out): say so on the sign-in page.
      if ((e as CustomEvent<{ expired?: boolean }>).detail?.expired) sessionStorage.setItem("flowops.expired", "1");
      setUser(null);
    };
    window.addEventListener("flowops:signed-out", signedOut);
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // A restart or overload must not look like a sign-out: keep the token, say what is going on,
    // and try again (honouring Retry-After) until the server answers.
    const check = (attempt: number) => {
      api
        .get<UserRead>("/me")
        .then((u) => { if (!cancelled) { setUser(u); setUnavailable(null); } })
        .catch((e: unknown) => {
          if (cancelled) return;
          if (e instanceof ApiError && e.status === 401) setToken(null);
          else if (e instanceof ApiError && (e.status === 0 || e.status === 429 || e.status >= 500)) {
            setUnavailable(e);
            timer = setTimeout(() => check(attempt + 1), retryDelay(Math.min(attempt, 3), e));
          }
        })
        .finally(() => { if (!cancelled) setLoading(false); });
    };
    if (getToken()) check(0);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      window.removeEventListener("flowops:signed-out", signedOut);
    };
  }, []);

  const accept = useCallback((issued: TokenResponse) => {
    setToken(issued.access_token);
    setUser(issued.user);
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const answer = await api.post<TokenResponse | MfaChallenge>("/auth/login", { email, password });
    if ("mfa_required" in answer) setMfa({ ticket: answer.ticket, expiresAt: Date.now() + answer.expires_in * 1000 });
    else accept(answer);
  }, [accept]);

  const verifyMfa = useCallback(async (proof: { code?: string; recovery_code?: string }) => {
    if (!mfa) throw new Error("Sign in again.");
    accept(await api.post<TokenResponse>("/auth/mfa/verify", { ticket: mfa.ticket, ...proof }));
    setMfa(null);
  }, [accept, mfa]);

  const cancelMfa = useCallback(() => setMfa(null), []);

  const devLogin = useCallback(
    async (email: string) => accept(await api.post<TokenResponse>("/auth/dev-token", { email })),
    [accept],
  );

  const enterDemo = useCallback(
    async () => accept(await api.post<TokenResponse>("/auth/guest")),
    [accept],
  );

  const changePassword = useCallback(
    async (currentPassword: string, newPassword: string) =>
      accept(
        await api.post<TokenResponse>("/auth/change-password", {
          current_password: currentPassword,
          new_password: newPassword,
        }),
      ),
    [accept],
  );

  const logout = useCallback(async () => {
    // Revokes every token of this user on the server (all devices), then forgets it here.
    try {
      await api.post("/auth/logout");
    } catch {
      // already expired or offline: signing out locally is still right
    }
    setToken(null);
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider value={{ user, loading, unavailable, login, mfa, verifyMfa, cancelMfa, acceptSession: accept, devLogin, enterDemo, changePassword, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("useAuth outside AuthProvider");
  return auth;
}
