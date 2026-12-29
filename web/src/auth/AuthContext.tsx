import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { api, apiClient, ApiError, type SessionUser } from "../services/api";
import { describeError, invalidateAsyncCache } from "../lib/useAsync";

export type AuthStatus = "loading" | "authenticated" | "anonymous";

export interface AuthContextValue {
  status: AuthStatus;
  user: SessionUser | null;
  /** True when a previously live session just expired (401 on a call). */
  expired: boolean;
  /** Non-null when session restoration itself failed (network/server). */
  error: string | null;
  refresh: () => Promise<void>;
  login: (email: string, password: string) => Promise<SessionUser>;
  register: (input: {
    email: string;
    password: string;
    display_name?: string;
    referral_code?: string;
  }) => Promise<SessionUser>;
  logout: () => Promise<void>;
  requestRecovery: (email: string) => Promise<void>;
  verifyRecovery: (email: string, code: string) => Promise<string>;
  resetPassword: (resetToken: string, password: string) => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
  verifyEmail: (email: string, code: string) => Promise<void>;
  resendVerification: (email: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/**
 * The web session store.
 *
 * The session lives in an HttpOnly cookie managed by the backend; this context
 * only mirrors the identity for rendering. Nothing is written to
 * `localStorage` or `sessionStorage` — a reload restores the session from
 * `GET /api/v1/auth/session`, and an expired session degrades to the login
 * screen instead of a broken page.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<SessionUser | null>(null);
  const [expired, setExpired] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  // An expired session is a state transition, not a crash: every 401 funnels
  // here once, so protected screens drop back to the login route cleanly.
  useEffect(() => {
    apiClient.setOnUnauthorized(() => {
      if (!mounted.current) return;
      invalidateAsyncCache();
      apiClient.setCsrfToken(null);
      setUser(null);
      setExpired(true);
      setStatus("anonymous");
    });
    return () => apiClient.setOnUnauthorized(undefined);
  }, []);

  const restore = useCallback(async () => {
    try {
      const session = await api.auth.session();
      if (!mounted.current) return;
      apiClient.setCsrfToken(session.csrf_token);
      setUser(session.authenticated ? session.user : null);
      setExpired(Boolean(session.session_expired));
      setStatus(session.authenticated ? "authenticated" : "anonymous");
      setError(null);
    } catch (err) {
      if (!mounted.current) return;
      if (err instanceof ApiError && err.kind === "unauthorized") {
        setStatus("anonymous");
        return;
      }
      setError(describeError(err));
      setStatus("anonymous");
    }
  }, []);

  useEffect(() => {
    void restore();
  }, [restore]);

  const adopt = useCallback((next: SessionUser, csrfToken: string) => {
    apiClient.setCsrfToken(csrfToken);
    setUser(next);
    setExpired(false);
    setError(null);
    setStatus("authenticated");
  }, []);

  const login = useCallback(
    async (email: string, password: string) => {
      const result = await api.auth.login({ email, password });
      adopt(result.user, result.csrf_token);
      return result.user;
    },
    [adopt],
  );

  const register = useCallback(
    async (input: { email: string; password: string; display_name?: string; referral_code?: string }) => {
      const result = await api.auth.register(input);
      adopt(result.user, result.csrf_token);
      return result.user;
    },
    [adopt],
  );

  const logout = useCallback(async () => {
    try {
      await api.auth.logout();
      invalidateAsyncCache();
    } catch (err) {
      // A 401 means the server no longer recognizes this session; the shared
      // unauthorized hook already clears the local identity. A network/5xx
      // failure is different: keep the signed-in UI and let the user retry,
      // rather than reporting a successful logout while the cookie is live.
      if (!(err instanceof ApiError && err.status === 401)) throw err;
    }
    // The server rotates a fresh anonymous CSRF cookie after logout. Clearing
    // the override lets apiClient read that value on the next public action.
    apiClient.setCsrfToken(null);
    if (!mounted.current) return;
    setUser(null);
    setExpired(false);
    setStatus("anonymous");
  }, []);

  const requestRecovery = useCallback(async (email: string) => {
    await api.auth.requestRecovery({ email });
  }, []);

  const verifyRecovery = useCallback(async (email: string, code: string) => {
    const result = await api.auth.verifyRecovery({ email, code });
    return result.reset_token;
  }, []);

  const resetPassword = useCallback(
    async (resetToken: string, password: string) => {
      await api.auth.resetPassword({ reset_token: resetToken, password });
    },
    [],
  );

  const changePassword = useCallback(
    async (currentPassword: string, newPassword: string) => {
      await api.auth.changePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
    },
    [],
  );

  const verifyEmail = useCallback(async (email: string, code: string) => {
    await api.auth.verifyEmail({ email, code });
  }, []);

  const resendVerification = useCallback(async (email: string) => {
    await api.auth.resendVerification({ email });
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      user,
      expired,
      error,
      refresh: restore,
      login,
      register,
      logout,
      requestRecovery,
      verifyRecovery,
      resetPassword,
      changePassword,
      verifyEmail,
      resendVerification,
    }),
    [
      status,
      user,
      expired,
      error,
      restore,
      login,
      register,
      logout,
      requestRecovery,
      verifyRecovery,
      resetPassword,
      changePassword,
      verifyEmail,
      resendVerification,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside <AuthProvider>");
  return context;
}
