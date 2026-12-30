import { useMemo, useState } from "react";
import type { FormEvent } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Database,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  Mail,
  ShieldCheck,
  UserRound,
} from "lucide-react";
import { ApiError } from "../api";
import { useAuth } from "../auth";

export function AuthBrandMark() {
  return (
    <svg width="34" height="34" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="rpAuthGrad" x1="3" y1="3" x2="21" y2="21" gradientUnits="userSpaceOnUse">
          <stop stopColor="#4734F6" />
          <stop offset="1" stopColor="#3B82F6" />
        </linearGradient>
      </defs>
      <rect x="3" y="9" width="4.6" height="12" rx="2.3" fill="url(#rpAuthGrad)" />
      <rect x="9.7" y="3" width="4.6" height="18" rx="2.3" fill="url(#rpAuthGrad)" />
      <rect x="16.4" y="12" width="4.6" height="8.6" rx="2.3" fill="url(#rpAuthGrad)" />
    </svg>
  );
}

type View = "signin" | "signup" | "forgot";

export default function AuthScreen() {
  const auth = useAuth();
  const [view, setView] = useState<View>("signin");
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pendingEmail, setPendingEmail] = useState<string | null>(null);
  const [resending, setResending] = useState(false);

  const isSignup = view === "signup";
  const isForgot = view === "forgot";
  const heading = useMemo(
    () => (isForgot ? "Reset your password" : isSignup ? "Create your account" : "Welcome back"),
    [isForgot, isSignup],
  );

  const switchView = (next: View) => {
    if (submitting || next === view) return;
    setView(next);
    setError(null);
    setNotice(null);
  };

  const resendConfirmation = async (address: string) => {
    if (resending || submitting) return;
    const clean = address.trim();
    if (!clean || !/^[^\s@]+@[^\s@]+$/.test(clean)) {
      setError("Enter a valid email address.");
      return;
    }
    setResending(true);
    setError(null);
    try {
      const res = await auth.resendConfirmation(clean);
      setPendingEmail(clean);
      setNotice(res.message || "If that address is awaiting confirmation, a new confirmation email is on its way.");
    } catch (err: any) {
      setError(err instanceof ApiError ? err.detail : err?.message ?? "Could not resend the confirmation email.");
    } finally {
      setResending(false);
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setError(null);
    const cleanEmail = email.trim();
    if (!cleanEmail || !/^[^\s@]+@[^\s@]+$/.test(cleanEmail)) {
      setError("Enter a valid email address.");
      return;
    }
    if (isForgot) {
      setSubmitting(true);
      setNotice(null);
      try {
        const res = await auth.forgotPassword(cleanEmail);
        setNotice(res.message || "If an account exists for that email, a password reset link is on its way.");
      } catch (err: any) {
        if (err instanceof ApiError) {
          setError(err.status === 422 ? "Enter a valid email address." : err.detail || "Something went wrong. Please try again.");
        } else {
          setError(err?.message ?? "Something went wrong. Please try again.");
        }
      } finally {
        setSubmitting(false);
      }
      return;
    }
    if (password.length < 6) {
      setError("Your password needs at least 6 characters.");
      return;
    }
    setNotice(null);
    setSubmitting(true);
    try {
      if (isSignup) {
        const res = await auth.signup(cleanEmail, password, displayName);
        if (res.email_confirmation_required || !res.authenticated) {
          setPendingEmail(cleanEmail);
          setNotice("Check your inbox to confirm your email address, then sign in.");
          setView("signin");
          setPassword("");
        }
      } else {
        await auth.login(cleanEmail, password);
      }
    } catch (err: any) {
      if (err instanceof ApiError) {
        if (err.status === 422) setError("Check your email address and password (at least 6 characters).");
        else if (err.status === 401 && !isSignup) {
          setError(err.detail || "Invalid email or password.");
          if (/confirm/i.test(err.detail || "")) setPendingEmail(cleanEmail);
        } else setError(err.detail || "Something went wrong. Please try again.");
      } else {
        setError(err?.message ?? "Something went wrong. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="auth-shell">
      <div className="auth-orb auth-orb-a" aria-hidden="true" />
      <div className="auth-orb auth-orb-b" aria-hidden="true" />
      <main className="auth-card" aria-labelledby="auth-title">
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
          <h1 id="auth-title">{heading}</h1>
          <p>
            {isForgot
              ? "Enter the email address for your account and we will send a link to choose a new password."
              : isSignup
                ? "Start a private organisation workspace for your retail data and team."
                : "Sign in to open your organisation's workspaces and dashboards."}
          </p>
        </div>

        {!isForgot && (
          <div className="auth-tabs" role="tablist" aria-label="Account access">
            <button
              type="button"
              role="tab"
              id="auth-tab-signin"
              aria-selected={!isSignup}
              aria-controls="auth-form"
              className={`auth-tab ${!isSignup ? "active" : ""}`}
              onClick={() => switchView("signin")}
            >
              Sign in
            </button>
            <button
              type="button"
              role="tab"
              id="auth-tab-signup"
              aria-selected={isSignup}
              aria-controls="auth-form"
              className={`auth-tab ${isSignup ? "active" : ""}`}
              onClick={() => switchView("signup")}
            >
              Create account
            </button>
          </div>
        )}

        <form
          className="auth-form"
          id="auth-form"
          role={isForgot ? undefined : "tabpanel"}
          aria-labelledby={isForgot ? "auth-title" : isSignup ? "auth-tab-signup" : "auth-tab-signin"}
          onSubmit={submit}
          noValidate
        >
          {error && (
            <div className="inline-alert error" role="alert">
              <AlertTriangle size={15} />
              <span>{error}</span>
            </div>
          )}
          {notice && (
            <div className="inline-alert good" role="status">
              <CheckCircle2 size={15} />
              <span>{notice}</span>
            </div>
          )}
          {pendingEmail && !isForgot && (
            <div className="auth-resend-row">
              <span>
                Did not get the email for <strong>{pendingEmail}</strong>?
              </span>
              <button
                type="button"
                className="auth-link"
                onClick={() => resendConfirmation(pendingEmail)}
                disabled={resending || submitting}
              >
                {resending ? <Loader2 size={12} className="spin" aria-hidden="true" /> : null}
                {resending ? "Sending…" : "Resend confirmation email"}
              </button>
            </div>
          )}

          {isSignup && (
            <div className="field auth-field">
              <label htmlFor="auth-name">Your name <small>(optional)</small></label>
              <div className="auth-input">
                <UserRound size={16} aria-hidden="true" />
                <input
                  id="auth-name"
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="e.g. Priya Sharma"
                  autoComplete="name"
                  maxLength={120}
                  disabled={submitting}
                />
              </div>
            </div>
          )}

          <div className="field auth-field">
            <label htmlFor="auth-email">Work email</label>
            <div className="auth-input">
              <Mail size={16} aria-hidden="true" />
              <input
                id="auth-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@company.com"
                autoComplete="email"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={254}
                required
                disabled={submitting}
              />
            </div>
          </div>

          {!isForgot && (
            <div className="field auth-field">
              <div className="auth-label-row">
                <label htmlFor="auth-password">Password</label>
                {!isSignup && (
                  <button
                    type="button"
                    className="auth-link"
                    onClick={() => switchView("forgot")}
                    disabled={submitting}
                  >
                    Forgot password?
                  </button>
                )}
              </div>
              <div className="auth-input">
                <Lock size={16} aria-hidden="true" />
                <input
                  id="auth-password"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={isSignup ? "At least 6 characters" : "Your password"}
                  autoComplete={isSignup ? "new-password" : "current-password"}
                  minLength={6}
                  maxLength={256}
                  required
                  disabled={submitting}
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
              {isSignup && (
                <small className="auth-hint">
                  Use 6 or more characters. You can confirm your email afterwards if required.
                </small>
              )}
            </div>
          )}

          <button type="submit" className="btn btn-accent auth-submit" disabled={submitting}>
            {submitting ? (
              <>
                <Loader2 size={15} className="spin" />{" "}
                {isForgot ? "Sending reset link…" : isSignup ? "Creating account…" : "Signing in…"}
              </>
            ) : (
              <>
                {isForgot ? "Send reset link" : isSignup ? "Create account" : "Sign in"} <ArrowRight size={15} />
              </>
            )}
          </button>
        </form>

        {isForgot ? (
          <button
            type="button"
            className="btn auth-back-btn"
            onClick={() => switchView("signin")}
            disabled={submitting}
          >
            <ArrowLeft size={15} /> Back to sign in
          </button>
        ) : (
          <>
            <div className="auth-divider" role="separator">
              <span>or</span>
            </div>

            <button type="button" className="btn auth-demo-btn" onClick={auth.enterDemoPreview} disabled={submitting}>
              <Database size={15} /> Explore the read-only demo
            </button>
          </>
        )}

        <p className="auth-foot">
          <ShieldCheck size={14} aria-hidden="true" />
          <span>
            Workspaces are private to your organisation and governed by your role. The built-in demo is public and read-only.
          </span>
        </p>
      </main>
    </div>
  );
}
