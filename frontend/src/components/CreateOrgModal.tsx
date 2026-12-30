import { useState } from "react";
import type { FormEvent } from "react";
import { Building2, Loader2 } from "lucide-react";
import Modal from "./Modal";
import { ApiError, apiPost } from "../api";
import { useAuth } from "../auth";
import type { OrgMembership } from "../types";

/**
 * Small dialog for creating a new organisation. The creator becomes its owner,
 * and the settings dialog opens next so they can invite teammates straight away.
 */
export default function CreateOrgModal({
  onClose,
  onCreated,
}: {
  onClose: () => void;
  onCreated: (org: OrgMembership) => void;
}) {
  const auth = useAuth();
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (saving) return;
    const trimmed = name.trim();
    if (!trimmed) {
      setError("Enter an organisation name.");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const res = await apiPost<{ item: OrgMembership }>("/api/orgs", { name: trimmed });
      await auth.refreshOrgs();
      onCreated(res.item);
    } catch (err: any) {
      setError(err instanceof ApiError ? err.detail : err?.message ?? "Could not create the organisation.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={onClose}
      size="sm"
      eyebrow="Organisations"
      title="Create an organisation"
      subtitle="Organisations group workspaces and teammates. You will be its owner and can invite members afterwards."
      footer={
        <>
          <button type="button" className="btn" onClick={onClose} disabled={saving}>
            Cancel
          </button>
          <div className="modal-foot-spacer" />
          <button type="submit" form="create-org-form" className="btn btn-accent" disabled={saving || !name.trim()}>
            {saving ? <Loader2 size={14} className="spin" /> : <Building2 size={14} />}
            {saving ? "Creating…" : "Create organisation"}
          </button>
        </>
      }
    >
      <form id="create-org-form" className="org-form" onSubmit={submit} noValidate>
        {error && (
          <div className="inline-alert error" role="alert">
            <span>{error}</span>
          </div>
        )}
        <div className={`field ${error ? "has-error" : ""}`}>
          <label htmlFor="create-org-name">Organisation name</label>
          <input
            id="create-org-name"
            type="text"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              if (error) setError(null);
            }}
            placeholder="e.g. Northwind Retail"
            maxLength={120}
            autoComplete="organization"
            disabled={saving}
            data-autofocus
          />
          <small>You can rename it later in organisation settings.</small>
        </div>
      </form>
    </Modal>
  );
}
