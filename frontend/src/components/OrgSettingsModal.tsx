import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  Crown,
  Loader2,
  MailPlus,
  RefreshCw,
  Save,
  ShieldCheck,
  Trash2,
  UserMinus,
  UserPlus,
} from "lucide-react";
import Modal from "./Modal";
import { ApiError, apiDelete, apiGet, apiPatch, apiPost } from "../api";
import { roleAtLeast, roleLabel, useAuth } from "../auth";
import type { OrgInviteCreated, OrgInviteInfo, OrgMemberInfo, OrgMembership } from "../types";

const ASSIGNABLE_ROLES = ["viewer", "editor", "admin"] as const;

function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function memberLabel(m: OrgMemberInfo): string {
  if (m.email) return m.email;
  return m.is_self ? "You" : `Member ${m.user_id.slice(0, 8)}`;
}

function errorText(err: any, fallback: string): string {
  if (err instanceof ApiError) return err.detail || fallback;
  return err?.message || fallback;
}

/**
 * Organisation settings: rename, member roles, removal, invitations and ownership transfer.
 * Mirrors backend rules: admins manage non-owners, owners manage everyone except themselves,
 * ownership only moves through the explicit transfer action.
 */
export default function OrgSettingsModal({
  org: initialOrg,
  onClose,
}: {
  org: OrgMembership;
  onClose: () => void;
}) {
  const auth = useAuth();
  const [org, setOrg] = useState<OrgMembership>(initialOrg);
  const [name, setName] = useState(initialOrg.name);
  const [members, setMembers] = useState<OrgMemberInfo[]>([]);
  const [invites, setInvites] = useState<OrgInviteInfo[]>([]);
  const [myRole, setMyRole] = useState<string>(String(initialOrg.role || "viewer"));
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState<string | null>(null);
  const [confirmTransfer, setConfirmTransfer] = useState<string | null>(null);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<string>("editor");
  const [creatingInvite, setCreatingInvite] = useState(false);
  const [newInvite, setNewInvite] = useState<{ url: string; email: string; role: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const linkRef = useRef<HTMLInputElement | null>(null);

  const orgId = org.id;

  const load = useCallback(
    async (silent = false) => {
      if (!silent) setLoading(true);
      setLoadError(null);
      try {
        const res = await apiGet<{
          items: OrgMemberInfo[];
          my_role: string;
          org: { id: string; name: string | null; slug: string | null };
        }>(`/api/orgs/${encodeURIComponent(orgId)}/members`, undefined, { workspace: null });
        setMembers(res.items ?? []);
        setMyRole(res.my_role || "viewer");
        if (res.org?.name) {
          setOrg((o) => ({ ...o, name: res.org.name as string, slug: res.org.slug ?? o.slug }));
        }
        if (roleAtLeast(res.my_role, "admin")) {
          try {
            const inv = await apiGet<{ items: OrgInviteInfo[] }>(
              `/api/orgs/${encodeURIComponent(orgId)}/invites`,
              undefined,
              { workspace: null },
            );
            setInvites(inv.items ?? []);
          } catch {
            setInvites([]);
          }
        } else {
          setInvites([]);
        }
      } catch (err: any) {
        setLoadError(errorText(err, "Could not load the organisation."));
      } finally {
        setLoading(false);
      }
    },
    [orgId],
  );

  useEffect(() => {
    void load(false);
  }, [load]);

  const canManage = roleAtLeast(myRole, "admin");
  const isOwner = myRole === "owner";
  const selfId = auth.user?.id;

  const isSelf = (m: OrgMemberInfo) => !!m.is_self || (!!selfId && m.user_id === selfId);
  const canEditMember = (m: OrgMemberInfo) => {
    if (!canManage || isSelf(m)) return false;
    if (m.role === "owner") return false;
    return true;
  };
  const canRemoveMember = (m: OrgMemberInfo) => {
    if (!canManage || isSelf(m)) return false;
    if (m.role === "owner" && !isOwner) return false;
    return true;
  };
  const canTransferTo = (m: OrgMemberInfo) => isOwner && !isSelf(m) && m.role !== "owner";

  const resetFeedback = () => {
    setError(null);
    setNotice(null);
  };

  const rename = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !canManage) return;
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Organisation name cannot be blank.");
      return;
    }
    if (trimmed === org.name) {
      resetFeedback();
      setNotice("The organisation name is unchanged.");
      return;
    }
    setBusy("rename");
    resetFeedback();
    try {
      const res = await apiPatch<{ item: OrgMembership }>(`/api/orgs/${encodeURIComponent(orgId)}`, {
        name: trimmed,
      });
      setOrg((o) => ({ ...o, ...res.item }));
      setName(res.item.name);
      await auth.refreshOrgs();
      setNotice("Organisation renamed.");
    } catch (err: any) {
      setError(errorText(err, "Could not rename the organisation."));
    } finally {
      setBusy(null);
    }
  };

  const changeRole = async (m: OrgMemberInfo, role: string) => {
    if (busy || role === m.role) return;
    setBusy(`role:${m.user_id}`);
    resetFeedback();
    setConfirmRemove(null);
    setConfirmTransfer(null);
    try {
      await apiPatch(`/api/orgs/${encodeURIComponent(orgId)}/members/${encodeURIComponent(m.user_id)}`, { role });
      await Promise.all([load(true), auth.refreshOrgs()]);
      setNotice(`${memberLabel(m)} is now ${roleLabel(role).toLowerCase()}.`);
    } catch (err: any) {
      setError(errorText(err, "Could not change that member's role."));
    } finally {
      setBusy(null);
    }
  };

  const removeMember = async (m: OrgMemberInfo) => {
    if (busy) return;
    setBusy(`remove:${m.user_id}`);
    resetFeedback();
    try {
      await apiDelete(
        `/api/orgs/${encodeURIComponent(orgId)}/members/${encodeURIComponent(m.user_id)}`,
      );
      setConfirmRemove(null);
      await Promise.all([load(true), auth.refreshOrgs()]);
      setNotice(`${memberLabel(m)} was removed from the organisation.`);
    } catch (err: any) {
      setError(errorText(err, "Could not remove that member."));
    } finally {
      setBusy(null);
    }
  };

  const transferOwnership = async (m: OrgMemberInfo) => {
    if (busy) return;
    setBusy(`transfer:${m.user_id}`);
    resetFeedback();
    try {
      const res = await apiPost<{ ok: boolean; owner_id: string; your_role: string }>(
        `/api/orgs/${encodeURIComponent(orgId)}/transfer-ownership`,
        { user_id: m.user_id },
      );
      setConfirmTransfer(null);
      setConfirmRemove(null);
      setMyRole(res.your_role || "admin");
      await Promise.all([load(true), auth.refreshOrgs()]);
      setNotice(`${memberLabel(m)} now owns ${org.name}. You are now an admin.`);
    } catch (err: any) {
      setError(errorText(err, "Could not transfer ownership."));
    } finally {
      setBusy(null);
    }
  };

  const createInvite = async (e: FormEvent) => {
    e.preventDefault();
    if (creatingInvite || !canManage) return;
    const email = inviteEmail.trim();
    if (!email) {
      setError("Enter an email address to invite.");
      return;
    }
    setCreatingInvite(true);
    resetFeedback();
    setCopied(false);
    try {
      const res = await apiPost<OrgInviteCreated>(`/api/orgs/${encodeURIComponent(orgId)}/invites`, {
        email,
        role: inviteRole,
      });
      setNewInvite({
        url: `${window.location.origin}${res.accept_path}`,
        email: res.item.email,
        role: String(res.item.role),
      });
      setInviteEmail("");
      setInvites((list) => [res.item, ...list.filter((i) => i.id !== res.item.id)]);
    } catch (err: any) {
      setError(errorText(err, "Could not create the invitation."));
    } finally {
      setCreatingInvite(false);
    }
  };

  const copyLink = async () => {
    if (!newInvite) return;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(newInvite.url);
      } else {
        linkRef.current?.select();
        document.execCommand("copy");
      }
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      linkRef.current?.select();
      setError("Could not copy automatically — select the link and copy it manually.");
    }
  };

  const revokeInvite = async (inv: OrgInviteInfo) => {
    if (busy) return;
    setBusy(`invite:${inv.id}`);
    resetFeedback();
    try {
      await apiDelete(`/api/orgs/${encodeURIComponent(orgId)}/invites/${encodeURIComponent(inv.id)}`);
      setInvites((list) => list.filter((i) => i.id !== inv.id));
      setNewInvite((cur) => (cur && cur.email === inv.email ? null : cur));
      setNotice(`Invitation for ${inv.email} revoked.`);
    } catch (err: any) {
      setError(errorText(err, "Could not revoke the invitation."));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      size="lg"
      eyebrow="Organisation settings"
      title={org.name || "Organisation"}
      subtitle="Members, roles, invitations and ownership. Changes take effect immediately for everyone in this organisation."
      footer={
        <>
          <button type="button" className="btn" onClick={() => void load(false)} disabled={loading || !!busy}>
            <RefreshCw size={14} className={loading ? "spin" : ""} /> Refresh
          </button>
          <div className="modal-foot-spacer" />
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={!!busy}>
            Close
          </button>
        </>
      }
    >
      <div className="org-settings">
        {error && (
          <div className="inline-alert error" role="alert">
            <AlertTriangle size={15} />
            <span>{error}</span>
          </div>
        )}
        {notice && (
          <div className="inline-alert good" role="status">
            <Check size={15} />
            <span>{notice}</span>
          </div>
        )}

        {loading && members.length === 0 ? (
          <div className="account-empty org-loading" role="status">
            <Loader2 size={14} className="spin" /> Loading organisation…
          </div>
        ) : loadError && members.length === 0 ? (
          <div className="inline-alert error" role="alert">
            <AlertTriangle size={15} />
            <span>{loadError}</span>
          </div>
        ) : (
          <>
            <section className="settings-section org-section" aria-labelledby="org-general-heading">
              <h3 id="org-general-heading">General</h3>
              <form className="org-rename-form" onSubmit={rename} noValidate>
                <div className="field">
                  <label htmlFor="org-name-input">Organisation name</label>
                  <div className="org-inline-control">
                    <input
                      id="org-name-input"
                      type="text"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      maxLength={120}
                      disabled={!canManage || busy === "rename"}
                    />
                    {canManage && (
                      <button
                        type="submit"
                        className="btn btn-accent btn-sm"
                        disabled={!!busy || !name.trim() || name.trim() === org.name}
                      >
                        {busy === "rename" ? <Loader2 size={14} className="spin" /> : <Save size={14} />} Save name
                      </button>
                    )}
                  </div>
                  <small>
                    {canManage
                      ? "Visible to every member of this organisation."
                      : "Only admins and owners can rename the organisation."}
                  </small>
                </div>
              </form>
            </section>

            <section className="settings-section org-section" aria-labelledby="org-members-heading">
              <div className="org-section-head">
                <h3 id="org-members-heading">Members</h3>
                <span className="org-count">{members.length}</span>
              </div>
              <ul className="org-member-list" role="list">
                {members.map((m) => {
                  const self = isSelf(m);
                  const editable = canEditMember(m);
                  const removable = canRemoveMember(m);
                  const transferable = canTransferTo(m);
                  const roleBusy = busy === `role:${m.user_id}`;
                  const removeBusy = busy === `remove:${m.user_id}`;
                  const transferBusy = busy === `transfer:${m.user_id}`;
                  return (
                    <li key={m.user_id} className="org-member">
                      <div className="org-member-row">
                        <span className="account-avatar org-member-avatar" aria-hidden="true">
                          {(m.email || "?").trim().charAt(0).toUpperCase() || "?"}
                        </span>
                        <span className="org-member-main">
                          <strong title={m.email ?? m.user_id}>
                            {memberLabel(m)}
                            {self && <span className="org-self-chip">You</span>}
                          </strong>
                          <span>
                            {roleLabel(m.role)}
                            {m.created_at ? ` · joined ${formatDate(m.created_at)}` : ""}
                          </span>
                        </span>

                        {editable ? (
                          <label className="org-role-select">
                            <span className="sr-only">Role for {memberLabel(m)}</span>
                            <select
                              value={String(m.role)}
                              onChange={(e) => void changeRole(m, e.target.value)}
                              disabled={!!busy || roleBusy}
                              aria-label={`Role for ${memberLabel(m)}`}
                            >
                              {ASSIGNABLE_ROLES.map((r) => (
                                <option key={r} value={r}>
                                  {roleLabel(r)}
                                </option>
                              ))}
                            </select>
                            {roleBusy && <Loader2 size={13} className="spin org-inline-spin" />}
                          </label>
                        ) : (
                          <span className={`role-chip role-${String(m.role || "viewer").toLowerCase()}`}>
                            {roleLabel(m.role)}
                          </span>
                        )}

                        {(removable || transferable) && (
                          <span className="org-member-actions">
                            {transferable && (
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm org-action-btn"
                                onClick={() => {
                                  resetFeedback();
                                  setConfirmRemove(null);
                                  setConfirmTransfer(confirmTransfer === m.user_id ? null : m.user_id);
                                }}
                                disabled={!!busy}
                                title="Make this member the owner"
                              >
                                <Crown size={13} /> Transfer
                              </button>
                            )}
                            {removable && (
                              <button
                                type="button"
                                className="btn btn-ghost btn-sm org-action-btn org-action-danger"
                                onClick={() => {
                                  resetFeedback();
                                  setConfirmTransfer(null);
                                  setConfirmRemove(confirmRemove === m.user_id ? null : m.user_id);
                                }}
                                disabled={!!busy}
                                title="Remove this member from the organisation"
                              >
                                <UserMinus size={13} /> Remove
                              </button>
                            )}
                          </span>
                        )}
                      </div>

                      {confirmRemove === m.user_id && (
                        <div className="org-confirm" role="alertdialog" aria-label="Confirm member removal">
                          <span>
                            Remove <strong>{memberLabel(m)}</strong> from {org.name}? They will lose access to
                            every workspace in this organisation.
                          </span>
                          <span className="org-confirm-actions">
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => setConfirmRemove(null)}
                              disabled={removeBusy}
                            >
                              Cancel
                            </button>
                            <button
                              type="button"
                              className="btn btn-danger btn-sm"
                              onClick={() => void removeMember(m)}
                              disabled={removeBusy}
                            >
                              {removeBusy ? <Loader2 size={13} className="spin" /> : <Trash2 size={13} />}
                              {removeBusy ? "Removing…" : "Remove member"}
                            </button>
                          </span>
                        </div>
                      )}

                      {confirmTransfer === m.user_id && (
                        <div className="org-confirm" role="alertdialog" aria-label="Confirm ownership transfer">
                          <span>
                            Make <strong>{memberLabel(m)}</strong> the owner of {org.name}? You will become an
                            admin and only the new owner can transfer ownership back.
                          </span>
                          <span className="org-confirm-actions">
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => setConfirmTransfer(null)}
                              disabled={transferBusy}
                            >
                              Cancel
                            </button>
                            <button
                              type="button"
                              className="btn btn-accent btn-sm"
                              onClick={() => void transferOwnership(m)}
                              disabled={transferBusy}
                            >
                              {transferBusy ? <Loader2 size={13} className="spin" /> : <Crown size={13} />}
                              {transferBusy ? "Transferring…" : "Transfer ownership"}
                            </button>
                          </span>
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
              <p className="settings-role-note">
                <ShieldCheck size={14} aria-hidden="true" />
                <span>
                  {isOwner
                    ? "As owner you can manage every member and transfer ownership. You cannot change your own role or remove yourself."
                    : canManage
                      ? "Admins can invite and manage editors and viewers. Owners can only be changed by an owner."
                      : "Only admins and owners can invite people or change roles."}
                </span>
              </p>
            </section>

            {canManage && (
              <section className="settings-section org-section" aria-labelledby="org-invites-heading">
                <div className="org-section-head">
                  <h3 id="org-invites-heading">Invitations</h3>
                  {invites.length > 0 && <span className="org-count">{invites.length} pending</span>}
                </div>

                <form className="org-invite-form" onSubmit={createInvite} noValidate>
                  <div className="field org-invite-email">
                    <label htmlFor="org-invite-email">Invite by email</label>
                    <input
                      id="org-invite-email"
                      type="email"
                      value={inviteEmail}
                      onChange={(e) => setInviteEmail(e.target.value)}
                      placeholder="teammate@company.com"
                      maxLength={254}
                      autoComplete="off"
                      disabled={creatingInvite}
                    />
                  </div>
                  <div className="field org-invite-role">
                    <label htmlFor="org-invite-role">Role</label>
                    <select
                      id="org-invite-role"
                      value={inviteRole}
                      onChange={(e) => setInviteRole(e.target.value)}
                      disabled={creatingInvite}
                    >
                      {ASSIGNABLE_ROLES.map((r) => (
                        <option key={r} value={r}>
                          {roleLabel(r)}
                        </option>
                      ))}
                    </select>
                  </div>
                  <button
                    type="submit"
                    className="btn btn-accent org-invite-submit"
                    disabled={creatingInvite || !inviteEmail.trim()}
                  >
                    {creatingInvite ? <Loader2 size={14} className="spin" /> : <UserPlus size={14} />}
                    {creatingInvite ? "Creating…" : "Create invite link"}
                  </button>
                </form>

                {newInvite && (
                  <div className="org-new-invite" role="status">
                    <div className="org-new-invite-head">
                      <MailPlus size={15} aria-hidden="true" />
                      <span>
                        Invite link for <strong>{newInvite.email}</strong> as {roleLabel(newInvite.role)}
                      </span>
                    </div>
                    <div className="org-inline-control">
                      <input
                        ref={linkRef}
                        type="text"
                        readOnly
                        value={newInvite.url}
                        aria-label="Invite link"
                        onFocus={(e) => e.currentTarget.select()}
                      />
                      <button type="button" className="btn btn-sm" onClick={() => void copyLink()}>
                        {copied ? <Check size={14} /> : <Copy size={14} />} {copied ? "Copied" : "Copy link"}
                      </button>
                    </div>
                    <p className="org-hint">
                      Share this single-use link with them. It expires in 7 days and only works when signed in as{" "}
                      {newInvite.email}. No invitation email is sent automatically.
                    </p>
                  </div>
                )}

                {invites.length === 0 ? (
                  <p className="org-empty">No pending invitations.</p>
                ) : (
                  <ul className="org-invite-list" role="list">
                    {invites.map((inv) => {
                      const revoking = busy === `invite:${inv.id}`;
                      return (
                        <li key={inv.id} className={`org-invite ${inv.expired ? "is-expired" : ""}`}>
                          <span className="org-invite-main">
                            <strong title={inv.email}>{inv.email}</strong>
                            <span>
                              <span className={`role-chip role-${String(inv.role || "viewer").toLowerCase()}`}>
                                {roleLabel(inv.role)}
                              </span>
                              <span className="org-invite-expiry">
                                {inv.expired ? "Expired" : "Expires"} {formatDate(inv.expires_at)}
                              </span>
                            </span>
                          </span>
                          <button
                            type="button"
                            className="btn btn-ghost btn-sm org-action-btn org-action-danger"
                            onClick={() => void revokeInvite(inv)}
                            disabled={!!busy}
                            aria-label={`Revoke invitation for ${inv.email}`}
                          >
                            {revoking ? <Loader2 size={13} className="spin" /> : <Trash2 size={13} />}
                            {revoking ? "Revoking…" : "Revoke"}
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}
