"""Phase 4 regression: every public-demo judge gets a private synthetic workspace.

Two visitors must never share campaigns, candidates, applications, assessments,
communications or agent traces; a visitor cannot reach administrator routes or
reset another workspace; expired workspaces and their data are purged.
"""
from __future__ import annotations

import time

import pytest

from thenewhr import demo_workspace, orchestration as orch, usage
from thenewhr.db import SessionLocal
from thenewhr.models import Application, Campaign, DemoWorkspace, Organization, User

OBJECTIVE = (
    "Launch a recruitment campaign for 2 software developers. Collect applications until January 10, 2027. "
    "Conduct a 45-minute aptitude test, a 20-minute group discussion and a 90-minute technical examination."
)
CAMPAIGN_PAYLOAD = {"source_text": OBJECTIVE, "required_skills": ["Python", "SQL", "Docker", "Java"]}


@pytest.fixture()
def public_demo(monkeypatch):
    monkeypatch.setenv("THENEWHR_PUBLIC_DEMO", "1")
    monkeypatch.setenv("THENEWHR_DEMO_SEED", "0")  # isolation tests build only what they need
    usage.reset_runtime_state()
    yield
    usage.reset_runtime_state()


def _demo_login(client, resume_token: str = "") -> dict:
    # A fresh cookie jar per call unless an explicit resume token is supplied, so
    # each call models a distinct visitor/browser.
    client.cookies.clear()
    headers = {"X-Demo-Token": resume_token} if resume_token else {}
    res = client.post("/api/auth/demo-login", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def _auth(body: dict) -> dict:
    return {"Authorization": f"Bearer {body['token']}"}


def test_two_visitors_are_fully_isolated_and_self_reset_cannot_touch_the_other(client, public_demo):
    # --- Visitor A: own campaign + candidate application -------------------
    a = _demo_login(client)
    ha = _auth(a)
    org_a = a["user"]["org_id"]
    assert a["user"]["role"] == "recruiter"  # never an administrator

    created = client.post("/api/campaigns", json=CAMPAIGN_PAYLOAD, headers=ha)
    assert created.status_code == 200, created.text
    cid_a = created.json()["id"]
    assert client.post(f"/api/campaigns/{cid_a}/activate", headers=ha).status_code == 200
    applied = client.post("/api/portal/applications", data={
        "campaign_id": cid_a, "name": "Asha Rao", "email": "asha@example.test",
        "resume_text": "Asha Rao\nBuilt Python APIs and SQL reports with Docker and Java.",
    })
    assert applied.status_code == 200, applied.text
    app_a = applied.json()["application_id"]

    # --- Visitor B: separate organisation ----------------------------------
    b = _demo_login(client)
    hb = _auth(b)
    org_b = b["user"]["org_id"]
    assert org_b != org_a

    # B sees an empty workspace and cannot reach any of A's resources.
    assert client.get("/api/overview", headers=hb).json()["campaigns_total"] == 0
    assert client.get("/api/campaigns", headers=hb).json()["campaigns"] == []
    assert client.get(f"/api/campaigns/{cid_a}", headers=hb).status_code == 404
    assert client.get(f"/api/campaigns/{cid_a}/applications", headers=hb).status_code == 404
    assert client.get(f"/api/applications/{app_a}", headers=hb).status_code == 404
    assert client.post(f"/api/applications/{app_a}/review", headers=hb,
                       json={"stage": "evidence", "decision": "shortlist", "note": "x"}).status_code == 404
    assert client.get(f"/api/campaigns/{cid_a}/communications", headers=hb).status_code == 404
    assert client.get(f"/api/campaigns/{cid_a}/agent-operations", headers=hb).status_code == 404

    # B can create their own campaign; it is independent.
    cid_b = client.post("/api/campaigns", json=CAMPAIGN_PAYLOAD, headers=hb).json()["id"]

    # A cannot use administrator routes.
    assert client.post("/api/admin/retention/run", headers=ha).status_code == 403

    # --- A resets ONLY their own workspace ----------------------------------
    reset = client.post("/api/demo/reset", headers=ha)
    assert reset.status_code == 200, reset.text
    assert reset.json()["user"]["org_id"] != org_a
    # A's old token is dead (the owning user was deleted with the workspace).
    assert client.get("/api/campaigns", headers=ha).status_code == 401
    # B's workspace and campaign are untouched.
    assert client.get(f"/api/campaigns/{cid_b}", headers=hb).status_code == 200
    assert [c["id"] for c in client.get("/api/campaigns", headers=hb).json()["campaigns"]] == [cid_b]


def test_resume_token_returns_the_same_workspace(client, public_demo):
    first = _demo_login(client)
    token = first["workspace_token"]
    resumed = _demo_login(client, resume_token=token)
    assert resumed["user"]["org_id"] == first["user"]["org_id"]
    assert resumed["workspace"]["id"] == first["workspace"]["id"]
    # The opaque token is never the raw database id.
    assert token != first["workspace"]["id"]


def test_workspace_creation_is_throttled_per_address(client, public_demo, monkeypatch):
    monkeypatch.setenv("THENEWHR_DEMO_WORKSPACES_PER_IP_HOUR", "2")
    assert _demo_login(client).get("token")
    assert _demo_login(client).get("token")
    client.cookies.clear()
    third = client.post("/api/auth/demo-login")
    assert third.status_code == 429
    assert "workspace" in third.json()["detail"].lower()


def test_seeded_workspace_is_rich_and_synthetic(client, monkeypatch):
    monkeypatch.setenv("THENEWHR_PUBLIC_DEMO", "1")
    monkeypatch.delenv("THENEWHR_DEMO_SEED", raising=False)  # seed on
    usage.reset_runtime_state()
    try:
        body = _demo_login(client)
        headers = _auth(body)
        campaigns = client.get("/api/campaigns", headers=headers).json()["campaigns"]
        assert len(campaigns) == 1
        cid = campaigns[0]["id"]
        applications = client.get(f"/api/campaigns/{cid}/applications", headers=headers).json()["applications"]
        assert len(applications) == 6
        ops = client.get(f"/api/campaigns/{cid}/agent-operations", headers=headers)
        assert ops.status_code == 200 and len(ops.json()["runs"]) >= 1
        assert client.get(f"/api/campaigns/{cid}/communications", headers=headers).status_code == 200
        health = client.get("/api/health").json()
        assert health["email_mode"] == "simulated_outbox"  # no real email in the public demo
        # Every seeded person is a synthetic example.test address.
        assert all("@example.test" in a["candidate"]["email"] for a in applications)
    finally:
        usage.reset_runtime_state()


def test_public_openings_list_is_scoped_to_the_visitors_workspace(client, public_demo):
    a = _demo_login(client)
    ha = _auth(a)
    cid = client.post("/api/campaigns", json=CAMPAIGN_PAYLOAD, headers=ha).json()["id"]
    assert client.post(f"/api/campaigns/{cid}/activate", headers=ha).status_code == 200

    # The same browser carries judge A's workspace cookie, so the public list shows A's role.
    openings_a = client.get("/api/portal/openings").json()["openings"]
    assert any(o["campaign_id"] == cid for o in openings_a)

    # Judge B's cookie scopes the list to B's (empty, seed-off) workspace: A's role is absent.
    _demo_login(client)
    openings_b = client.get("/api/portal/openings").json()["openings"]
    assert all(o["campaign_id"] != cid for o in openings_b)

    # A cookieless caller cannot enumerate any judge's campaigns.
    client.cookies.clear()
    assert client.get("/api/portal/openings").json()["openings"] == []


def test_expired_workspace_and_all_rows_are_purged():
    db = SessionLocal()
    ws, user, _raw = demo_workspace.create_workspace(db)
    org_id, user_id, ws_id = ws.org_id, user.id, ws.id
    campaign = orch.create_campaign(db, org_id=org_id, user_id=user_id, payload=CAMPAIGN_PAYLOAD)
    orch.activate_campaign(db, campaign, user_id)
    submission = orch.submit_application(
        db, campaign, name="Purge Me", email="purge@example.test",
        resume_text="Purge Me\nBuilt Python services and SQL reports.")
    db.commit()
    application_id = submission["application_id"]
    ws.expires_at = time.time() - 1
    db.commit()
    db.close()

    removed = demo_workspace.purge_expired()
    assert removed >= 1

    check = SessionLocal()
    try:
        assert check.get(Organization, org_id) is None
        assert check.get(User, user_id) is None
        assert check.get(DemoWorkspace, ws_id) is None
        assert check.get(Application, application_id) is None
        assert check.query(Campaign).filter(Campaign.org_id == org_id).count() == 0
        assert check.query(Application).filter(Application.org_id == org_id).count() == 0
    finally:
        check.close()
