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


@pytest.mark.parametrize("failure", ["worker_dies_mid_compilation", "database_fails_at_commit"])
def test_interrupted_report_compilation_resumes_without_duplicates(client, hr, monkeypatch, failure):
    """Reports are compiled for all candidates or for none; a restart finishes the job once and keeps HR's approvals."""
    from sqlalchemy.exc import OperationalError

    from thenewhr.agents import EvaluationAgent
    cid = _setup(client, hr)
    H = hr["headers"]
    _advance(client, hr, cid)
    _shortlist_all(client, hr, cid)
    assert _advance(client, hr, cid).json()["state"] == "assessments_in_progress"
    for a in client.get(f"/api/campaigns/{cid}/applications", headers=H).json()["applications"]:
        C = {"Authorization": "Bearer " + client.post("/api/auth/candidate-login", json={
            "email": a["candidate"]["email"], "reference": a["reference"]}).json()["token"]}
        for s in client.get("/api/portal/dashboard", headers=C).json()["sessions"]:
            client.post(f"/api/portal/sessions/{s['id']}/start", headers=C)
            assert client.post(f"/api/portal/sessions/{s['id']}/submit", headers=C).status_code == 200

    def snapshot():
        with SessionLocal() as db:
            return {
                "emails": db.scalar(select(func.count()).select_from(models.EmailMessage).where(models.EmailMessage.campaign_id == cid)),
                "shortlist_approvals": _count(models.AuthorizedDecision, campaign_id=cid, stage="evidence"),
                "final_decisions": _count(models.AuthorizedDecision, campaign_id=cid, stage="final"),
                "results": _count(models.AssessmentResult, campaign_id=cid),
                "statuses": sorted(a.status for a in db.scalars(select(models.Application).where(models.Application.campaign_id == cid))),
                "state": db.get(models.Campaign, cid).state,
            }

    before = snapshot()
    real_compile, real_checkpoint = EvaluationAgent.compile_report, orch.checkpoint
    calls = {"n": 0}
    if failure == "worker_dies_mid_compilation":
        def dying(db, application, campaign):
            calls["n"] += 1
            if calls["n"] >= 2:  # stays down until the restart, so the task's own retry cannot finish the job
                raise Crash("died while compiling the second report")
            return real_compile(db, application, campaign)
        monkeypatch.setattr(EvaluationAgent, "compile_report", staticmethod(dying))
        expected = Crash
    else:
        def failing(db, run, node, state):
            if node == "compile_reports":
                raise OperationalError("COMMIT", {}, Exception("database is unavailable"))
            return real_checkpoint(db, run, node, state)
        monkeypatch.setattr(orch, "checkpoint", failing)
        expected = OperationalError
    if failure == "worker_dies_mid_compilation":
        # The task retries, fails again and the Supervisor hands the problem to a person instead of spinning.
        stopped = _advance(client, hr, cid).json()
        assert stopped["stopped_at"]["action"] == "exception" and stopped["steps"][0]["status"] == "failed", stopped
    else:
        with pytest.raises(expected):
            _advance(client, hr, cid)
    with SessionLocal() as db:  # what a restart does
        orch.recover_interrupted_runs(db)
        db.commit()
    # Nothing half-done is visible: no candidate is marked assessed, the campaign has not moved, nothing was sent.
    assert snapshot() == before and before["state"] == "assessments_in_progress"
    assert _count(models.AgentRun, campaign_id=cid, status="running") == 0
    assert _count(models.AgentRun, campaign_id=cid, trigger="compile_reports", status="completed") == 0

    # After the restart one more transient failure is retried inside the task; no candidate may be listed twice.
    calls["n"] = -10

    def flaky(db, application, campaign):
        calls["n"] += 1
        if calls["n"] == -8:
            raise RuntimeError("transient failure on the second report")
        return real_compile(db, application, campaign)
    monkeypatch.setattr(EvaluationAgent, "compile_report", staticmethod(flaky))
    monkeypatch.setattr(orch, "checkpoint", real_checkpoint)
    resumed = _advance(client, hr, cid).json()
    assert resumed["steps"][0]["note"] == "Assessment reports compiled for 3 candidate(s)."
    monkeypatch.setattr(EvaluationAgent, "compile_report", staticmethod(real_compile))
    assert resumed["state"] == "final_review" and resumed["stopped_at"]["waiting_for"] == "human", resumed
    after = snapshot()
    assert after["statuses"] == ["assessed"] * 3
    assert {k: after[k] for k in ("emails", "shortlist_approvals", "final_decisions", "results")} == \
           {k: before[k] for k in ("emails", "shortlist_approvals", "final_decisions", "results")}
    assert before["shortlist_approvals"] == 3 and after["final_decisions"] == 0  # HR's gates: kept, and none invented
    assert _count(models.AgentRun, campaign_id=cid, trigger="compile_reports", status="completed") == 1
    # The compiled report and a later read of the same candidate agree, and running again compiles nothing new.
    with SessionLocal() as db:
        run = db.scalar(select(models.AgentRun).where(models.AgentRun.campaign_id == cid, models.AgentRun.trigger == "compile_reports",
                                                      models.AgentRun.status == "completed"))
        task = db.scalar(select(models.AgentTask).where(models.AgentTask.run_id == run.id))
        compiled = {r["application_id"]: r for r in orch.loads(task.output, {})["reports"]}
    assert len(compiled) == 3
    for app_id, report in compiled.items():
        again = client.get(f"/api/applications/{app_id}", headers=H).json()
        assert again["objective_total"] == report["objective_total"]
        assert [(c["kind"], c["score"]) for c in again["components"]] == [(c["kind"], c["score"]) for c in report["components"]]
    assert _advance(client, hr, cid).json()["steps"] == []
    assert _count(models.AgentRun, campaign_id=cid, trigger="compile_reports", status="completed") == 1
    assert snapshot() == after
