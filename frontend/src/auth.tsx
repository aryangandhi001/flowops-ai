import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { api, ApiError, getToken, setToken } from "./api/client";
import type { TokenResponse, UserRead } from "./api/types";

type Auth = {
  user: UserRead | null;
  loading: boolean;
  /** Production sign-in: email + password (POST /auth/login). */
  login: (email: string, password: string) => Promise<void>;
  /** Development only: seeded user without a password (404 in production). */
  devLogin: (email: string) => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  logout: () => Promise<void>;
};

const AuthContext = createContext<Auth | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserRead | null>(null);
  const [loading, setLoading] = useState(Boolean(getToken()));

  useEffect(() => {
    const signedOut = (e: Event) => {
      // An expired or revoked session (not a deliberate sign-out): say so on the sign-in page.
      if ((e as CustomEvent<{ expired?: boolean }>).detail?.expired) sessionStorage.setItem("flowops.expired", "1");
      setUser(null);
    };
    window.addEventListener("flowops:signed-out", signedOut);
    if (getToken()) {
      api
        .get<UserRead>("/me")
        .then(setUser)
        .catch((e: unknown) => {
          if (e instanceof ApiError && e.status === 401) setToken(null);
        })
        .finally(() => setLoading(false));
    }
    return () => window.removeEventListener("flowops:signed-out", signedOut);
  }, []);

  const accept = useCallback((issued: TokenResponse) => {
    setToken(issued.access_token);
    setUser(issued.user);
  }, []);

  const login = useCallback(
    async (email: string, password: string) => accept(await api.post<TokenResponse>("/auth/login", { email, password })),
    [accept],
  );

  const devLogin = useCallback(
    async (email: string) => accept(await api.post<TokenResponse>("/auth/dev-token", { email })),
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
    <AuthContext.Provider value={{ user, loading, login, devLogin, changePassword, logout }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): Auth {
  const auth = useContext(AuthContext);
  if (!auth) throw new Error("useAuth outside AuthProvider");
  return auth;
}
