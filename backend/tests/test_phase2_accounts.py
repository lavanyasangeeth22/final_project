"""Phase 2 account management tests: organisations, members, role changes,
invitations, ownership transfer and audit events.

Runs against the in-memory ``FakeSupabase`` (Auth + PostgREST) from the M2 tests;
no network or real credentials are used.
"""
from __future__ import annotations

import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import app.auth as auth
import app.db as db
import app.main as main
from test_phase2_m2 import FakeSupabase


# ---------------------------------------------------------------------------
# Fixtures & helpers
# ---------------------------------------------------------------------------
@pytest.fixture
def supa(monkeypatch: pytest.MonkeyPatch):
    fake = FakeSupabase()
    monkeypatch.setenv("RP_AUTH_MODE", "supabase")
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "anon-test")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-test")
    monkeypatch.setenv("RP_INSECURE_COOKIES", "1")
    monkeypatch.setenv("RP_STORAGE_MODE", "local")
    monkeypatch.setenv("RP_JOB_MODE", "local")
    monkeypatch.setattr(urllib.request, "urlopen", fake.urlopen)
    auth.clear_token_cache()
    yield fake
    auth.clear_token_cache()


@pytest.fixture
def api(supa: FakeSupabase):
    return TestClient(main.app)


def _user(fake: FakeSupabase, email: str, uid: str | None = None) -> str:
    uid = uid or f"user-{uuid.uuid4().hex[:6]}"
    fake.add_user(email, "secret123", uid)
    return uid


def _member(fake: FakeSupabase, uid: str, role: str, org_id: str | None = None, name: str = "Acme") -> str:
    org_id = org_id or f"org-{uuid.uuid4().hex[:6]}"
    if not any(o["id"] == org_id for o in fake.tables["organisations"]):
        fake.add_org(org_id, name)
    fake.add_membership(org_id, uid, role)
    return org_id


def _audit_actions(fake: FakeSupabase, org_id: str) -> list[str]:
    return [e["action"] for e in fake.tables["audit_events"] if e.get("org_id") == org_id]


# ---------------------------------------------------------------------------
# Local mode & auth gate
# ---------------------------------------------------------------------------
def test_local_mode_keeps_single_org_and_blocks_management(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("RP_AUTH_MODE", "local")
    auth.clear_token_cache()
    client = TestClient(main.app)
    assert client.get("/api/orgs").json()["items"][0]["id"] == "local"
    assert client.post("/api/orgs", json={"name": "Acme"}).status_code == 403
    assert client.patch("/api/orgs/local", json={"name": "X"}).status_code == 403
    assert client.get("/api/orgs/local/members").status_code == 403
    assert client.get("/api/orgs/local/invites").status_code == 403


def test_account_endpoints_require_authentication(supa: FakeSupabase, api: TestClient):
    uid = _user(supa, "owner@example.com")
    org_id = _member(supa, uid, "owner")
    assert api.post("/api/orgs", json={"name": "Acme"}).status_code == 401
    assert api.patch(f"/api/orgs/{org_id}", json={"name": "X"}).status_code == 401
    assert api.get(f"/api/orgs/{org_id}/members").status_code == 401
    assert api.get(f"/api/orgs/{org_id}/invites").status_code == 401
    assert api.post(f"/api/orgs/{org_id}/invites", json={"email": "a@example.com"}).status_code == 401
    assert api.get("/api/invites/whatever-token").status_code == 401
    assert api.post("/api/invites/accept", json={"token": "whatever-token"}).status_code == 401


def test_csrf_origin_check_applies_to_org_management(supa: FakeSupabase, api: TestClient):
    uid = _user(supa, "owner@example.com")
    org_id = _member(supa, uid, "owner")
    headers = {**supa.bearer(uid), "Origin": "https://evil.example"}
    assert api.patch(f"/api/orgs/{org_id}", headers=headers, json={"name": "X"}).status_code == 403
    # Same-origin browser requests pass the Origin check.
    ok_headers = {**supa.bearer(uid), "Origin": "http://testserver"}
    assert api.patch(f"/api/orgs/{org_id}", headers=ok_headers, json={"name": "Renamed"}).status_code == 200


# ---------------------------------------------------------------------------
# Create / rename organisation
# ---------------------------------------------------------------------------
def test_create_org_makes_caller_owner_with_unique_slug_and_audit(supa: FakeSupabase, api: TestClient):
    uid = _user(supa, "founder@example.com")
    r = api.post("/api/orgs", headers=supa.bearer(uid), json={"name": "  Northwind Retail  "})
    assert r.status_code == 201, r.text
    org = r.json()["item"]
    assert org["name"] == "Northwind Retail"
    assert org["role"] == "owner"
    assert org["slug"].startswith("northwind-retail-")
    assert 3 <= len(org["slug"]) <= 63
    memberships = [m for m in supa.tables["memberships"] if m["org_id"] == org["id"]]
    assert len(memberships) == 1
    assert memberships[0]["user_id"] == uid and memberships[0]["role"] == "owner"
    assert "org.create" in _audit_actions(supa, org["id"])

    second = api.post("/api/orgs", headers=supa.bearer(uid), json={"name": "Northwind Retail"})
    assert second.status_code == 201
    assert second.json()["item"]["slug"] != org["slug"]

    listed = {o["id"] for o in api.get("/api/orgs", headers=supa.bearer(uid)).json()["items"]}
    assert {org["id"], second.json()["item"]["id"]} <= listed
    assert api.post("/api/orgs", headers=supa.bearer(uid), json={"name": "   "}).status_code == 422
    assert api.post("/api/orgs", headers=supa.bearer(uid), json={"name": ""}).status_code == 422


def test_rename_org_requires_admin_and_non_members_get_404(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    editor = _user(supa, "editor@example.com")
    viewer = _user(supa, "viewer@example.com")
    outsider = _user(supa, "outsider@example.com")
    org_id = _member(supa, owner, "owner")
    _member(supa, editor, "editor", org_id)
    _member(supa, viewer, "viewer", org_id)

    assert api.patch(f"/api/orgs/{org_id}", headers=supa.bearer(editor), json={"name": "No"}).status_code == 403
    assert api.patch(f"/api/orgs/{org_id}", headers=supa.bearer(viewer), json={"name": "No"}).status_code == 403
    r = api.patch(f"/api/orgs/{org_id}", headers=supa.bearer(outsider), json={"name": "No"})
    assert r.status_code == 404 and r.json()["detail"] == "Organisation not found."

    ok = api.patch(f"/api/orgs/{org_id}", headers=supa.bearer(owner), json={"name": "Renamed Co"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["item"]["name"] == "Renamed Co" and ok.json()["item"]["role"] == "owner"
    assert next(o for o in supa.tables["organisations"] if o["id"] == org_id)["name"] == "Renamed Co"
    assert "org.update" in _audit_actions(supa, org_id)
    assert api.patch(f"/api/orgs/{org_id}", headers=supa.bearer(owner), json={"name": "  "}).status_code == 422


# ---------------------------------------------------------------------------
# Members & role changes
# ---------------------------------------------------------------------------
def test_list_members_visible_to_members_and_404_to_outsiders(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    viewer = _user(supa, "viewer@example.com")
    outsider = _user(supa, "outsider@example.com")
    org_id = _member(supa, owner, "owner")
    _member(supa, viewer, "viewer", org_id)

    r = api.get(f"/api/orgs/{org_id}/members", headers=supa.bearer(viewer))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["my_role"] == "viewer"
    assert body["org"]["id"] == org_id
    by_id = {m["user_id"]: m for m in body["items"]}
    assert set(by_id) == {owner, viewer}
    assert by_id[owner]["role"] == "owner" and by_id[owner]["email"] == "owner@example.com"
    assert by_id[viewer]["is_self"] is True and by_id[owner]["is_self"] is False

    r = api.get(f"/api/orgs/{org_id}/members", headers=supa.bearer(outsider))
    assert r.status_code == 404 and r.json()["detail"] == "Organisation not found."


def test_role_changes_follow_hierarchy(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    admin = _user(supa, "admin@example.com")
    editor = _user(supa, "editor@example.com")
    viewer = _user(supa, "viewer@example.com")
    org_id = _member(supa, owner, "owner")
    _member(supa, admin, "admin", org_id)
    _member(supa, editor, "editor", org_id)
    _member(supa, viewer, "viewer", org_id)
    H = supa.bearer

    # Admin can promote/demote non-owners.
    r = api.patch(f"/api/orgs/{org_id}/members/{editor}", headers=H(admin), json={"role": "admin"})
    assert r.status_code == 200, r.text
    assert r.json()["item"]["role"] == "admin" and r.json()["item"]["email"] == "editor@example.com"
    assert api.patch(f"/api/orgs/{org_id}/members/{editor}", headers=H(owner), json={"role": "editor"}).status_code == 200
    assert api.patch(f"/api/orgs/{org_id}/members/{viewer}", headers=H(admin), json={"role": "editor"}).status_code == 200
    assert "member.role_update" in _audit_actions(supa, org_id)

    # Admin cannot touch owners; owners cannot change their own role.
    assert api.patch(f"/api/orgs/{org_id}/members/{owner}", headers=H(admin), json={"role": "viewer"}).status_code == 403
    assert api.patch(f"/api/orgs/{org_id}/members/{owner}", headers=H(owner), json={"role": "admin"}).status_code == 400
    # Editors/viewers cannot change roles at all.
    assert api.patch(f"/api/orgs/{org_id}/members/{viewer}", headers=H(editor), json={"role": "admin"}).status_code == 403
    assert api.patch(f"/api/orgs/{org_id}/members/{viewer}", headers=H(viewer), json={"role": "admin"}).status_code == 403
    # Ownership only moves through the dedicated transfer endpoint.
    assert api.patch(f"/api/orgs/{org_id}/members/{editor}", headers=H(owner), json={"role": "owner"}).status_code == 422
    # Unknown target and invalid role.
    assert api.patch(f"/api/orgs/{org_id}/members/user-ghost", headers=H(owner), json={"role": "viewer"}).status_code == 404
    assert api.patch(f"/api/orgs/{org_id}/members/{viewer}", headers=H(owner), json={"role": "superuser"}).status_code == 422


def test_remove_member_rules_and_effects(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    admin = _user(supa, "admin@example.com")
    editor = _user(supa, "editor@example.com")
    viewer = _user(supa, "viewer@example.com")
    org_id = _member(supa, owner, "owner")
    _member(supa, admin, "admin", org_id)
    _member(supa, editor, "editor", org_id)
    _member(supa, viewer, "viewer", org_id)
    H = supa.bearer

    # Editors/viewers cannot remove anyone.
    assert api.delete(f"/api/orgs/{org_id}/members/{viewer}", headers=H(editor)).status_code == 403
    assert api.delete(f"/api/orgs/{org_id}/members/{editor}", headers=H(viewer)).status_code == 403
    # Admin cannot remove owners or themselves.
    assert api.delete(f"/api/orgs/{org_id}/members/{owner}", headers=H(admin)).status_code == 403
    assert api.delete(f"/api/orgs/{org_id}/members/{admin}", headers=H(admin)).status_code == 400
    assert api.delete(f"/api/orgs/{org_id}/members/user-ghost", headers=H(admin)).status_code == 404

    r = api.delete(f"/api/orgs/{org_id}/members/{viewer}", headers=H(admin))
    assert r.status_code == 204
    remaining = {(m["user_id"], m["role"]) for m in supa.tables["memberships"] if m["org_id"] == org_id}
    assert (viewer, "viewer") not in remaining
    assert (owner, "owner") in remaining
    assert "member.remove" in _audit_actions(supa, org_id)
    # Removing twice is a 404.
    assert api.delete(f"/api/orgs/{org_id}/members/{viewer}", headers=H(admin)).status_code == 404
    # The removed member loses access to the organisation.
    assert api.get(f"/api/orgs/{org_id}/members", headers=H(viewer)).status_code == 404


# ---------------------------------------------------------------------------
# Invitations
# ---------------------------------------------------------------------------
def test_create_invite_stores_only_token_hash_and_lists_pending(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    admin = _user(supa, "admin@example.com")
    editor = _user(supa, "editor@example.com")
    viewer = _user(supa, "viewer@example.com")
    org_id = _member(supa, owner, "owner")
    _member(supa, admin, "admin", org_id)
    _member(supa, editor, "editor", org_id)
    _member(supa, viewer, "viewer", org_id)
    H = supa.bearer

    r = api.post(f"/api/orgs/{org_id}/invites", headers=H(admin), json={"email": "  New.Person@Example.com ", "role": "editor"})
    assert r.status_code == 201, r.text
    body = r.json()
    token = body["token"]
    assert len(token) >= 32
    assert body["accept_path"] == f"/invite/{token}"
    assert body["item"]["email"] == "new.person@example.com"
    assert body["item"]["role"] == "editor"
    stored = next(i for i in supa.tables["invitations"] if i["id"] == body["item"]["id"])
    assert stored["token_hash"] != token and token not in stored.values()
    exp = datetime.fromisoformat(str(stored["expires_at"]).replace("Z", "+00:00"))
    assert timedelta(days=6, hours=23) < exp - datetime.now(timezone.utc) <= timedelta(days=7)
    assert "invite.create" in _audit_actions(supa, org_id)

    # Pending list hides the hash and token.
    listed = api.get(f"/api/orgs/{org_id}/invites", headers=H(owner))
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert len(items) == 1
    assert items[0]["email"] == "new.person@example.com" and items[0]["expired"] is False
    assert "token_hash" not in items[0] and "token" not in items[0]

    # Validation and role gates.
    assert api.post(f"/api/orgs/{org_id}/invites", headers=H(owner), json={"email": "not-an-email"}).status_code == 422
    assert api.post(f"/api/orgs/{org_id}/invites", headers=H(owner), json={"email": "owner@example.com"}).status_code == 400
    assert api.post(f"/api/orgs/{org_id}/invites", headers=H(owner), json={"email": "editor@example.com"}).status_code == 409
    assert api.post(f"/api/orgs/{org_id}/invites", headers=H(owner), json={"email": "new.person@example.com"}).status_code == 409
    assert api.post(f"/api/orgs/{org_id}/invites", headers=H(owner), json={"email": "x@example.com", "role": "owner"}).status_code == 422
    assert api.post(f"/api/orgs/{org_id}/invites", headers=H(editor), json={"email": "y@example.com"}).status_code == 403
    assert api.post(f"/api/orgs/{org_id}/invites", headers=H(viewer), json={"email": "y@example.com"}).status_code == 403
    assert api.get(f"/api/orgs/{org_id}/invites", headers=H(viewer)).status_code == 403
    assert api.get(f"/api/orgs/{org_id}/invites", headers=H(_user(supa, "stranger@example.com"))).status_code == 404
    assert len([i for i in supa.tables["invitations"] if i["org_id"] == org_id]) == 1


def test_revoke_invite_removes_it(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    viewer = _user(supa, "viewer@example.com")
    org_id = _member(supa, owner, "owner")
    _member(supa, viewer, "viewer", org_id)
    r = api.post(f"/api/orgs/{org_id}/invites", headers=supa.bearer(owner), json={"email": "pending@example.com"})
    assert r.status_code == 201
    invite_id = r.json()["item"]["id"]

    assert api.delete(f"/api/orgs/{org_id}/invites/{invite_id}", headers=supa.bearer(viewer)).status_code == 403
    assert api.delete(f"/api/orgs/{org_id}/invites/{invite_id}", headers=supa.bearer(owner)).status_code == 204
    assert api.get(f"/api/orgs/{org_id}/invites", headers=supa.bearer(owner)).json()["items"] == []
    assert api.delete(f"/api/orgs/{org_id}/invites/{invite_id}", headers=supa.bearer(owner)).status_code == 404
    assert "invite.revoke" in _audit_actions(supa, org_id)


def test_invite_preview_and_accept_flow(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    invitee = _user(supa, "invitee@example.com")
    wrong = _user(supa, "wrong@example.com")
    org_id = _member(supa, owner, "owner", name="Invite Org")
    H = supa.bearer

    created = api.post(f"/api/orgs/{org_id}/invites", headers=H(owner), json={"email": "invitee@example.com", "role": "admin"})
    assert created.status_code == 201
    token = created.json()["token"]
    invite_id = created.json()["item"]["id"]

    # Preview requires the matching signed-in email.
    assert api.get("/api/invites/not-a-real-token", headers=H(invitee)).status_code == 404
    assert api.get(f"/api/invites/{token}", headers=H(wrong)).status_code == 403
    prev = api.get(f"/api/invites/{token}", headers=H(invitee))
    assert prev.status_code == 200, prev.text
    assert prev.json()["org"]["name"] == "Invite Org"
    assert prev.json()["role"] == "admin" and prev.json()["already_member"] is False
    assert prev.json()["signed_in_as"] == "invitee@example.com"

    # Wrong user cannot accept.
    assert api.post("/api/invites/accept", headers=H(wrong), json={"token": token}).status_code == 403
    # Accept creates the membership with the invited role and invited_by.
    acc = api.post("/api/invites/accept", headers=H(invitee), json={"token": token})
    assert acc.status_code == 200, acc.text
    org_slug = next(o["slug"] for o in supa.tables["organisations"] if o["id"] == org_id)
    assert acc.json() == {
        "ok": True,
        "org": {"id": org_id, "name": "Invite Org", "slug": org_slug},
        "role": "admin",
        "already_member": False,
    }
    membership = next(m for m in supa.tables["memberships"] if m["org_id"] == org_id and m["user_id"] == invitee)
    assert membership["role"] == "admin" and membership["invited_by"] == owner
    stored = next(i for i in supa.tables["invitations"] if i["id"] == invite_id)
    assert stored["accepted_at"]
    assert "invite.accept" in _audit_actions(supa, org_id)
    # The new admin can now see members and the invitee's org list includes the org.
    assert api.get(f"/api/orgs/{org_id}/members", headers=H(invitee)).status_code == 200
    orgs = {o["id"]: o for o in api.get("/api/orgs", headers=H(invitee)).json()["items"]}
    assert orgs[org_id]["role"] == "admin"
    # A single-use token cannot be replayed (preview or accept).
    assert api.get(f"/api/invites/{token}", headers=H(invitee)).status_code == 404
    assert api.post("/api/invites/accept", headers=H(invitee), json={"token": token}).status_code == 404


def test_invite_for_existing_member_keeps_role_and_expired_or_tampered_links_fail(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    invitee = _user(supa, "invitee@example.com")
    org_id = _member(supa, owner, "owner")
    H = supa.bearer

    # Invite, then add the user to the org through another path before they accept.
    created = api.post(f"/api/orgs/{org_id}/invites", headers=H(owner), json={"email": "invitee@example.com", "role": "viewer"})
    token = created.json()["token"]
    _member(supa, invitee, "editor", org_id)
    acc = api.post("/api/invites/accept", headers=H(invitee), json={"token": token})
    assert acc.status_code == 200, acc.text
    assert acc.json()["already_member"] is True
    assert acc.json()["role"] == "editor"
    assert next(m for m in supa.tables["memberships"] if m["org_id"] == org_id and m["user_id"] == invitee)["role"] == "editor"

    # Expired invitation: listed as expired and rejected with 410.
    second = api.post(f"/api/orgs/{org_id}/invites", headers=H(owner), json={"email": "late@example.com", "role": "viewer"})
    late_token = second.json()["token"]
    late_invite = next(i for i in supa.tables["invitations"] if i["id"] == second.json()["item"]["id"])
    late_invite["expires_at"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    late_user = _user(supa, "late@example.com")
    assert api.get("/api/invites/" + late_token, headers=H(late_user)).status_code == 410
    assert api.post("/api/invites/accept", headers=H(late_user), json={"token": late_token}).status_code == 410
    listed = {i["id"]: i for i in api.get(f"/api/orgs/{org_id}/invites", headers=H(owner)).json()["items"]}
    assert listed[late_invite["id"]]["expired"] is True
    # An expired invite no longer blocks a fresh invite for the same email.
    assert api.post(f"/api/orgs/{org_id}/invites", headers=H(owner), json={"email": "late@example.com"}).status_code == 201
    # Tampered/unknown tokens are a 404.
    assert api.post("/api/invites/accept", headers=H(late_user), json={"token": token + "x"}).status_code == 404


# ---------------------------------------------------------------------------
# Ownership transfer
# ---------------------------------------------------------------------------
def test_transfer_ownership_swaps_roles_atomically(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    admin = _user(supa, "admin@example.com")
    editor = _user(supa, "editor@example.com")
    org_id = _member(supa, owner, "owner")
    _member(supa, admin, "admin", org_id)
    _member(supa, editor, "editor", org_id)
    H = supa.bearer

    # Only the current owner may transfer.
    assert api.post(f"/api/orgs/{org_id}/transfer-ownership", headers=H(admin), json={"user_id": editor}).status_code == 403
    assert api.post(f"/api/orgs/{org_id}/transfer-ownership", headers=H(editor), json={"user_id": editor}).status_code == 403
    assert api.post(f"/api/orgs/{org_id}/transfer-ownership", headers=H(owner), json={"user_id": owner}).status_code == 400
    assert api.post(f"/api/orgs/{org_id}/transfer-ownership", headers=H(owner), json={"user_id": "user-ghost"}).status_code == 404

    r = api.post(f"/api/orgs/{org_id}/transfer-ownership", headers=H(owner), json={"user_id": admin})
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "owner_id": admin, "your_role": "admin"}
    roles = {m["user_id"]: m["role"] for m in supa.tables["memberships"] if m["org_id"] == org_id}
    assert roles[admin] == "owner" and roles[owner] == "admin" and roles[editor] == "editor"
    assert "ownership.transfer" in _audit_actions(supa, org_id)

    # The new owner can do owner-only things; the previous owner is now an admin.
    assert api.post(f"/api/orgs/{org_id}/transfer-ownership", headers=H(owner), json={"user_id": editor}).status_code == 403
    assert api.post(f"/api/orgs/{org_id}/transfer-ownership", headers=H(admin), json={"user_id": owner}).status_code == 200
    roles = {m["user_id"]: m["role"] for m in supa.tables["memberships"] if m["org_id"] == org_id}
    assert roles[owner] == "owner" and roles[admin] == "admin"
    # Already-owner target is rejected instead of silently demoting the caller.
    assert api.post(f"/api/orgs/{org_id}/transfer-ownership", headers=H(owner), json={"user_id": owner}).status_code == 400


def test_transfer_ownership_rolls_back_promotion_when_demotion_fails(supa: FakeSupabase, monkeypatch: pytest.MonkeyPatch):
    org_id = "org-tx"
    supa.add_org(org_id, "Tx Org")
    supa.add_membership(org_id, "u-owner", "owner")
    supa.add_membership(org_id, "u-editor", "editor")

    real_update = db.update_membership_role

    def flaky_update(org: str, user_id: str, role: str):
        if user_id == "u-owner" and role == "admin":
            raise db.DatabaseError("boom")
        return real_update(org, user_id, role)

    monkeypatch.setattr(db, "update_membership_role", flaky_update)
    with pytest.raises(db.DatabaseError):
        db.transfer_ownership(org_id, "u-owner", "u-editor")
    roles = {m["user_id"]: m["role"] for m in supa.tables["memberships"] if m["org_id"] == org_id}
    assert roles == {"u-owner": "owner", "u-editor": "editor"}


# ---------------------------------------------------------------------------
# Failure handling
# ---------------------------------------------------------------------------
def test_org_store_outage_maps_to_503(supa: FakeSupabase, api: TestClient):
    owner = _user(supa, "owner@example.com")
    org_id = _member(supa, owner, "owner")
    supa.fail_all_db = True
    H = supa.bearer(owner)
    assert api.post("/api/orgs", headers=H, json={"name": "Acme"}).status_code == 503
    assert api.patch(f"/api/orgs/{org_id}", headers=H, json={"name": "Acme"}).status_code == 503
    assert api.get(f"/api/orgs/{org_id}/members", headers=H).status_code == 503
    assert api.patch(f"/api/orgs/{org_id}/members/someone", headers=H, json={"role": "viewer"}).status_code == 503
    assert api.get(f"/api/orgs/{org_id}/invites", headers=H).status_code == 503
    assert api.post(f"/api/orgs/{org_id}/invites", headers=H, json={"email": "x@example.com"}).status_code == 503
    assert api.post(f"/api/orgs/{org_id}/transfer-ownership", headers=H, json={"user_id": "someone"}).status_code == 503
