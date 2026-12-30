import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Loader2,
  RefreshCw,
  ShieldCheck,
  UserPlus,
} from "lucide-react";
import { ApiError, apiGet, apiPost } from "../api";
import { roleLabel, useAuth } from "../auth";
import type { InvitePreview } from "../types";
import { AuthBrandMark } from "./AuthScreen";

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

/**
 * Invitation landing page (/invite/<token>). Rendered after sign-in so the
 * signed-in email can be matched against the invitation before accepting.
 */
export default function InviteScreen() {
  const { token = "" } = useParams();
  const auth = useAuth();
  const navigate = useNavigate();
  const [preview, setPreview] = useState<InvitePreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [accepting, setAccepting] = useState(false);
  const [acceptError, setAcceptError] = useState<string | null>(null);
  const [accepted, setAccepted] = useState<{ orgName: string; role: string; alreadyMember: boolean } | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiGet<InvitePreview>(`/api/invites/${encodeURIComponent(token)}`, undefined, {
        workspace: null,
      });
      setPreview(res);
    } catch (err: any) {
      setPreview(null);
      setError(err instanceof ApiError ? err.detail : err?.message ?? "Could not load this invitation.");
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  const accept = async () => {
    if (accepting || !preview) return;
    setAccepting(true);
    setAcceptError(null);
    try {
      const res = await apiPost<{
        ok: boolean;
        org: { id: string; name: string | null; slug: string | null };
        role: string;
        already_member: boolean;
      }>("/api/invites/accept", { token }, undefined, { workspace: null });
      setAccepted({
        orgName: res.org?.name || "the organisation",
        role: String(res.role || "viewer"),
        alreadyMember: !!res.already_member,
      });
      await auth.refreshOrgs();
    } catch (err: any) {
      setAcceptError(err instanceof ApiError ? err.detail : err?.message ?? "Could not accept this invitation.");
    } finally {
      setAccepting(false);
    }
  };

  const openWorkspace = () => {
    auth.bumpEpoch();
    navigate("/", { replace: true });
  };

  const goHome = () => navigate("/", { replace: true });

  return (
    <div className="auth-shell">
      <div className="auth-orb auth-orb-a" aria-hidden="true" />
      <div className="auth-orb auth-orb-b" aria-hidden="true" />
      <main className="auth-card" aria-labelledby="invite-title">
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
          <h1 id="invite-title">
            {accepted ? "Invitation accepted" : preview ? `Join ${preview.org.name || "organisation"}` : "Organisation invitation"}
          </h1>
          <p>
            {accepted
              ? `You now have access to ${accepted.orgName}.`
              : `Review this invitation while signed in as ${auth.user?.email || "your account"}.`}
          </p>
        </div>

        {accepted ? (
          <div className="auth-form">
            <div className="inline-alert good" role="status">
              <CheckCircle2 size={15} />
              <span>
                {accepted.alreadyMember
                  ? `You were already a member of ${accepted.orgName}. Your existing role (${roleLabel(accepted.role)}) is unchanged.`
                  : `You joined ${accepted.orgName} as ${roleLabel(accepted.role)}.`}
              </span>
            </div>
            <button type="button" className="btn btn-accent auth-submit" onClick={openWorkspace}>
              Open workspace <ArrowRight size={15} />
            </button>
          </div>
        ) : loading ? (
          <div className="auth-form">
            <p className="auth-splash-text" role="status">
              <Loader2 size={15} className="spin" aria-hidden="true" /> Checking invitation…
            </p>
          </div>
        ) : preview ? (
          <div className="auth-form">
            {acceptError && (
              <div className="inline-alert error" role="alert">
                <AlertTriangle size={15} />
                <span>{acceptError}</span>
              </div>
            )}
            <dl className="invite-facts">
              <div>
                <dt>Organisation</dt>
                <dd>{preview.org.name || "Organisation"}</dd>
              </div>
              <div>
                <dt>Invited email</dt>
                <dd>{preview.email}</dd>
              </div>
              <div>
                <dt>Role</dt>
                <dd>
                  <span className={`role-chip role-${String(preview.role || "viewer").toLowerCase()}`}>
                    {roleLabel(preview.role)}
                  </span>
                </dd>
              </div>
              {preview.expires_at && (
                <div>
                  <dt>Expires</dt>
                  <dd>{formatDate(preview.expires_at)}</dd>
                </div>
              )}
            </dl>
            {preview.already_member && (
              <div className="inline-alert info" role="status">
                <ShieldCheck size={15} />
                <span>You are already a member of this organisation. Accepting just closes out the invitation.</span>
              </div>
            )}
            <button
              type="button"
              className="btn btn-accent auth-submit"
              onClick={() => void accept()}
              disabled={accepting}
            >
              {accepting ? (
                <>
                  <Loader2 size={15} className="spin" aria-hidden="true" /> Accepting…
                </>
              ) : (
                <>
                  <UserPlus size={15} /> Accept invitation
                </>
              )}
            </button>
            <button type="button" className="btn auth-back-btn" onClick={goHome} disabled={accepting}>
              Not now
            </button>
          </div>
        ) : (
          <div className="auth-form">
            <div className="inline-alert error" role="alert">
              <AlertTriangle size={15} />
              <span>{error ?? "This invitation link is not valid."}</span>
            </div>
            <button type="button" className="btn auth-back-btn" onClick={() => void load()}>
              <RefreshCw size={15} /> Try again
            </button>
            <button type="button" className="btn btn-accent auth-submit" onClick={goHome}>
              Go to workspace <ArrowRight size={15} />
            </button>
          </div>
        )}

        <p className="auth-foot">
          <ShieldCheck size={14} aria-hidden="true" />
          <span>
            Invitations are single-use, expire after 7 days and only work for the invited email address.
          </span>
        </p>
      </main>
    </div>
  );
}
