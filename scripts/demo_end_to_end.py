#!/usr/bin/env python3
"""End-to-end demonstration of TheNewHR through the real HTTP API.

Creates a campaign from a natural-language objective, submits 20 synthetic
applications, runs the evidence review, shortlists candidates, generates and
validates assessments (including the labelled self-correction fixture),
creates group discussions, sends invitations, has synthetic candidates take
the examinations, submit code and join the text discussion room, compiles
reports, records human decisions, finalizes outcomes and processes replies.

Everything printed is read back from the API. Nothing is fabricated.
All people, emails and resumes are synthetic (example.test).

Usage:
    PYTHONPATH=. python3 scripts/demo_end_to_end.py [--base-url http://127.0.0.1:8080]
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys

import httpx

from thenewhr import questions

HR_EMAIL = os.getenv("THENEWHR_DEMO_LOGIN_EMAIL", "hr@thenewhr.local")
HR_PASSWORD = os.getenv("THENEWHR_DEMO_LOGIN_PASSWORD", "demo1234")

OBJECTIVE = (
    "Launch a recruitment campaign for 2 software developers. Collect applications until January 10, 2027. "
    "Conduct a 45-minute aptitude test, a 20-minute group discussion and a 90-minute technical examination."
)

NAMES = [
    "Asha Rao", "Ben Cole", "Chen Li", "Diya Nair", "Eli Park", "Farah Khan", "Gaurav Sen", "Hana Sato",
    "Ivan Petrov", "Jia Wei", "Kiran Das", "Liam Doyle", "Maya Iyer", "Noah Kim", "Omar Ali", "Priya Menon",
    "Quinn Reed", "Rosa Diaz", "Sami Hassan", "Tara Bose",
]

SKILL_LINES = [
    ("Built a Python API for order tracking.", "python"),
    ("Wrote SQL queries for weekly sales reports.", "sql"),
    ("Deployed services with Docker images.", "docker"),
    ("Built Java services with Spring Boot.", "java"),
    ("Developed a Python data pipeline for invoices.", "python"),
    ("Built JavaScript widgets for dashboards.", "js"),
    ("Wrote SQL reports for finance teams.", "sql"),
    ("Used Docker for local test environments.", "docker"),
    ("Built REST services in Java with Maven.", "java"),
    ("Developed Python scripts for data cleanup.", "python"),
]

TECH_SKILLS = ["python", "sql", "docker", "java"]


def synthetic_resume(index: int, rng: random.Random, run_tag: str = ""):
    """Build a deterministic synthetic resume with realistic gaps."""
    name = NAMES[index]
    institution = "Example University" if index % 3 else "Example Institute of Technology"
    lines = [name, institution]
    if index % 4 == 0:
        # Strong profile: all four required skills.
        lines += ["Built a Python API for order tracking.", "Wrote SQL queries for weekly sales reports.",
                  "Deployed services with Docker images.", "Built Java services with Spring Boot."]
    elif index % 4 == 1:
        lines += ["Built a Python API for order tracking.", "Wrote SQL queries for weekly sales reports.",
                  "Deployed services with Docker images."]
    elif index % 4 == 2:
        lines += ["Built a Python API for order tracking.", "Developed a Python data pipeline for invoices.",
                  "Built JavaScript widgets for dashboards."]
    else:
        pick = rng.sample(SKILL_LINES, k=4)
        lines += [line for line, _ in pick]
    if index == 3:
        lines.append("No SQL experience.")
    if index == 7:
        lines.append("Built JavaScript widgets. Familiar with Java services mentioned in coursework only.")
    if index in {0, 4, 8, 12, 16}:
        lines.append(f"https://github.com/fixture-demo-{index}")
    suffix = f".{run_tag}" if run_tag else ""
    return name, f"candidate{index + 1:02d}{suffix}@example.test", "\n".join(lines)


class Api:
    def __init__(self, base_url: str):
        self.client = httpx.Client(base_url=base_url, timeout=120.0)

    def request(self, method: str, path: str, token: str | None = None, *, expect_error: bool = False, **kwargs):
        headers = kwargs.pop("headers", {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        res = self.client.request(method, f"/api{path}", headers=headers, **kwargs)
        if expect_error:
            return res
        if res.status_code >= 400:
            raise RuntimeError(f"{method} {path} failed ({res.status_code}): {res.text[:500]}")
        return res.json()


WRITTEN_QUESTION = "Why add a database index, and what does it cost?"
WRITTEN_RUBRIC = {"criteria": [
    {"id": "reads", "description": "An index makes reads faster", "max_points": 2, "key_points": [
        {"id": "kp1", "text": "An index makes lookups and reads faster", "keywords": ["faster", "speeds up"]}]},
    {"id": "writes", "description": "Writes become slower", "max_points": 2, "key_points": [
        {"id": "kp2", "text": "Writes become slower because the index must be updated", "keywords": ["slower", "slows"]}]},
]}
WRITTEN_GOOD = "An index speeds up lookups on the indexed column. Writes get slower because the index is updated on every insert."
WRITTEN_WRONG = "An index does not make reads faster. It only uses memory."


def solve_exam(api: Api, hr: dict, cid: str, session: dict, cand: dict, *, complete: bool = True, correct: bool = True):
    """Start and finish an examination. Returns the submission response."""
    state = api.request("POST", f"/portal/sessions/{session['id']}/start", cand)
    hr_token = hr["Authorization"].split(" ", 1)[1]
    exam_rows = api.request("GET", f"/campaigns/{cid}/assessments", hr_token)["examinations"]
    exam = sorted([e for e in exam_rows if e["kind"] == state["kind"]], key=lambda e: e["published_at"])[-1]
    keys = {q["id"]: q["answer"] for q in exam["questions"] if q["qtype"] != "coding"}
    rng = random.Random(session["id"])
    for q in state["questions"]:
        if q["qtype"] == "coding":
            if not complete:
                continue
            problem = next((p for p in questions.CODING_PROBLEMS if p["text"] == q.get("title")), None)
            if complete and correct and problem:
                code = problem["reference_code"]
            else:
                code = "import sys\nprint(0)\n"
            res = api.request("POST", f"/portal/sessions/{session['id']}/code/submit", cand,
                              json={"question_id": q["id"], "language": q["language"] or "python", "code": code})
            state.setdefault("_coding", []).append(res)
            continue
        key = keys[q["id"]]
        if q["qtype"] == "subjective":  # written answer: full, or one that states the opposite (flagged for HR)
            answer = None if not complete else (WRITTEN_GOOD if correct else WRITTEN_WRONG)
        elif not complete:
            answer = None
        elif correct:
            answer = key
        else:
            # A plausible wrong answer for multiple choice; empty string for numerical.
            if q["qtype"] == "single_choice":
                wrong = [o["id"] for o in q["options"] if o["id"] != key]
                answer = wrong[0] if wrong else key
            elif q["qtype"] == "multiple_select":
                answer = [o["id"] for o in q["options"]][:1]
            else:
                answer = 0
        api.request("PUT", f"/portal/sessions/{session['id']}/answers", cand,
                    json={"question_id": q["id"], "answer": answer})
    submitted = api.request("POST", f"/portal/sessions/{session['id']}/submit", cand)
    return submitted


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument("--candidates", type=int, default=20)
    args = parser.parse_args()
    api = Api(args.base_url)
    rng = random.Random(42)

    if api.request("GET", "/live").get("mode") == "public_demo":  # no password exists there
        login = api.request("POST", "/auth/demo-login")
    else:
        login = api.request("POST", "/auth/login", json={"email": HR_EMAIL, "password": HR_PASSWORD})
    hr = {"Authorization": f"Bearer {login['token']}"}
    health = api.request("GET", "/health", login["token"])
    print(f"Server: {health['status']} v{health['version']} · email={health['email_mode']} · Future AGI local SDK={health['future_agi']['local_evaluation_sdk']}")

    token = hr["Authorization"].split(" ", 1)[1]

    parsed = api.request("POST", "/campaigns/parse", token, json={"text": OBJECTIVE})
    assert parsed["valid"], parsed["errors"]
    plan = parsed["plan"]
    print(f"Supervisor plan: {plan['job_title']} · {plan['openings']} openings · deadline {plan['application_deadline']} · stages {plan['stages']}")

    campaign = api.request("POST", "/campaigns", token, json={
        "name": f"{plan['job_title']} hiring campaign (demo)",
        "company_name": "Demo Company (synthetic)",
        "job_title": plan["job_title"],
        "description": OBJECTIVE,
        "openings": plan["openings"],
        "application_deadline": plan["application_deadline"],
        "required_skills": ["Python", "SQL", "Docker", "Java"],
        "preferred_skills": ["JavaScript"],
        "stages": plan["stages"],
        "config": {**plan["config"], "recruiter": {"name": "Recruitment Team", "email": "recruiter@thenewhr.local"}},
        "source_text": OBJECTIVE,
    })
    cid = campaign["id"]
    api.request("POST", f"/campaigns/{cid}/activate", token)
    print(f"Campaign created and activated: {cid}")

    # 1. Intake: submit 20 synthetic applications through the public candidate endpoint.
    run_tag = cid.rsplit("_", 1)[-1][-6:].lower()
    refs = {}
    for i in range(args.candidates):
        name, email, resume = synthetic_resume(i, rng, run_tag)
        out = api.request("POST", "/portal/applications", data={
            "campaign_id": cid, "name": name, "email": email, "resume_text": resume,
            "institution": "Example University",
            "accommodations": "Extra 15 minutes for assessments" if i == 0 else "",
            "github_handle": f"fixture-demo-{i}" if i in {0, 4, 8, 12, 16} else "",
        })
        refs[out["reference"]] = {"name": name, "email": email, "application_id": out["application_id"]}
    print(f"Applications submitted: {len(refs)} (synthetic, example.test)")

    # 2. Evidence review with ProofScreen + SkillVerify.
    ev = api.request("POST", f"/campaigns/{cid}/evidence-review", token)
    print(f"Evidence review: {ev['processed']} application(s) processed")
    apps = api.request("GET", f"/campaigns/{cid}/applications", token)["applications"]
    by_id = {a["id"]: a for a in apps}
    status_totals: dict[str, int] = {}
    for a in ev["applications"]:
        for k, v in a["coverage"].items():
            status_totals[k] = status_totals.get(k, 0) + (v if isinstance(v, int) else 0)
    print(f"  coverage totals across applications: { {k: v for k, v in sorted(status_totals.items()) if k != 'total'} }")
    public_counts: dict[str, int] = {}
    for a in ev["applications"]:
        public_counts[a["public_status"]] = public_counts.get(a["public_status"], 0) + 1
    print(f"  SkillVerify public statuses: {public_counts}")

    # 3. HR shortlist: top 6 by evidence coverage (for the demo only; the platform does not rank).
    ordered = sorted(apps, key=lambda a: (-a["coverage"]["covered"], a["reference"]))
    shortlisted = ordered[:6]
    for a in shortlisted:
        api.request("POST", f"/applications/{a['id']}/review", token, json={
            "stage": "evidence", "decision": "shortlist",
            "note": "Demo HR shortlist: required evidence reviewed for this synthetic profile.",
        })
    for a in ordered[6:]:
        api.request("POST", f"/applications/{a['id']}/review", token, json={
            "stage": "evidence", "decision": "not_shortlisted",
            "note": "Demo HR decision: insufficient verified evidence for one or more required skills.",
        })
    print(f"HR shortlist decisions: {len(shortlisted)} shortlisted, {len(ordered) - len(shortlisted)} not shortlisted")

    # 4. Assessments: labelled self-correction fixture on aptitude; clean technical paper.
    apt = api.request("POST", f"/campaigns/{cid}/assessments/generate", token, json={"kind": "aptitude", "demo_fault": True})
    print(f"Aptitude paper published: corrections={apt['corrections']} fault_fixture={apt['fault_fixture']}")
    if apt.get("correction_log"):
        entry = apt["correction_log"][0]
        print(f"  detected: {entry['detected_issue']}")
        print(f"  key change: {entry['original_answer_key']!r} -> {entry['corrected_answer_key']!r}")
    written = api.request("POST", f"/campaigns/{cid}/assessments/free-text-questions", token, json={
        "kind": "technical", "text": WRITTEN_QUESTION, "rubric": WRITTEN_RUBRIC})
    print(f"Written-answer question added by HR with a rubric: {written['marks']} marks")
    tech = api.request("POST", f"/campaigns/{cid}/assessments/generate", token, json={"kind": "technical"})
    print(f"Technical paper published: exam={tech['exam_id']}")

    # 5. Apply accommodation for candidate 1 (Asha Rao), GD groups and invitations.
    asha = shortlisted[0]
    accommodation = api.request("POST", f"/applications/{asha['id']}/accommodation", token, json={"extra_minutes": 15})
    print(f"Accommodation applied for {refs[asha['reference']]['name']}: +{accommodation['extra_minutes']} minutes")

    gd = api.request("POST", f"/campaigns/{cid}/gd-groups", token, json={})
    print(f"Group discussion groups: {len(gd['groups'])} · invitations from GD: {gd['invitations_sent']}")
    inv = api.request("POST", f"/campaigns/{cid}/invitations", token, json={"confirm": True})
    print(f"Assessment invitations: sent={inv['sent']} skipped={inv['skipped']}")

    # 6. Candidates take assessments. Candidate 1: all correct; candidate 2: all correct;
    #    candidate 3: mixed; candidate 4: no answers; candidate 5 & 6: partial (aptitude only).
    candidate_tokens = {}
    for idx, a in enumerate(shortlisted):
        info = refs[a["reference"]]
        login = api.request("POST", "/auth/candidate-login", json={"email": info["email"], "reference": a["reference"]})
        candidate_tokens[a["id"]] = login["token"]
    score_lines = []
    campaign_app_ids = {a["id"] for a in shortlisted}
    for idx, a in enumerate(shortlisted):
        cand = candidate_tokens[a["id"]]
        dash = api.request("GET", "/portal/dashboard", cand)
        for s in dash["sessions"]:
            if s["application_id"] not in campaign_app_ids:
                continue  # ignore sessions from any earlier campaign for the same person
            if idx >= 4:
                continue  # candidates 5 and 6 do not take assessments in this demo
            result = solve_exam(api, hr, cid, s, cand, complete=idx < 2 or (idx == 2 and s["kind"] == "aptitude"),
                                correct=idx != 2)
            score_lines.append((refs[a["reference"]]["name"], s["kind"],
                                "awaiting review of the written answer" if result.get("review_pending") else result["score"],
                                result["max_score"]))
    for name, kind, score, max_score in score_lines:
        print(f"  {name} · {kind}: {score}/{max_score}")

    # 7. Group discussion text room.
    messages = [
        "A modular monolith is easier for a small team. For example, we shipped one deployable and tested it faster.",
        "I agree with the monolith for now, but we should keep service boundaries clear so we can split later.",
        "We used Docker Compose in a small team and it kept onboarding simple while separating the database.",
        "Testing is the key trade-off: one deployable makes integration tests simpler than many services.",
    ]
    posted = 0
    for idx, a in enumerate(shortlisted[:4]):
        cand = candidate_tokens[a["id"]]
        dash = api.request("GET", "/portal/dashboard", cand)
        g = dash["discussion_groups"][0]
        api.request("POST", f"/portal/gd/{g['id']}/join", cand)
        api.request("POST", f"/portal/gd/{g['id']}/messages", cand, json={"text": messages[idx]})
        posted += 1
    groups = api.request("GET", f"/campaigns/{cid}/gd-groups", token)["groups"]
    for g in groups:
        ended = api.request("POST", f"/portal/gd/{g['id']}/end", token)
        summary = ended["summary"]
        print(f"Group discussion {g['name']} ended: {summary.get('total_contributions')} contribution(s) · without contribution: {summary.get('participants_without_contribution')}")
    print(f"GD messages posted by candidates: {posted}; sessions: {len(groups)}")

    # 7b. HR reads the suggested written-answer marks with their evidence and confirms them.
    pending = api.request("GET", f"/campaigns/{cid}/free-text-reviews", token)["reviews"]
    for r in pending:
        item = r["items"][0]
        quotes = [kp["evidence"] for c in item["evaluation"]["criteria"] for kp in c["key_points"] if kp["covered"]]
        done = api.request("POST", f"/exam-sessions/{r['session_id']}/free-text/confirm", token, json={
            "confirm": True, "note": "Demo HR: read the answer and the quoted sentences.",
            "scores": {item["question_id"]: {c["id"]: c["points"] for c in item["evaluation"]["criteria"]}}})
        print(f"  Written answer {r['candidate']}: suggested {item['awarded']}/{item['marks']} "
              f"flags={item['evaluation']['flags']} quoted={len(quotes)} -> confirmed, result {done['score']}/{done['max_score']}")
    print(f"Written answers confirmed by HR: {len(pending)}")

    # 8. Compile reports and open final review.
    review = api.request("POST", f"/campaigns/{cid}/final-review", token)
    print(f"Assessment reports compiled: {len(review['reports'])}")
    for r in review["reports"][:3]:
        comps = ", ".join(f"{c['kind']}={c['status']}" for c in r["components"])
        print(f"  {r['candidate_name']}: objective_total={r['objective_total']} · {comps} · missing={r['missing_assessments']}")

    # 9. Human final decisions: select 2 (openings), close the other shortlisted candidates.
    selected = shortlisted[:2]
    for a in selected:
        api.request("POST", f"/applications/{a['id']}/review", token, json={
            "stage": "final", "decision": "selected", "confirm": True,
            "note": "Demo HR final decision: strong verified evidence, complete assessments and clear communication.",
        })
    for a in shortlisted[2:]:
        api.request("POST", f"/applications/{a['id']}/review", token, json={
            "stage": "final", "decision": "not_selected", "confirm": True,
            "note": "Demo HR final decision: assessment evidence was weaker than the selected candidates for this opening count.",
        })
    final = api.request("POST", f"/campaigns/{cid}/finalize", token, json={"confirm": True})
    print(f"Finalized: sent={final['sent']} skipped={final['skipped']} openings={final['openings']}")

    # 10. Candidate replies: acceptance from candidate 1, a question from candidate 2,
    #     and a query from a candidate who was not selected.
    msgs = api.request("GET", f"/campaigns/{cid}/communications", token)["messages"]
    asha_info = refs[selected[0]["reference"]]
    sel_msg = next(m for m in msgs if m["kind"] == "selection" and m["to_email"] == asha_info["email"])
    reply = api.request("POST", f"/campaigns/{cid}/emails/simulate-inbound", token, json={
        "from_email": asha_info["email"], "subject": "Re: Your offer", "body": "I gladly accept the offer. Thank you!",
        "in_reply_to": sel_msg["provider_message_id"], "provider_message_id": f"<demo-accept-{cid[:8]}@example.test>",
    })
    print(f"Reply from candidate 1: category={reply['category']} ambiguous={reply['ambiguous']} label={reply['label']}")
    # The reading is a suggestion. The offer becomes "accepted" only when HR, having read the message, records it.
    before = api.request("GET", f"/campaigns/{cid}", token)["openings"]["accepted_offers"]
    recorded = api.request("POST", f"/notifications/{reply['notification_id']}/confirm-offer-response", token,
                           json={"status": "accepted", "message_read": True})
    after = api.request("GET", f"/campaigns/{cid}", token)["openings"]["accepted_offers"]
    print(f"Offer response: suggested={reply.get('offer_status_suggested')} accepted offers before HR confirmed={before}, "
          f"after={after} (recorded by HR: {recorded['offer_status']})")
    second_info = refs[selected[1]["reference"]]
    reply2 = api.request("POST", f"/campaigns/{cid}/emails/simulate-inbound", token, json={
        "from_email": second_info["email"], "subject": "Re: Next steps",
        "body": "When do I start? What is my joining date and can you share the salary range?",
        "provider_message_id": f"<demo-query-{cid[:8]}@example.test>",
    })
    print(f"Reply from candidate 2: category={reply2['category']} ambiguous={reply2['ambiguous']}")
    not_sel = next((a for a in shortlisted[2:] if a["id"] in candidate_tokens), shortlisted[2])
    ns_info = refs[not_sel["reference"]]
    reply3 = api.request("POST", f"/campaigns/{cid}/emails/simulate-inbound", token, json={
        "from_email": ns_info["email"], "subject": "Clarification",
        "body": "Could you explain why my application was not selected? I would like more details about the feedback.",
        "provider_message_id": f"<demo-clarify-{cid[:8]}@example.test>",
    })
    print(f"Reply from not-selected candidate: category={reply3['category']} ambiguous={reply3['ambiguous']}")

    # 11. Read back overview, communications, and agent operations.
    detail = api.request("GET", f"/campaigns/{cid}", token)
    comms = api.request("GET", f"/campaigns/{cid}/communications", token)
    ops = api.request("GET", f"/campaigns/{cid}/agent-operations", token)
    evals = ops["evaluations"]
    passed = sum(1 for e in evals if e["passed"])
    failed = sum(1 for e in evals if not e["passed"])
    local_evals = sum(1 for e in evals if e["mode"] == "local")
    print("\n=== Summary (read back from the API) ===")
    print(f"Openings: {json.dumps(detail['openings'])}")
    print(f"Campaign state: {detail['campaign']['state']}")
    print(f"Messages: {len(comms['messages'])} total · {len([m for m in comms['messages'] if m['direction'] == 'outbound'])} outbound · {len([m for m in comms['messages'] if m['direction'] == 'inbound'])} inbound")
    print(f"HR notifications: {len(comms['notifications'])}")
    print(f"Agent runs: {len(ops['runs'])} · agents registered: {len(ops['agents'])}")
    print(f"Agent tasks: {sum(len(r['tasks']) for r in ops['runs'])} · tool calls: {sum(len(t['tool_calls']) for r in ops['runs'] for t in r['tasks'])}")
    print(f"Evaluations: {len(evals)} total · mode local={local_evals} · passed={passed} · failed={failed}")
    triggers = sorted({r["trigger"] for r in ops["runs"]})
    print(f"Run triggers: {', '.join(triggers)}")

    # 12. Complete the campaign.
    done = api.request("POST", f"/campaigns/{cid}/complete", token)
    print(f"Campaign completed: state={done['state']}")
    print(f"HR demo URL: {args.base_url}/#/hr/campaigns/{cid}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
