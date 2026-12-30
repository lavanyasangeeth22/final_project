import { useEffect, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  ShieldCheck,
} from "lucide-react";
import { ApiError } from "../api";
import { useAuth } from "../auth";
import type { ResetPasswordPayload } from "../auth";
import { AuthBrandMark } from "./AuthScreen";

const INVALID_LINK = "This password reset link is invalid. Request a new one from the sign-in screen.";
const EXPIRED_LINK = "This password reset link has expired. Request a new one from the sign-in screen.";
const MISSING_LINK = "Open the password reset link from your email to choose a new password.";

/** Supabase recovery links carry the session in the hash (implicit) or query string (PKCE / token_hash). */
function readRecoveryMaterial(): { material: ResetPasswordPayload | null; error: string | null } {
  const search = new URLSearchParams(window.location.search);
  const rawHash = window.location.hash.startsWith("#") ? window.location.hash.slice(1) : window.location.hash;
  const hash = new URLSearchParams(rawHash);
  const get = (key: string) => (hash.get(key) ?? search.get(key) ?? "").trim();

  if (hash.get("error") || search.get("error")) {
    const code = hash.get("error_code") || search.get("error_code") || "";
    const desc = hash.get("error_description") || search.get("error_description") || "";
    return { material: null, error: /expired/i.test(code) || /expired/i.test(desc) ? EXPIRED_LINK : INVALID_LINK };
  }

  const accessToken = get("access_token");
  const refreshToken = get("refresh_token");
  const tokenHash = get("token_hash");
  const code = get("code");
  const type = get("type") || "recovery";
  if (!accessToken && !tokenHash && !code) {
    return { material: null, error: null };
  }
  const material: ResetPasswordPayload = { password: "", type };
  if (accessToken) material.access_token = accessToken;
  if (refreshToken) material.refresh_token = refreshToken;
  if (tokenHash) material.token_hash = tokenHash;
  if (code) material.code = code;
  return { material, error: null };
}

export default function ResetPasswordScreen() {
  const auth = useAuth();
  const navigate = useNavigate();
  const initial = useMemo(readRecoveryMaterial, []);
  const material = initial.material;

  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(initial.error);
  const [done, setDone] = useState(false);
  const [signedIn, setSignedIn] = useState(false);

  /* Keep one-time recovery tokens out of the address bar and browser history. */
  useEffect(() => {
    if (window.location.hash || window.location.search) {
      window.history.replaceState(null, "", window.location.pathname);
    }
  }, []);

  const goToSignIn = () => {
    navigate("/", { replace: true });
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (submitting || !material) return;
    setError(null);
    if (password.length < 6) {
      setError("Use at least 6 characters for your new password.");
      return;
    }
    if (password !== confirm) {
      setError("The two passwords do not match.");
      return;
    }
    setSubmitting(true);
    try {
      const res = await auth.resetPassword({ ...material, password });
      setDone(true);
      setSignedIn(!!res.authenticated);
      setPassword("");
      setConfirm("");
      if (res.authenticated) {
        navigate("/", { replace: true });
      }
    } catch (err: any) {
      if (err instanceof ApiError) {
        if (err.status === 401 || err.status === 400) setError(err.detail || INVALID_LINK);
        else if (err.status === 422) setError("Use at least 6 characters for your new password.");
        else setError(err.detail || "Could not update your password. Please try again.");
      } else {
        setError(err?.message ?? "Could not update your password. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-orb auth-orb-a" aria-hidden="true" />
      <div className="auth-orb auth-orb-b" aria-hidden="true" />
      <main className="auth-card" aria-labelledby="reset-title">
        <div className="auth-brand">
          <span className="auth-brand-mark">
            <AuthBrandMark />
          </span>
          <div>
            <strong>RetailPulse</strong>
            <span>Retail analytics workspace</span>
          </div>
        </div>

        <div className="auth-heading">
          <h1 id="reset-title">{done ? "Password updated" : "Choose a new password"}</h1>
          <p>
            {done
              ? signedIn
                ? "You are signed in with your new password. Opening your workspace…"
                : "Your password has been updated. Sign in with your new password."
              : "Enter a new password for your RetailPulse account."}
          </p>
        </div>

        {error && !done && (
          <div className="inline-alert error" role="alert">
            <AlertTriangle size={15} />
            <span>{error}</span>
          </div>
        )}

        {done ? (
          <div className="auth-form">
            <div className="inline-alert good" role="status">
              <CheckCircle2 size={15} />
              <span>Your password was changed successfully.</span>
            </div>
            {!signedIn && (
              <button type="button" className="btn btn-accent auth-submit" onClick={goToSignIn}>
                Continue to sign in <ArrowRight size={15} />
              </button>
            )}
          </div>
        ) : material ? (
          <form className="auth-form" onSubmit={submit} noValidate>
            <div className="field auth-field">
              <label htmlFor="reset-password">New password</label>
              <div className="auth-input">
                <Lock size={16} aria-hidden="true" />
                <input
                  id="reset-password"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="At least 6 characters"
                  autoComplete="new-password"
                  minLength={6}
                  maxLength={256}
                  required
                  disabled={submitting}
                  autoFocus
                />
                <button
                  type="button"
                  className="auth-eye"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  tabIndex={-1}
                >
                  {showPassword ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </div>

            <div className="field auth-field">
              <label htmlFor="reset-password-confirm">Confirm new password</label>
              <div className="auth-input">
                <Lock size={16} aria-hidden="true" />
                <input
                  id="reset-password-confirm"
                  type={showPassword ? "text" : "password"}
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  placeholder="Re-enter your new password"
                  autoComplete="new-password"
                  minLength={6}
                  maxLength={256}
                  required
                  disabled={submitting}
                />
              </div>
              <small className="auth-hint">Use 6 or more characters. You will stay signed in after saving.</small>
            </div>

            <button type="submit" className="btn btn-accent auth-submit" disabled={submitting}>
              {submitting ? (
                <>
                  <Loader2 size={15} className="spin" aria-hidden="true" /> Updating password…
                </>
              ) : (
                <>
                  Update password <ArrowRight size={15} />
                </>
              )}
            </button>
          </form>
        ) : (
          <div className="auth-form">
            <div className="inline-alert warn" role="status">
              <AlertTriangle size={15} />
              <span>{initial.error ?? MISSING_LINK}</span>
            </div>
            <button type="button" className="btn btn-accent auth-submit" onClick={goToSignIn}>
              Go to sign in <ArrowRight size={15} />
            </button>
          </div>
        )}

        {!done && (
          <button type="button" className="btn auth-back-btn" onClick={goToSignIn} disabled={submitting}>
            <ArrowLeft size={15} /> Back to sign in
          </button>
        )}

        <p className="auth-foot">
          <ShieldCheck size={14} aria-hidden="true" />
          <span>Passwords are managed by Supabase Auth. Reset links can be used once and expire quickly.</span>
        </p>
      </main>
    </div>
  );
}
