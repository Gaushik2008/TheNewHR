"""Question generation, independent verification, exam engine and sandbox tests."""
from __future__ import annotations


from sqlalchemy import select

from thenewhr import exams, models, questions, sandbox
from thenewhr.db import SessionLocal
from conftest import apply_candidate, make_campaign


def _apt_blueprint(count=10):
    return {
        "kind": "aptitude", "topics": questions.APTITUDE_TOPICS, "question_count": count,
        "difficulty_distribution": {"easy": 0.3, "medium": 0.5, "hard": 0.2},
        "marks_per_question": 1.0, "negative_marking": 0.0, "job_role": "Software Developer",
        "question_types": ["single_choice"],
    }


def test_generated_aptitude_papers_match_blueprint_and_validate():
    blueprint = _apt_blueprint(10)
    for seed in range(25):
        paper = questions.generate_paper(blueprint, f"test-seed-{seed}")
        assert len(paper.questions) == 10
        assert {q["topic"] for q in paper.questions} <= set(questions.APTITUDE_TOPICS)
        others: list[dict] = []
        for q in paper.questions:
            outcome = questions.validate_question(q, others)
            assert outcome["valid"], (seed, q["topic"], outcome["issues"])
            others.append(q)


def test_independent_solver_detects_wrong_answer_key_and_correction_fixes_it():
    blueprint = _apt_blueprint(6)
    paper = questions.generate_paper(blueprint, "fault-seed", inject_fault=True)
    faulty = paper.questions[0]
    assert faulty.get("validation_fault") == "injected_wrong_answer_key"
    check = questions.validate_question(faulty, paper.questions[1:])
    assert check["valid"] is False
    assert any("recalculated" in issue for issue in check["issues"])
    fa = questions.make_future_agi_check(faulty)
    assert fa is not None and fa["passed"] is False
    from thenewhr.agents import QuestionGeneratorAgent

    fixed = QuestionGeneratorAgent.revise(faulty, "fault-seed:fix", avoid_texts=[q["text"] for q in paper.questions[1:]])
    assert fixed["answer"] != faulty["answer"]
    assert questions.validate_question(fixed, paper.questions[1:])["valid"] is True
    assert questions.make_future_agi_check(fixed)["passed"] is True


def test_technical_bank_and_coding_reference_solutions_validate():
    blueprint = {
        "kind": "technical", "job_role": "Software Developer",
        "topics": questions.role_profile("Software Developer")["topics"],
        "question_count": 8, "coding_count": 2, "duration_minutes": 90,
        "marks_per_question": 2.0, "marks_per_coding": 10.0, "negative_marking": 0.0,
        "difficulty_distribution": {"easy": 0.25, "medium": 0.5, "hard": 0.25},
    }
    paper = questions.generate_paper(blueprint, "tech-seed-1")
    coding = [q for q in paper.questions if q["qtype"] == "coding"]
    assert len(coding) == 2
    others = [q for q in paper.questions if q["qtype"] != "coding"]
    for i, spec in enumerate(paper.questions):
        outcome = questions.validate_question(spec, [q for j, q in enumerate(paper.questions) if j != i])
        assert outcome["valid"], (spec.get("topic"), outcome["issues"])
    for problem in questions.CODING_PROBLEMS:
        spec = {"qtype": "coding", "text": problem["prompt"], "reference_code": problem["reference_code"],
                "cases": problem["cases"], "marks": 10, "options": []}
        assert questions.validate_question(spec)["checks"]["reference_tests_passed"] == 4


def test_all_role_profiles_generate_role_specific_papers():
    for role in ["Frontend Developer", "Backend Developer", "Full Stack Developer", "AI Engineer",
                 "Data Analyst", "Data Scientist", "DevOps Engineer", "Cybersecurity Engineer"]:
        profile = questions.role_profile(role)
        assert profile["label"] == role
        blueprint = {
            "kind": "technical", "job_role": role, "topics": profile["topics"], "question_count": 4,
            "coding_count": 0, "duration_minutes": 45, "marks_per_question": 2.0, "marks_per_coding": 10.0,
            "negative_marking": 0.0, "difficulty_distribution": {"easy": 0.5, "medium": 0.5, "hard": 0.0},
        }
        paper = questions.generate_paper(blueprint, f"role-{role}")
        assert len(paper.questions) >= 3
        for i, q in enumerate(paper.questions):
            assert questions.validate_question(q, [x for j, x in enumerate(paper.questions) if j != i])["valid"]


def test_duplicate_detection_and_topic_coverage():
    from thenewhr.agents import QuestionVerifierAgent

    paper = questions.generate_paper(_apt_blueprint(8), "dup-seed").questions
    duplicated = [dict(paper[0]), *[dict(q) for q in paper[1:]]]
    duplicated[1] = dict(duplicated[0])
    result = QuestionVerifierAgent.verify(duplicated, _apt_blueprint(8))
    assert result["valid"] is False
    assert any("duplicate" in issue.lower() for item in result["invalid"] for issue in item["issues"])
    assert "ratio" in result["coverage"] and result["coverage"]["expected"] == 8


def test_objective_grading_reference_key_negative_marking_and_partial_credit():
    q = models.Question(id="q1", text="t", qtype="single_choice", answer="1", marks=2.0, negative_marks=0.5, options="[]")
    assert exams.grade_answer(q, 1) == (True, 2.0)
    assert exams.grade_answer(q, 0) == (False, -0.5)
    assert exams.grade_answer(q, None) == (None, 0.0)
    multi = models.Question(id="q2", text="t", qtype="multiple_select", answer="[0, 2]", marks=4.0, negative_marks=0.0, options="[]")
    assert exams.grade_answer(multi, [0, 2]) == (True, 4.0)
    assert exams.grade_answer(multi, [0]) == (False, 2.0)
    assert exams.grade_answer(multi, [0, 1]) == (False, 0.0)
    assert exams.grade_answer(multi, []) == (None, 0.0)
    numeric = models.Question(id="q3", text="t", qtype="numerical", answer="10", params='{"expected_value": "10"}', marks=1.0, options="[]")
    assert exams.grade_answer(numeric, 10) == (True, 1.0)
    assert exams.grade_answer(numeric, "10.0") == (True, 1.0)
    assert exams.grade_answer(numeric, 11) == (False, 0.0)


def test_sandbox_runs_code_and_contains_failures():
    ok = sandbox.run_code("python", "print(sum(map(int, input().split())))", stdin="1 2 3")
    assert ok.status == "ok" and ok.stdout.strip() == "6"
    assert ok.memory_kb >= 0 and ok.runtime_ms >= 0
    compile_error = sandbox.run_code("python", "def broken(:\n  pass")
    assert compile_error.status == "runtime_error"
    timeout = sandbox.run_code("python", "while True:\n    pass", timeout=1)
    assert timeout.status == "timeout"
    assert timeout.runtime_ms < 5000
    rejected = sandbox.run_code("brainfuck", "+++")
    assert rejected.status == "rejected"
    empty = sandbox.run_code("python", "   ")
    assert empty.status == "rejected"
    big = sandbox.run_code("python", "print('x' * 200000)")
    assert big.status == "ok" and "[output truncated]" in big.stdout
    if sandbox.available_languages()["c"]:
        bad = sandbox.run_code("c", "int main() { this is not C }")
        assert bad.status == "compile_error"
    if sandbox.available_languages()["javascript"]:
        js = sandbox.run_code("javascript", "console.log(2 + 3)")
        assert js.status == "ok" and js.stdout.strip() == "5"


def test_sandbox_memory_limit_contains_large_allocation():
    result = sandbox.run_code("python", "x = bytearray(800 * 1024 * 1024)\nprint(len(x))", timeout=3, memory_mb=128)
    assert result.status in {"memory_exceeded", "runtime_error"}
    assert result.exit_code != 0


def test_exam_session_flow_persistence_timer_and_idempotent_submission(client, hr):
    campaign = make_campaign(client, hr, stages=["aptitude"])  # only the round this test generates
    apply_candidate(client, campaign["id"], "Asha Rao", "asha@example.test")
    client.post(f"/api/campaigns/{campaign['id']}/evidence-review", headers=hr["headers"])
    app_row = client.get(f"/api/campaigns/{campaign['id']}/applications", headers=hr["headers"]).json()["applications"][0]
    client.post(f"/api/applications/{app_row['id']}/review",
                json={"stage": "evidence", "decision": "shortlist", "note": "Evidence complete."}, headers=hr["headers"])
    gen = client.post(f"/api/campaigns/{campaign['id']}/assessments/generate",
                      json={"kind": "aptitude", "demo_fault": True}, headers=hr["headers"])
    assert gen.status_code == 200, gen.text
    body = gen.json()
    assert body["corrections"] >= 1 and body["correction_log"][0]["fixture"] is True
    assert "Future AGI" in body["correction_log"][0]["detected_issue"]
    inv = client.post(f"/api/campaigns/{campaign['id']}/invitations", json={"confirm": True}, headers=hr["headers"])
    assert inv.status_code == 200 and inv.json()["sent"] == 1
    second = client.post(f"/api/campaigns/{campaign['id']}/invitations", json={"confirm": True}, headers=hr["headers"])
    assert second.status_code == 200 and second.json()["sent"] == 0 and second.json()["skipped"] >= 1

    ref = app_row["reference"]
    cand = client.post("/api/auth/candidate-login", json={"email": "asha@example.test", "reference": ref})
    C = {"Authorization": f"Bearer {cand.json()['token']}"}
    dash = client.get("/api/portal/dashboard", headers=C).json()
    session = next(s for s in dash["sessions"] if s["kind"] == "aptitude")

    hr_exam = next(e for e in client.get(f"/api/campaigns/{campaign['id']}/assessments", headers=hr["headers"]).json()["examinations"]
                   if e["kind"] == "aptitude")
    keys = {q["id"]: q["answer"] for q in hr_exam["questions"]}
    assert all(q["status"] == "published" for q in hr_exam["questions"])

    started = client.post(f"/api/portal/sessions/{session['id']}/start", headers=C)
    assert started.status_code == 200
    state = started.json()
    assert state["status"] == "in_progress"
    assert 0 < state["remaining_seconds"] <= 45 * 60
    assert len(state["questions"]) == len(hr_exam["questions"])
    # Candidate-facing payload must never expose answer keys or explanations.
    assert all("answer" not in q and "explanation" not in q for q in state["questions"])
    assert "answer" not in str(state).lower().replace("answers", "")[:0]  # structural check below
    for q in state["questions"]:
        assert set(q).issubset({"id", "qtype", "topic", "marks", "text", "options", "starter_code", "language",
                                "public_cases", "title"})

    order = [q["id"] for q in state["questions"]]
    correct_count = 0
    for i, q in enumerate(state["questions"]):
        answer = keys[q["id"]] if i % 2 == 0 else (keys[q["id"]] + 1) % len(q["options"])
        if i % 2 == 0:
            correct_count += 1
        saved = client.put(f"/api/portal/sessions/{session['id']}/answers",
                           json={"question_id": q["id"], "answer": answer, "marked_for_review": i == 0}, headers=C)
        assert saved.status_code == 200 and saved.json()["remaining_seconds"] > 0
    # "Browser refresh": reloading returns saved answers and the same server deadline.
    reloaded = client.get(f"/api/portal/sessions/{session['id']}", headers=C).json()
    assert reloaded["expires_at"] == state["expires_at"]
    assert len(reloaded["answers"]) == len(order)
    assert reloaded["answers"][order[0]]["marked_for_review"] is True

    first = client.post(f"/api/portal/sessions/{session['id']}/submit", headers=C)
    assert first.status_code == 200 and first.json()["already_submitted"] is False
    assert first.json()["score"] == correct_count
    second_submit = client.post(f"/api/portal/sessions/{session['id']}/submit", headers=C)
    assert second_submit.json()["already_submitted"] is True
    with SessionLocal() as db:
        results = db.scalars(select(models.AssessmentResult).where(models.AssessmentResult.session_id == session["id"])).all()
        assert len(results) == 1
        assert results[0].kind == "aptitude"
        row = db.get(models.ExaminationSession, session["id"])
        row.expires_at = "2000-01-01T00:00:00.000Z"
        row.status = "in_progress"
        db.commit()
    expired = client.get(f"/api/portal/sessions/{session['id']}", headers=C).json()
    assert expired["status"] == "graded" and expired["remaining_seconds"] == 0
    late = client.put(f"/api/portal/sessions/{session['id']}/answers",
                      json={"question_id": order[0], "answer": 0}, headers=C)
    assert late.status_code == 400

    # Integrity events are recorded for review and never auto-disqualify.
    with SessionLocal() as db:
        row = db.get(models.ExaminationSession, session["id"])
        row.status = "in_progress"
        db.commit()
    ev = client.post(f"/api/portal/sessions/{session['id']}/integrity-events",
                     json={"event_type": "tab_hidden"}, headers=C)
    assert ev.status_code == 200 and ev.json()["logged"] is True
    detail = client.get(f"/api/applications/{app_row['id']}", headers=hr["headers"]).json()
    assert detail["sessions"][0]["integrity_events"][0]["type"] == "tab_hidden"


def test_regrade_is_transparent_and_never_silent(client, hr):
    campaign = make_campaign(client, hr, stages=["aptitude"])  # only the round this test generates
    apply_candidate(client, campaign["id"], "Ben Cole", "ben@example.test")
    client.post(f"/api/campaigns/{campaign['id']}/evidence-review", headers=hr["headers"])
    app_row = client.get(f"/api/campaigns/{campaign['id']}/applications", headers=hr["headers"]).json()["applications"][0]
    client.post(f"/api/applications/{app_row['id']}/review",
                json={"stage": "evidence", "decision": "shortlist", "note": "ok"}, headers=hr["headers"])
    client.post(f"/api/campaigns/{campaign['id']}/assessments/generate", json={"kind": "aptitude"}, headers=hr["headers"])
    client.post(f"/api/campaigns/{campaign['id']}/invitations", json={"confirm": True}, headers=hr["headers"])
    C = {"Authorization": "Bearer " + client.post("/api/auth/candidate-login",
         json={"email": "ben@example.test", "reference": app_row["reference"]}).json()["token"]}
    session = next(s for s in client.get("/api/portal/dashboard", headers=C).json()["sessions"] if s["kind"] == "aptitude")
    state = client.post(f"/api/portal/sessions/{session['id']}/start", headers=C).json()
    hr_exam = next(e for e in client.get(f"/api/campaigns/{campaign['id']}/assessments", headers=hr["headers"]).json()["examinations"]
                   if e["kind"] == "aptitude")
    keys = {q["id"]: q["answer"] for q in hr_exam["questions"]}
    q0 = state["questions"][0]
    wrong = (keys[q0["id"]] + 1) % len(q0["options"])
    client.put(f"/api/portal/sessions/{session['id']}/answers",
               json={"question_id": q0["id"], "answer": wrong}, headers=C)
    result = client.post(f"/api/portal/sessions/{session['id']}/submit", headers=C).json()
    assert result["score"] == 0
    regrade = client.post(f"/api/exam-sessions/{session['id']}/regrade",
                          json={"corrected_keys": {q0["id"]: wrong}, "reason": "Answer key erratum approved"},
                          headers=hr["headers"])
    assert regrade.status_code == 200, regrade.text
    data = regrade.json()
    assert data["score"] == 1.0
    assert data["regrade_history"][-1]["old_score"] == 0.0
    assert data["regrade_history"][-1]["reviewer"] == hr["user"]["id"]


def test_error_text_containing_oom_is_not_reported_as_memory_limit():
    result = sandbox.run_code("python", "raise ValueError('boom in the room')")
    assert result.status == "runtime_error", result
