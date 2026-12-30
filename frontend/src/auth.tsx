import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, apiGet, apiPost, apiRequest } from "./api";
import type { AuthMe, AuthResult, AuthUser, OrgMembership } from "./types";

/* --------------------------------------------------------------------------
   Role helpers (mirrors backend/app/auth.py ROLE_RANK)
   -------------------------------------------------------------------------- */
export type RoleName = "viewer" | "editor" | "admin" | "owner";

const ROLE_RANK: Record<string, number> = { viewer: 1, editor: 2, admin: 3, owner: 4 };
const ROLE_LABEL: Record<string, string> = { viewer: "Viewer", editor: "Editor", admin: "Admin", owner: "Owner" };

export function roleRank(role?: string | null): number {
  return ROLE_RANK[String(role ?? "").toLowerCase()] ?? 0;
}

export function roleAtLeast(role: string | null | undefined, min: RoleName): boolean {
  return roleRank(role) >= ROLE_RANK[min];
}

export function roleLabel(role?: string | null): string {
  if (!role) return "Viewer";
  return ROLE_LABEL[role] ?? role.charAt(0).toUpperCase() + role.slice(1);
}

/* --------------------------------------------------------------------------
   Auth context
   -------------------------------------------------------------------------- */
export interface AuthContextValue {
  /** Backend auth mode: "local" (dev/demo) or "supabase" / "required" (hosted). */
  mode: string;
  /** True when visitors must sign in for anything beyond the public demo. */
  authRequired: boolean;
  /** True until the initial session check settles. */
  loading: boolean;
  loadError: string | null;
  user: AuthUser | null;
  authenticated: boolean;
  orgs: OrgMembership[];
  orgsLoading: boolean;
  orgsError: string | null;
  /** Increments whenever the signed-in identity changes (login / logout). */
  epoch: number;
  /** Anonymous visitor exploring the public demo in a hosted deployment. */
  demoPreview: boolean;
  enterDemoPreview: () => void;
  exitDemoPreview: () => void;
  login: (email: string, password: string) => Promise<AuthResult>;
  signup: (email: string, password: string, displayName?: string) => Promise<AuthResult>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  refreshOrgs: () => Promise<OrgMembership[]>;
  /** Remount the workspace provider so newly joined organisations' workspaces appear. */
  bumpEpoch: () => void;
  forgotPassword: (email: string) => Promise<{ ok: boolean; message: string }>;
  resendConfirmation: (email: string) => Promise<{ ok: boolean; message: string }>;
  resetPassword: (payload: ResetPasswordPayload) => Promise<AuthResult>;
}

export interface ResetPasswordPayload {
  password: string;
  access_token?: string;
  refresh_token?: string;
  token_hash?: string;
  code?: string;
  type?: string;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [mode, setMode] = useState("local");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [orgs, setOrgs] = useState<OrgMembership[]>([]);
  const [orgsLoading, setOrgsLoading] = useState(false);
  const [orgsError, setOrgsError] = useState<string | null>(null);
  const [epoch, setEpoch] = useState(0);
  const [demoPreview, setDemoPreview] = useState(false);
  const seqRef = useRef(0);

  const refreshOrgs = useCallback(async (): Promise<OrgMembership[]> => {
    setOrgsLoading(true);
    try {
      const res = await apiGet<{ items: OrgMembership[] }>("/api/orgs", undefined, { workspace: null });
      const items = Array.isArray(res?.items) ? res.items : [];
      setOrgs(items);
      setOrgsError(null);
      return items;
    } catch (e: any) {
      setOrgs([]);
      setOrgsError(e instanceof ApiError ? e.detail : e?.message ?? "Could not load your organisations.");
      return [];
    } finally {
      setOrgsLoading(false);
    }
  }, []);

  const refresh = useCallback(async () => {
    const seq = ++seqRef.current;
    setLoadError(null);
    try {
      const me = await apiGet<AuthMe>("/api/auth/me", undefined, { workspace: null });
      if (seq !== seqRef.current) return;
      setMode(me.mode || "local");
      setUser(me.authenticated ? me.user ?? null : null);
      if (me.authenticated && me.user) {
        setDemoPreview(false);
        await refreshOrgs();
      } else {
        setOrgs([]);
        setOrgsError(null);
        setOrgsLoading(false);
      }
    } catch (e: any) {
      if (seq !== seqRef.current) return;
      setLoadError(e instanceof ApiError ? e.detail : e?.message ?? "Could not reach the authentication service.");
    } finally {
      if (seq === seqRef.current) setLoading(false);
    }
  }, [refreshOrgs]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(
    async (email: string, password: string): Promise<AuthResult> => {
      const res = await apiPost<AuthResult>("/api/auth/login", { email, password }, undefined, { workspace: null });
      await refresh();
      setDemoPreview(false);
      setEpoch((n) => n + 1);
      return res;
    },
    [refresh],
  );

  const signup = useCallback(
    async (email: string, password: string, displayName?: string): Promise<AuthResult> => {
      const body: Record<string, string> = { email, password };
      if (displayName && displayName.trim()) body.display_name = displayName.trim();
      const res = await apiPost<AuthResult>("/api/auth/signup", body, undefined, { workspace: null });
      if (res.authenticated) {
        await refresh();
        setDemoPreview(false);
        setEpoch((n) => n + 1);
      }
      return res;
    },
    [refresh],
  );

  const logout = useCallback(async () => {
    try {
      await apiRequest("/api/auth/logout", { method: "POST", workspace: null });
    } catch {
      /* Even if the provider call fails, drop the local session view. */
    }
    seqRef.current += 1;
    setUser(null);
    setOrgs([]);
    setOrgsError(null);
    setOrgsLoading(false);
    setDemoPreview(false);
    setEpoch((n) => n + 1);
  }, []);

  const forgotPassword = useCallback(async (email: string): Promise<{ ok: boolean; message: string }> => {
    return apiPost<{ ok: boolean; message: string }>(
      "/api/auth/forgot-password",
      { email: email.trim() },
      undefined,
      { workspace: null },
    );
  }, []);

  const resendConfirmation = useCallback(async (email: string): Promise<{ ok: boolean; message: string }> => {
    return apiPost<{ ok: boolean; message: string }>(
      "/api/auth/resend-confirmation",
      { email: email.trim() },
      undefined,
      { workspace: null },
    );
  }, []);

  const resetPassword = useCallback(
    async (payload: ResetPasswordPayload): Promise<AuthResult> => {
      const res = await apiPost<AuthResult>(
        "/api/auth/reset-password",
        payload,
        undefined,
        { workspace: null },
      );
      if (res.authenticated || res.user) {
        await refresh();
        setDemoPreview(false);
        setEpoch((n) => n + 1);
      }
      return res;
    },
    [refresh],
  );

  const enterDemoPreview = useCallback(() => setDemoPreview(true), []);
  const exitDemoPreview = useCallback(() => setDemoPreview(false), []);
  const bumpEpoch = useCallback(() => setEpoch((n) => n + 1), []);

  const authenticated = !!user;
  const authRequired = mode !== "local";

  const value = useMemo<AuthContextValue>(
    () => ({
      mode,
      authRequired,
      loading,
      loadError,
      user,
      authenticated,
      orgs,
      orgsLoading,
      orgsError,
      epoch,
      demoPreview,
      enterDemoPreview,
      exitDemoPreview,
      login,
      signup,
      logout,
      refresh,
      refreshOrgs,
      bumpEpoch,
      forgotPassword,
      resendConfirmation,
      resetPassword,
    }),
    [
      mode, authRequired, loading, loadError, user, authenticated, orgs, orgsLoading, orgsError, epoch,
      demoPreview, enterDemoPreview, exitDemoPreview, login, signup, logout, refresh, refreshOrgs, bumpEpoch,
      forgotPassword, resendConfirmation, resetPassword,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
