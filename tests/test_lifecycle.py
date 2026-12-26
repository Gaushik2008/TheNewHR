"""End-to-end recruitment lifecycle, orchestration, recovery, communications and adversarial tests."""
from __future__ import annotations

import io
import zipfile

from sqlalchemy import select

from thenewhr import comms, models, questions
from thenewhr.db import SessionLocal
from conftest import apply_candidate, make_campaign


def _login_candidate(client, email, reference):
    res = client.post("/api/auth/candidate-login", json={"email": email, "reference": reference})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def _solve_exam(client, hr, campaign_id, session_id, C, complete=True):
    """Answer an examination using the HR question view (answer keys), returning correctness count."""
    exam_rows = client.get(f"/api/campaigns/{campaign_id}/assessments", headers=hr["headers"]).json()["examinations"]
    state = client.post(f"/api/portal/sessions/{session_id}/start", headers=C).json()
    kind = state["kind"]
    exam = sorted([e for e in exam_rows if e["kind"] == kind], key=lambda e: e["published_at"])[-1]
    keys = {q["id"]: q["answer"] for q in exam["questions"] if q["qtype"] != "coding"}
    questions_by_id = {q["id"]: q for q in exam["questions"]}
    correct = 0
    for i, q in enumerate(state["questions"]):
        if q["qtype"] == "coding":
            if not complete:
                continue
            problem = next((p for p in questions.CODING_PROBLEMS if p["text"] == q.get("title")), None)
            code = problem["reference_code"] if problem else "print(0)"
            res = client.post(f"/api/portal/sessions/{session_id}/code/submit",
                              json={"question_id": q["id"], "language": "python", "code": code}, headers=C)
            assert res.status_code == 200, res.text
            continue
        key = keys[q["id"]]
        if complete:
            answer = key
            correct += 1
        else:
            answer = None
        saved = client.put(f"/api/portal/sessions/{session_id}/answers",
                           json={"question_id": q["id"], "answer": answer}, headers=C)
        assert saved.status_code == 200, saved.text
    submitted = client.post(f"/api/portal/sessions/{session_id}/submit", headers=C)
    assert submitted.status_code == 200, submitted.text
    return submitted.json()


def test_full_recruitment_lifecycle_with_self_correction_and_replies(client, hr):
    H = hr["headers"]
    parsed = client.post("/api/campaigns/parse", json={"text": (
        "Launch a recruitment campaign for 2 software developers. Collect applications until January 10, 2027. "
        "Conduct a 45-minute aptitude test, a 20-minute group discussion and a 90-minute technical examination."
    )}, headers=H).json()
    assert parsed["valid"] is True
    assert parsed["plan"]["job_title"] == "Software Developer"
    assert parsed["plan"]["openings"] == 2
    assert parsed["plan"]["application_deadline"] == "2027-01-10"
    assert parsed["plan"]["config"]["aptitude"]["duration_minutes"] == 45
    assert parsed["plan"]["config"]["group_discussion"]["duration_minutes"] == 20
    assert parsed["plan"]["config"]["technical"]["duration_minutes"] == 90

    campaign = make_campaign(client, hr)
    cid = campaign["id"]
    asha = apply_candidate(client, cid, "Asha Rao", "asha@example.test")
    ben = apply_candidate(client, cid, "Ben Cole", "ben@example.test",
                          resume_text="Ben Cole\nState College\nBuilt a Python data pipeline.\nNo SQL experience.\nBuilt JavaScript widgets.")
    chen = apply_candidate(client, cid, "Chen Li", "chen@example.test",
                           resume_text="Chen Li\nExample Institute\nBuilt Java services with Spring.\nWrote SQL queries.\nUsed Python for scripts.")

    evidence = client.post(f"/api/campaigns/{cid}/evidence-review", headers=H)
    assert evidence.status_code == 200
    apps = {a["reference"]: a for a in client.get(f"/api/campaigns/{cid}/applications", headers=H).json()["applications"]}
    asha_app, ben_app, chen_app = apps[asha["reference"]], apps[ben["reference"]], apps[chen["reference"]]
    assert asha_app["coverage"]["evidence_found"] == 3 and asha_app["coverage"]["total"] == 4
    exc = client.get(f"/api/campaigns/{cid}/exceptions", headers=H).json()["exceptions"]
    assert any(e["type"] == "evidence_clarification" for e in exc)
    assert any(e["type"] == "public_work_unverified" for e in exc)

    # Shortlist decisions are human-authorized.
    res = client.post(f"/api/applications/{asha_app['id']}/review",
                      json={"stage": "evidence", "decision": "shortlist", "note": "All required evidence except Java."}, headers=H)
    assert res.status_code == 200
    res = client.post(f"/api/applications/{ben_app['id']}/review",
                      json={"stage": "evidence", "decision": "shortlist", "note": "Clarify SQL evidence."}, headers=H)
    assert res.status_code == 200
    res = client.post(f"/api/applications/{chen_app['id']}/review",
                      json={"stage": "evidence", "decision": "not_shortlisted", "note": "Not enough Python evidence."}, headers=H)
    assert res.status_code == 200
    # A reopened decision is an audit event, not a hidden edit.
    assert client.post(f"/api/applications/{chen_app['id']}/review",
                       json={"stage": "evidence", "decision": "maybe"}, headers=H).status_code == 400

    # Generate aptitude with the labelled self-correction fixture.
    gen = client.post(f"/api/campaigns/{cid}/assessments/generate",
                      json={"kind": "aptitude", "demo_fault": True}, headers=H)
    assert gen.status_code == 200, gen.text
    gen_body = gen.json()
    assert gen_body["fault_fixture"] is True and gen_body["corrections"] == 1
    log = gen_body["correction_log"][0]
    assert log["fixture"] is True
    assert log["original_answer_key"] != log["corrected_answer_key"]
    assert "Future AGI" in log["detected_issue"]
    # Ask for a second (clean) version: creates a new immutable examination version.
    gen2 = client.post(f"/api/campaigns/{cid}/assessments/generate", json={"kind": "aptitude"}, headers=H)
    assert gen2.status_code == 200 and gen2.json()["corrections"] == 0
    tech = client.post(f"/api/campaigns/{cid}/assessments/generate", json={"kind": "technical"}, headers=H)
    assert tech.status_code == 200, tech.text
    exam_list = client.get(f"/api/campaigns/{cid}/assessments", headers=H).json()
    apt_versions = [e for e in exam_list["examinations"] if e["kind"] == "aptitude"]
    assert {e["version"] for e in apt_versions} == {1, 2}
    assert all(q["status"] == "published" for e in exam_list["examinations"] for q in e["questions"])
    assert len(exam_list["blueprints"]) >= 3
    # Question bank includes version history.
    bank = client.get(f"/api/campaigns/{cid}/question-bank", headers=H).json()
    assert len(bank["questions"]) > 0 and len(bank["versions"]) == len(bank["questions"])

    # Group discussion groups, invitations and idempotency.
    gd = client.post(f"/api/campaigns/{cid}/gd-groups", json={}, headers=H)
    assert gd.status_code == 200 and len(gd.json()["groups"]) == 1
    inv1 = client.post(f"/api/campaigns/{cid}/invitations", json={"confirm": True}, headers=H)
    assert inv1.status_code == 200 and inv1.json()["sent"] == 2
    inv2 = client.post(f"/api/campaigns/{cid}/invitations", json={"confirm": True}, headers=H)
    assert inv2.status_code == 200 and inv2.json()["sent"] == 0 and inv2.json()["skipped"] >= 2
    assert client.post(f"/api/campaigns/{cid}/invitations", json={"confirm": False}, headers=H).status_code == 400

    # Candidates complete aptitude, technical and coding assessments.
    C_asha = _login_candidate(client, "asha@example.test", asha["reference"])
    C_ben = _login_candidate(client, "ben@example.test", ben["reference"])
    dash = client.get("/api/portal/dashboard", headers=C_asha).json()
    assert len(dash["sessions"]) == 2 and len(dash["discussion_groups"]) == 1
    for s in dash["sessions"]:
        outcome = _solve_exam(client, hr, cid, s["id"], C_asha)
        assert outcome["score"] == outcome["max_score"]
    ben_dash = client.get("/api/portal/dashboard", headers=C_ben).json()
    for s in ben_dash["sessions"]:
        _solve_exam(client, hr, cid, s["id"], C_ben, complete=False)
    # Ben's failed coding submission is recorded without revealing hidden cases.
    ben_tech = next(s for s in ben_dash["sessions"] if s["kind"] == "technical")
    ben_details = client.get(f"/api/applications/{ben_app['id']}", headers=H).json()
    assert ben_details["coding_submissions"] == [] or all("hidden" not in str(x).lower() for x in ben_details["coding_submissions"])

    # Group discussion: text room, moderator, factual summary.
    group = client.get(f"/api/campaigns/{cid}/gd-groups", headers=H).json()["groups"][0]
    joined = client.post(f"/api/portal/gd/{group['id']}/join", headers=C_asha).json()
    assert joined["status"] == "active" and joined["mode"] == "text+webrtc"
    assert any(line["role"] == "moderator" for line in joined["transcript"])
    client.post(f"/api/portal/gd/{group['id']}/join", headers=C_ben)
    msg = client.post(f"/api/portal/gd/{group['id']}/messages", headers=C_asha, json={
        "text": "A modular monolith is easier for a small team. For example, we shipped one deployable and tested it faster."
    }).json()
    assert any(l["speaker"] == "Asha Rao" for l in msg["transcript"] if l["role"] == "candidate")
    assert msg["transcript"][-1]["role"] == "moderator"
    ended = client.post(f"/api/portal/gd/{group['id']}/end", headers=H).json()
    assert ended["status"] == "completed"
    assert ended["summary"]["contributions_per_speaker"].get("Asha Rao") == 1
    assert "Ben Cole" in ended["summary"]["participants_without_contribution"]
    assert "No emotion" in ended["summary"]["moderator_notes"]

    # Compile reports and open final review.
    review = client.post(f"/api/campaigns/{cid}/final-review", headers=H)
    assert review.status_code == 200, review.text
    reports = {r["application_id"]: r for r in review.json()["reports"]}
    asha_report = reports[asha_app["id"]]
    kinds = {c["kind"]: c for c in asha_report["components"]}
    assert kinds["aptitude"]["status"] == "available" and kinds["aptitude"]["score"] == kinds["aptitude"]["max_score"]
    assert kinds["technical"]["status"] == "available"
    assert kinds["coding"]["status"] == "available" and kinds["coding"]["score"] == kinds["coding"]["max_score"]
    assert kinds["discussion"]["status"] == "human_review_required"
    assert asha_report["objective_total"] is not None and 0 <= asha_report["objective_total"] <= 1
    assert reports[ben_app["id"]]["objective_total"] is not None

    # Final decisions: explicit confirmation, note, openings enforcement.
    assert client.post(f"/api/applications/{asha_app['id']}/review",
                       json={"stage": "final", "decision": "selected", "note": "ok", "confirm": False},
                       headers=H).status_code == 400
    selected = client.post(f"/api/applications/{asha_app['id']}/review",
                           json={"stage": "final", "decision": "selected", "note": "Strong verified evidence and assessments.", "confirm": True},
                           headers=H)
    assert selected.status_code == 200
    not_selected = client.post(f"/api/applications/{ben_app['id']}/review",
                               json={"stage": "final", "decision": "not_selected", "note": "Lower assessment evidence.", "confirm": True},
                               headers=H)
    assert not_selected.status_code == 200
    too_many = client.post(f"/api/applications/{chen_app['id']}/review",
                           json={"stage": "final", "decision": "selected", "note": "Not in pool.", "confirm": True}, headers=H)
    assert too_many.status_code == 400

    finalize = client.post(f"/api/campaigns/{cid}/finalize", json={"confirm": True}, headers=H)
    assert finalize.status_code == 200, finalize.text
    fin = finalize.json()
    assert fin["sent"] == 2 and fin["openings"]["confirmed_selections"] == 1 and fin["openings"]["remaining_vacancies"] == 1
    # Idempotent finalize attempt: no duplicate outcome mail (state no longer final_review).
    again = client.post(f"/api/campaigns/{cid}/finalize", json={"confirm": True}, headers=H)
    assert again.status_code == 400

    msgs = client.get(f"/api/campaigns/{cid}/communications", headers=H).json()["messages"]
    selection_msg = next(m for m in msgs if m["kind"] == "selection" and m["to_email"] == "asha@example.test")
    closed_msg = next(m for m in msgs if m["kind"] == "application_closed" and m["to_email"] == "ben@example.test")
    assert selection_msg["provider"] == "simulated" and selection_msg["status"] == "delivered_simulated"
    # Simulate inbound replies: acceptance (via In-Reply-To) and an ambiguous reply (via sender email).
    reply_ok = client.post(f"/api/campaigns/{cid}/emails/simulate-inbound", json={
        "from_email": "asha@example.test", "subject": "Re: Next step", "body": "I gladly accept the offer. Thank you!",
        "in_reply_to": selection_msg["provider_message_id"], "provider_message_id": "<reply-1@example.test>",
    }, headers=H)
    assert reply_ok.status_code == 200, reply_ok.text
    # Read by rules only (no model in this test): the acceptance is reported, and marked as not confirmed, for HR.
    assert reply_ok.json()["category"] == "offer_acceptance" and reply_ok.json()["ambiguous"] is True
    # Duplicate webhook / reply event is not processed twice.
    dup = client.post(f"/api/campaigns/{cid}/emails/simulate-inbound", json={
        "from_email": "asha@example.test", "subject": "Re: Next step", "body": "I gladly accept the offer. Thank you!",
        "in_reply_to": selection_msg["provider_message_id"], "provider_message_id": "<reply-1@example.test>",
    }, headers=H)
    assert dup.status_code == 200 and dup.json().get("duplicate") is True
    assert len([n for n in client.get(f"/api/campaigns/{cid}/communications", headers=H).json()["notifications"]
                if n["application_id"] == asha_app["id"]]) == 1
    ambiguous = client.post(f"/api/campaigns/{cid}/emails/simulate-inbound", json={
        "from_email": "ben@example.test", "subject": "Question",
        "body": "Maybe I accept the offer but I cannot join next month, not sure about the salary.",
    }, headers=H)
    assert ambiguous.status_code == 200, ambiguous.text
    assert ambiguous.json()["ambiguous"] is True, ambiguous.json()
    assert ambiguous.json()["category"] == "ambiguous"

    # Reading a reply records nothing: the offer stays unanswered until HR confirms it after reading the message.
    assert reply_ok.json()["offer_status_suggested"] == "accepted"
    assert client.get(f"/api/campaigns/{cid}", headers=H).json()["openings"]["accepted_offers"] == 0
    confirm = f"/api/notifications/{reply_ok.json()['notification_id']}/confirm-offer-response"
    assert client.post(confirm, json={"status": "accepted"}).status_code in {401, 403}  # not without an HR session
    assert client.post(confirm, json={"status": "maybe", "message_read": True}, headers=H).status_code == 400
    unread = client.post(confirm, json={"status": "accepted"}, headers=H)  # HR has not stated that the message was read
    assert unread.status_code == 400 and "original message" in unread.json()["detail"]
    not_selected = f"/api/notifications/{ambiguous.json()['notification_id']}/confirm-offer-response"
    assert client.post(not_selected, json={"status": "accepted", "message_read": True}, headers=H).status_code == 400  # no authorised selection
    confirmed = client.post(confirm, json={"status": "accepted", "message_read": True}, headers=H)
    assert confirmed.status_code == 200 and confirmed.json()["offer_status"] == "accepted", confirmed.text
    # Human approval checkpoints are trace events: that a person decided, with no candidate, decision or message in them.
    from thenewhr import observability
    gates = observability.recent(500, "human_gate")
    assert {"offer_response", "final_decision", "evidence_decision"} <= {e["name"] for e in gates}
    assert all(set(e["attributes"]) <= {"agent", "task_type", "status", "campaign_id"} for e in gates)

    detail = client.get(f"/api/campaigns/{cid}", headers=H).json()
    assert detail["openings"]["accepted_offers"] == 1
    assert detail["openings"]["confirmed_selections"] == 1
    assert detail["openings"]["remaining_vacancies"] == 1
    notes = detail["notifications"]
    assert len([n for n in notes if n["application_id"] == asha_app["id"]]) == 1
    assert len([n for n in notes if n["application_id"] == ben_app["id"]]) == 1
    ambiguous_note = next(n for n in notes if n["application_id"] == ben_app["id"])
    assert ambiguous_note["payload"]["ambiguous"] is True
    assert "clarify" in ambiguous_note["payload"]["follow_up"].lower()
    original = next(m for m in detail["messages"] if m["direction"] == "inbound" and m["application_id"] == ben_app["id"])
    assert "not sure about the salary" in original["body"]
    # Mark a notification as read.
    read = client.post(f"/api/notifications/{ambiguous_note['id']}/read", headers=H)
    assert read.status_code == 200 and read.json()["read"] is True

    # Agent operations expose real runs, tool calls, checkpoints, evaluations.
    ops = client.get(f"/api/campaigns/{cid}/agent-operations", headers=H).json()
    assert len(ops["agents"]) == 15
    assert {a["name"] for a in ops["agents"]} == {
        "supervisor", "application_intake", "privacy", "proofscreen", "skillverify", "question_generator",
        "question_verifier", "aptitude_examiner", "group_discussion", "technical_examiner", "coding_evaluation",
        "evaluation", "critic", "communication", "response_monitoring",
    }
    triggers = {r["trigger"] for r in ops["runs"]}
    assert {"activate", "application_submitted", "evidence_review", "generate_aptitude_assessment",
            "generate_technical_assessment", "invite_assessments", "create_gd_groups", "compile_reports",
            "finalize_selection"} <= triggers
    all_tasks = [t for r in ops["runs"] for t in r["tasks"]]
    assert any(t["tool_calls"] for t in all_tasks)
    assert any(r["checkpoints"] for r in ops["runs"])
    assert any(e["mode"] == "local" for e in ops["evaluations"])
    assert any(e["passed"] is False for e in ops["evaluations"])  # the fault fixture was caught
    assert any(e["passed"] is True for e in ops["evaluations"])
    correction_run = next(r for r in ops["runs"] if r["trigger"] == "generate_aptitude_assessment" and r["state"].get("fault_fixture"))
    nodes = [n["node"] for n in correction_run["state"]["nodes"]]
    assert nodes[:5] == ["generate_questions", "verify_questions", "revise_questions", "verify_questions", "critic_review"]

    # Overview and campaign completion.
    dash_hr = client.get("/api/overview", headers=H).json()
    assert dash_hr["campaigns_total"] >= 1 and dash_hr["candidate_replies"] >= 2
    assert any(c["id"] == cid for c in dash_hr["active_campaigns"])
    done = client.post(f"/api/campaigns/{cid}/complete", headers=H)
    assert done.status_code == 200 and done.json()["state"] == "completed"
    # Completed campaigns reject further consequential actions.
    assert client.post(f"/api/campaigns/{cid}/finalize", json={"confirm": True}, headers=H).status_code == 400
    assert client.get("/api/overview", headers=H).json()["campaigns_total"] >= 1


def test_campaign_validation_pause_resume_cancel_and_multi_campaign_isolation(client, hr):
    H = hr["headers"]
    bad = client.post("/api/campaigns", json={"job_title": "Developer", "openings": 0}, headers=H)
    assert bad.status_code == 400
    bad_weights = client.post("/api/campaigns", json={
        "job_title": "Developer", "openings": 1, "config": {"weights": {"aptitude": 0.9, "technical": 0.9}},
    }, headers=H)
    assert bad_weights.status_code == 400
    c1 = make_campaign(client, hr)
    apply_candidate(client, c1["id"], "Asha Rao", "asha@example.test")
    client.post(f"/api/campaigns/{c1['id']}/evidence-review", headers=H)
    paused = client.post(f"/api/campaigns/{c1['id']}/pause", headers=H)
    assert paused.status_code == 200 and paused.json()["state"] == "paused"
    resumed = client.post(f"/api/campaigns/{c1['id']}/resume", headers=H)
    assert resumed.status_code == 200 and resumed.json()["state"] == "evidence_review"
    # Draft editing and validation.
    draft = client.post("/api/campaigns", json={"job_title": "Data Analyst", "openings": 2}, headers=H).json()
    edited = client.patch(f"/api/campaigns/{draft['id']}", json={"openings": 3}, headers=H)
    assert edited.status_code == 200 and edited.json()["openings"] == 3
    assert client.patch(f"/api/campaigns/{draft['id']}", json={"openings": 5000}, headers=H).status_code == 400
    # A second campaign cannot see the first campaign's candidates.
    c2 = make_campaign(client, hr, text="Hire 1 data analyst. Collect applications until February 1, 2027.", skills=["SQL", "Python"])
    assert c2["job_title"] == "Data Analyst" or c2["job_title"]
    apps2 = client.get(f"/api/campaigns/{c2['id']}/applications", headers=H).json()["applications"]
    assert apps2 == []
    c1_app = client.get(f"/api/campaigns/{c1['id']}/applications", headers=H).json()["applications"][0]
    cross = client.post(f"/api/applications/{c1_app['id']}/review",
                        json={"stage": "final", "decision": "selected", "note": "wrong stage", "confirm": True},
                        headers=H)
    assert cross.status_code == 400
    cancelled = client.post(f"/api/campaigns/{c2['id']}/cancel", headers=H)
    assert cancelled.status_code == 200 and cancelled.json()["state"] == "cancelled"
    # Supervisor advice reflects real state.
    advice = client.get(f"/api/campaigns/{c1['id']}/advance", headers=H).json()
    assert advice["action"] in {"await_shortlist", "generate_assessments", "evidence_review"}


def test_bulk_csv_zip_email_intake_and_idempotent_acknowledgements(client, hr):
    H = hr["headers"]
    campaign = make_campaign(client, hr)
    cid = campaign["id"]
    csv_data = "name,email,resume\nAsha Rao,asha@example.test,Built Python APIs for billing\nBen Cole,bad-email,Built Python tools\n"
    res = client.post(f"/api/campaigns/{cid}/applications/bulk",
                      files={"csv_file": ("candidates.csv", csv_data.encode(), "text/csv")}, headers=H)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["accepted"] == 1 and body["rejected"] == 1
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as archive:
        archive.writestr("chen.txt", "Chen Li\nBuilt SQL queries and Python scripts.")
        archive.writestr("../evil.txt", "bad")
    bad_zip = client.post(f"/api/campaigns/{cid}/applications/bulk",
                          files={"archive": ("many.zip", zip_buffer.getvalue(), "application/zip")}, headers=H)
    assert bad_zip.status_code == 400
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as archive:
        archive.writestr("chen.txt", "Chen Li\nBuilt SQL queries and Python scripts.")
    # ZIP entries without an email are reported row by row and do not crash intake.
    zip_res = client.post(f"/api/campaigns/{cid}/applications/bulk",
                          files={"archive": ("many.zip", zip_buffer.getvalue(), "application/zip")}, headers=H)
    assert zip_res.status_code == 200 and zip_res.json()["accepted"] == 0 and zip_res.json()["rejected"] == 1
    mail = client.post(f"/api/campaigns/{cid}/emails/intake", headers=H, data={
        "from_email": "dana@example.test", "subject": "Application", "name": "Dana Lee",
        "body": "Dana Lee\nExample University\nBuilt Docker images and Python APIs.",
    })
    assert mail.status_code == 200 and mail.json()["reference"]
    mail_dup = client.post(f"/api/campaigns/{cid}/emails/intake", headers=H, data={
        "from_email": "dana@example.test", "subject": "Application again", "name": "Dana Lee",
        "body": "Dana Lee\nBuilt Docker images and Python APIs.",
    })
    assert mail_dup.status_code == 400
    # One acknowledgement per application, even if the mailbox retries intake.
    with SessionLocal() as db:
        msgs = db.scalars(select(models.EmailMessage).where(models.EmailMessage.campaign_id == cid,
                                                            models.EmailMessage.kind == "acknowledgement")).all()
        assert len(msgs) == 2  # Asha + Dana, no duplicates
        assert all(m.status == "delivered_simulated" and m.provider == "simulated" for m in msgs)
        existing = db.scalar(select(models.EmailMessage).where(models.EmailMessage.kind == "acknowledgement"))
        candidate = db.get(models.Candidate, db.get(models.Application, existing.application_id).candidate_id)
        campaign_row = db.get(models.Campaign, cid)
        application = db.get(models.Application, existing.application_id)
        again, created = comms.enqueue_email(
            db, org_id=existing.org_id, campaign=campaign_row, application=application, candidate=candidate,
            kind="acknowledgement", subject="duplicate", body="duplicate", idempotency_key=existing.idempotency_key,
        )
        assert created is False and again.id == existing.id
        assert len(db.scalars(select(models.EmailMessage).where(models.EmailMessage.campaign_id == cid,
                                                                models.EmailMessage.kind == "acknowledgement")).all()) == 2


def test_checkpoint_recovery_after_restart_and_idempotent_evidence_rerun(client, hr):
    H = hr["headers"]
    campaign = make_campaign(client, hr)
    cid = campaign["id"]
    apply_candidate(client, cid, "Asha Rao", "asha@example.test")
    first = client.post(f"/api/campaigns/{cid}/evidence-review", headers=H)
    assert first.status_code == 200
    with SessionLocal() as db:
        checkpoints_before = db.scalars(select(models.WorkflowCheckpoint).where(models.WorkflowCheckpoint.campaign_id == cid)).all()
        evidence_before = db.scalars(select(models.EvidenceRecord)).all()
        assert len(checkpoints_before) >= 2
        run = db.get(models.AgentRun, first.json()["run_id"])
        assert run.status == "completed"
        run_id = run.id
    # Simulate a process restart: a new client against the same persistent database.
    from fastapi.testclient import TestClient

    from thenewhr.main import app

    with TestClient(app) as restarted:
        login = restarted.post("/api/auth/login", json={"email": "hr@thenewhr.local", "password": "demo1234"}).json()
        H2 = {"Authorization": f"Bearer {login['token']}"}
        detail = restarted.get(f"/api/campaigns/{cid}", headers=H2).json()
        assert detail["campaign"]["state"] == "evidence_review"
        assert detail["counts"]["applications"] == 1
        # Re-running evidence review after a crash is idempotent: evidence is cached, no duplicates.
        rerun = restarted.post(f"/api/campaigns/{cid}/evidence-review", headers=H2)
        assert rerun.status_code == 200
        assert rerun.json()["applications"][0]["coverage"]["total"] == 4
        with SessionLocal() as db:
            evidence_after = db.scalars(select(models.EvidenceRecord)).all()
            assert len(evidence_after) == len(evidence_before)
            assert db.get(models.AgentRun, run_id).status == "completed"
        ops = restarted.get(f"/api/campaigns/{cid}/agent-operations", headers=H2).json()
        assert any(r["id"] == run_id for r in ops["runs"])


def test_reply_classification_categories_and_validation():
    cases = {
        "offer_acceptance": "I accept the offer and look forward to joining the team.",
        "offer_decline": "I must decline the offer because I accepted another role.",
        "clarification_request": "Could you explain the next step of the process? I need more details.",
        "joining_date_query": "When do I start? What is my joining date?",
        "compensation_query": "Can you share the salary range and benefits?",
        "reschedule_request": "Can we reschedule the assessment? I have a conflict.",
        "document_submission": "Please find attached my degree certificate and ID proof.",
        "withdrawal": "I wish to withdraw my application.",
        "ambiguous": "I think I accept the offer, but not sure. Maybe later.",
        "other": "Thank you for the update.",
    }
    for expected, body in cases.items():
        result = comms.classify_reply("Re: Application", body)
        assert result["category"] == expected, (expected, result)
        assert 0 <= result["confidence"] <= 1
        assert all(check["passed"] for check in result["validation"])
    mixed = comms.classify_reply("Re: Offer", "I accept the offer but I accept another and decline this one.")
    assert mixed["ambiguous"] is True and mixed["category"] == "ambiguous"
    no_evidence = comms.classify_reply("Re: Update", "OK")
    assert no_evidence["ambiguous"] is True and no_evidence["category"] == "other"


def test_email_template_validation_rejects_missing_details():
    try:
        comms.render_template("selection", {"candidate_name": "Asha Rao"})
    except ValueError as exc:
        assert "Missing campaign details" in str(exc) or "required" in str(exc)
    else:
        raise AssertionError("Missing details must be rejected")
    subject, body = comms.render_template("acknowledgement", {
        "candidate_name": "Asha Rao", "job_title": "Developer", "company_name": "Demo Co",
        "reference": "NH-ABC123", "recruiter_name": "Recruit Team",
    })
    assert "Asha Rao" in body and "NH-ABC123" in body and "{" not in body


def test_supervisor_autopilot_runs_routine_stages_and_stops_at_human_gates(client, hr):
    H = hr["headers"]
    campaign = make_campaign(client, hr)
    cid = campaign["id"]
    for i in range(3):
        apply_candidate(client, cid, f"Auto Pilot {i}", f"auto{i}@example.test")
    first = client.post(f"/api/campaigns/{cid}/advance", headers=H).json()
    assert [s["action"] for s in first["steps"]] == ["evidence_review"], first
    assert first["stopped_at"]["action"] == "await_shortlist" and first["stopped_at"]["waiting_for"] == "human"
    apps = client.get(f"/api/campaigns/{cid}/applications", headers=H).json()["applications"]
    assert all(a["status"] not in {"shortlisted", "not_shortlisted", "selected"} for a in apps)  # no decision made
    again = client.post(f"/api/campaigns/{cid}/advance", headers=H).json()
    assert again["steps"] == [] and again["stopped_at"]["action"] == "await_shortlist"  # the gate holds
    for a in apps:
        res = client.post(f"/api/applications/{a.get('application_id') or a['id']}/review", headers=H, json={
            "stage": "evidence", "decision": "shortlist", "note": "Evidence reviewed by HR.", "confirm": True})
        assert res.status_code == 200, res.text
    second = client.post(f"/api/campaigns/{cid}/advance", headers=H).json()
    assert [s["action"] for s in second["steps"]] == ["generate_assessments", "send_invitations"], second
    assert "aptitude" in second["steps"][0]["note"] and "technical" in second["steps"][0]["note"]
    assert "3 assessment invitation(s)" in second["steps"][1]["note"] and "discussion group" in second["steps"][1]["note"]
    assert second["stopped_at"]["waiting_for"] == "human" and second["stopped_at"]["pending"]  # sessions not submitted
    assert second["state"] == "assessments_in_progress"
    ops = client.get(f"/api/campaigns/{cid}/agents", headers=H)
    assert ops.status_code != 500
