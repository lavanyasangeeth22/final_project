import { useEffect, useId, useRef, useState } from "react";
import { Building2, ChevronDown, CircleAlert, Loader2, LogIn, LogOut, Plus, RefreshCw, Settings2 } from "lucide-react";
import { roleLabel, useAuth } from "../auth";
import type { OrgMembership } from "../types";
import CreateOrgModal from "./CreateOrgModal";
import OrgSettingsModal from "./OrgSettingsModal";

function initialOf(email: string | null | undefined): string {
  const ch = (email ?? "").trim().charAt(0);
  return ch ? ch.toUpperCase() : "?";
}

function shortName(email: string | null | undefined): string {
  const clean = (email ?? "").trim();
  if (!clean) return "Account";
  const at = clean.indexOf("@");
  return at > 0 ? clean.slice(0, at) : clean;
}

/**
 * Topbar account control for hosted (Supabase-backed) deployments.
 * Local mode renders nothing so the single-user dev experience is unchanged;
 * anonymous visitors in the public demo see a "Sign in" button instead.
 */
export default function AccountMenu() {
  const auth = useAuth();
  const [open, setOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [settingsOrg, setSettingsOrg] = useState<OrgMembership | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const btnRef = useRef<HTMLButtonElement | null>(null);
  const panelId = useId();

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        btnRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  if (!auth.authRequired) return null;

  if (!auth.authenticated || !auth.user) {
    if (!auth.demoPreview) return null;
    return (
      <button type="button" className="btn btn-sm btn-accent account-signin-btn" onClick={auth.exitDemoPreview}>
        <LogIn size={14} /> Sign in
      </button>
    );
  }

  const user = auth.user;
  const email = user.email ?? "";

  const signOut = async () => {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await auth.logout();
    } finally {
      setSigningOut(false);
    }
  };

  return (
    <>
      <div className={`account-menu ${open ? "open" : ""}`} ref={wrapRef}>
        <button
          type="button"
          ref={btnRef}
          className="account-btn"
          onClick={() => setOpen((o) => !o)}
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-controls={panelId}
          aria-label={`Account menu for ${email || "signed-in user"}`}
          title={email || "Account"}
        >
          <span className="account-avatar" aria-hidden="true">
            {initialOf(email)}
          </span>
          <span className="account-btn-name">{shortName(email)}</span>
          <ChevronDown size={14} className="account-chev" aria-hidden="true" />
        </button>

        {open && (
          <div className="account-pop" id={panelId} role="dialog" aria-label="Account">
            <div className="account-pop-head">
              <span className="account-avatar account-avatar-lg" aria-hidden="true">
                {initialOf(email)}
              </span>
              <div className="account-pop-id">
                <strong title={email}>{email || "Signed in"}</strong>
                <span>Signed in</span>
              </div>
            </div>

            <div className="account-section">
              <div className="account-section-head">
                <span>Organisations</span>
                <span className="account-section-actions">
                  <button
                    type="button"
                    className="icon-btn icon-btn-sm"
                    onClick={() => void auth.refreshOrgs()}
                    disabled={auth.orgsLoading}
                    aria-label="Refresh organisations"
                    title="Refresh organisations"
                  >
                    <RefreshCw size={13} className={auth.orgsLoading ? "spin" : ""} />
                  </button>
                  <button
                    type="button"
                    className="icon-btn icon-btn-sm"
                    onClick={() => {
                      setOpen(false);
                      setCreateOpen(true);
                    }}
                    aria-label="Create organisation"
                    title="Create organisation"
                  >
                    <Plus size={14} />
                  </button>
                </span>
              </div>
              {auth.orgsError && auth.orgs.length === 0 ? (
                <div className="account-error" role="alert">
                  <CircleAlert size={14} />
                  <span>{auth.orgsError}</span>
                </div>
              ) : auth.orgsLoading && auth.orgs.length === 0 ? (
                <div className="account-empty">
                  <Loader2 size={13} className="spin" /> Loading organisations…
                </div>
              ) : auth.orgs.length === 0 ? (
                <div className="account-empty">
                  No organisations yet. Use the + button above to create one and invite teammates.
                </div>
              ) : (
                <ul className="account-orgs" role="list">
                  {auth.orgs.map((org) => (
                    <li key={org.id} className="account-org">
                      <span className="account-org-icon" aria-hidden="true">
                        <Building2 size={14} />
                      </span>
                      <span className="account-org-main">
                        <strong title={org.name}>{org.name}</strong>
                        <span>Organisation</span>
                      </span>
                      <span className={`role-chip role-${String(org.role || "viewer").toLowerCase()}`}>
                        {roleLabel(org.role)}
                      </span>
                      <button
                        type="button"
                        className="icon-btn icon-btn-sm account-org-manage"
                        onClick={() => {
                          setOpen(false);
                          setSettingsOrg(org);
                        }}
                        aria-label={`Manage ${org.name}`}
                        title="Members, roles and invitations"
                      >
                        <Settings2 size={13} />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <div className="account-pop-foot">
              <button type="button" className="btn btn-sm account-signout" onClick={() => void signOut()} disabled={signingOut}>
                {signingOut ? <Loader2 size={14} className="spin" /> : <LogOut size={14} />} {signingOut ? "Signing out…" : "Sign out"}
              </button>
            </div>
            <p className="account-pop-note">Your role decides what you can change. Owners can delete workspaces and manage members; editors can add data and rerun analyses.</p>
          </div>
        )}
      </div>

      {settingsOrg && (
        <OrgSettingsModal key={settingsOrg.id} org={settingsOrg} onClose={() => setSettingsOrg(null)} />
      )}
      {createOpen && (
        <CreateOrgModal
          onClose={() => setCreateOpen(false)}
          onCreated={(org) => {
            setCreateOpen(false);
            setSettingsOrg(org);
          }}
        />
      )}
    </>
  );
}
