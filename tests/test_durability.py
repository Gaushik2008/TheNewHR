"""Interrupted execution: a run that dies mid-stage can be started again without duplicates or bypassed gates."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from conftest import apply_candidate, make_campaign
from thenewhr import models, orchestration as orch
from thenewhr.db import SessionLocal


class Crash(RuntimeError):
    """Stands in for the process dying."""


def _count(model, **where) -> int:
    with SessionLocal() as db:
        query = select(func.count()).select_from(model)
        for key, value in where.items():
            query = query.where(getattr(model, key) == value)
        return db.scalar(query)


def _setup(client, hr, n=3):
    campaign = make_campaign(client, hr)
    for i in range(n):
        apply_candidate(client, campaign["id"], f"Durable {i}", f"durable{i}@example.test")
    return campaign["id"]


def _shortlist_all(client, hr, cid):
    for a in client.get(f"/api/campaigns/{cid}/applications", headers=hr["headers"]).json()["applications"]:
        client.post(f"/api/applications/{a['id']}/review", headers=hr["headers"], json={
            "stage": "evidence", "decision": "shortlist", "note": "Reviewed by HR.", "confirm": True})


def _advance(client, hr, cid):
    return client.post(f"/api/campaigns/{cid}/advance", headers=hr["headers"])


# Report compilation is not in this list: it needs submitted exam sessions, which this test does not create.
@pytest.mark.parametrize("crash_in", ["run_evidence_review", "generate_second_paper", "invite_assessments",
                                      "create_gd_groups"])
def test_crash_in_any_stage_then_resume_leaves_no_duplicates(client, hr, monkeypatch, crash_in):
    cid = _setup(client, hr)
    H = hr["headers"]
    real = {name: getattr(orch, name) for name in ("run_evidence_review", "generate_assessment", "invite_assessments",
                                                   "create_gd_groups", "compile_and_open_final_review")}
    calls = {"generate": 0}

    def crashing(name):
        def wrapper(*args, **kwargs):
            if name == "generate_assessment":
                calls["generate"] += 1
                if crash_in == "generate_second_paper" and calls["generate"] == 2:
                    raise Crash("died after the first paper was committed")
                return real[name](*args, **kwargs)
            if name == crash_in:
                real[name](*args, **kwargs)  # the work happened, then the process died before it was committed
                raise Crash(name)
            return real[name](*args, **kwargs)
        return wrapper

    for name in real:
        monkeypatch.setattr(orch, name, crashing(name))

    def advance_until_crash():
        try:
            return _advance(client, hr, cid)
        except Crash:
            with SessionLocal() as db:  # what a restart does
                orch.recover_interrupted_runs(db)
                db.commit()
            return None

    advance_until_crash()                       # evidence review (may crash)
    for name in real:                           # after the "restart" everything works again
        if crash_in in {"run_evidence_review"}:
            monkeypatch.setattr(orch, name, real[name])
    if crash_in == "run_evidence_review":
        assert _advance(client, hr, cid).json()["stopped_at"]["action"] == "await_shortlist"
    _shortlist_all(client, hr, cid)
    advance_until_crash()                       # papers, invitations, groups (may crash)
    for name in real:
        monkeypatch.setattr(orch, name, real[name])
    resumed = _advance(client, hr, cid).json()  # resume after the restart
    assert resumed["state"] == "assessments_in_progress", resumed
    # Exactly one published paper per round, one invitation and one session pair per candidate, one set of groups.
    assert _count(models.Examination, campaign_id=cid, kind="aptitude", status="published") == 1
    assert _count(models.Examination, campaign_id=cid, kind="technical", status="published") == 1
    assert _count(models.EmailMessage, campaign_id=cid, kind="assessment_invitation") == 3
    assert _count(models.ExaminationSession, campaign_id=cid) == 6
    assert _count(models.DiscussionGroup, campaign_id=cid) == 1
    assert _count(models.EmailMessage, campaign_id=cid, kind="gd_invitation") == 3
    # No decision was made by anyone but HR, and no run is left "running".
    apps = client.get(f"/api/campaigns/{cid}/applications", headers=H).json()["applications"]
    assert {a["status"] for a in apps} == {"shortlisted"}
    assert _count(models.AuthorizedDecision, campaign_id=cid, stage="final") == 0
    assert _count(models.AgentRun, campaign_id=cid, status="running") == 0
    again = _advance(client, hr, cid).json()    # running it once more changes nothing
    assert again["steps"] == [] and _count(models.EmailMessage, campaign_id=cid, kind="assessment_invitation") == 3


def test_pause_and_cancel_stop_the_autopilot_and_second_run_is_refused(client, hr):
    cid = _setup(client, hr)
    H = hr["headers"]
    assert client.post(f"/api/campaigns/{cid}/pause", headers=H).status_code == 200
    paused = _advance(client, hr, cid).json()
    assert paused["steps"] == [] and paused["stopped_at"]["action"] == "paused"
    assert _count(models.EvidenceRecord) == 0   # nothing ran while paused
    assert client.post(f"/api/campaigns/{cid}/resume", headers=H).status_code == 200
    assert [s["action"] for s in _advance(client, hr, cid).json()["steps"]] == ["evidence_review"]
    with SessionLocal() as db:                   # another autopilot is still marked as running on this campaign
        campaign = db.get(models.Campaign, cid)
        orch.start_run(db, campaign, "supervisor_autopilot")
        db.commit()
    busy = _advance(client, hr, cid)
    assert busy.status_code == 400 and "already working" in busy.json()["detail"]
    with SessionLocal() as db:                   # a restart clears it
        assert orch.recover_interrupted_runs(db) == 1
        db.commit()
    assert client.post(f"/api/campaigns/{cid}/cancel", headers=H).status_code == 200
    cancelled = _advance(client, hr, cid).json()
    assert cancelled["steps"] == [] and cancelled["stopped_at"]["action"] == "cancelled"


def test_time_budget_and_no_progress_guard(client, hr, monkeypatch):
    cid = _setup(client, hr)
    monkeypatch.setattr(orch, "AUTOPILOT_BUDGET_SECONDS", -1.0)
    out = _advance(client, hr, cid).json()
    assert out["steps"] == [] and out["stopped_at"]["action"] == "time_budget"
    monkeypatch.setattr(orch, "AUTOPILOT_BUDGET_SECONDS", 300.0)
    monkeypatch.setattr(orch, "run_evidence_review", lambda *a, **k: {"processed": 0})  # a step that changes nothing
    stuck = _advance(client, hr, cid).json()
    assert [s["action"] for s in stuck["steps"]] == ["evidence_review"] and stuck["stopped_at"]["action"] == "no_progress"
