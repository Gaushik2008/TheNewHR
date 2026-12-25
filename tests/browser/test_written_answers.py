"""Browser test: a written-answer question from HR's rubric to the confirmed candidate report.

Run with the app server already running (THENEWHR_BASE_URL, default 127.0.0.1:8099).
Setup that other suites already cover (campaign, application, shortlist) is done through the API.
"""
from __future__ import annotations

import sys
import uuid

from playwright.sync_api import expect, sync_playwright
from test_workflows import BASE, api, hr_login_browser, record, results, shot

QUESTION = "Why add a database index, and what does it cost?"
ANSWER = "An index speeds up lookups. Writes get slower because the index is maintained."


def main() -> int:
    tag = uuid.uuid4().hex[:6]
    email = f"written.{tag}@example.com"
    hr = api("POST", "/api/auth/login", json={"email": "hr@thenewhr.local", "password": "demo1234"})["token"]
    cid = api("POST", "/api/campaigns", token=hr, json={
        "source_text": f"Hire 1 database engineer {tag}. Conduct a 30-minute technical examination.",
        "required_skills": ["Python", "SQL"]})["id"]
    api("POST", f"/api/campaigns/{cid}/activate", token=hr)
    reference = api("POST", "/api/portal/applications", data={
        "campaign_id": cid, "name": "Written Candidate", "email": email,
        "resume_text": "Built a Python API.\nWrote SQL reports.\n"})["reference"]
    api("POST", f"/api/campaigns/{cid}/evidence-review", token=hr)
    app_id = api("GET", f"/api/campaigns/{cid}/applications", token=hr)["applications"][0]["id"]
    api("POST", f"/api/applications/{app_id}/review", token=hr, json={"stage": "evidence", "decision": "shortlist", "note": "ok"})

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        hr_page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        cand_page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()
        for page in (hr_page, cand_page):
            page.on("dialog", lambda d: d.accept())
        try:
            hr_login_browser(hr_page)
            hr_page.goto(f"{BASE}/#/hr/assessments")
            hr_page.get_by_label("Select campaign").select_option(cid)
            hr_page.get_by_label("Question", exact=True).fill(QUESTION)
            hr_page.get_by_label("Key point 1").fill("An index makes reads faster")
            hr_page.get_by_label("Words that show it (comma separated)").fill("faster, speeds up")
            hr_page.get_by_role("button", name="Add key point").click()
            hr_page.get_by_label("Key point 2").fill("Writes become slower")
            hr_page.get_by_label("Words that show it (comma separated)").nth(1).fill("slower")
            hr_page.get_by_role("button", name="Save question").click()
            expect(hr_page.get_by_text("added to every new technical paper")).to_be_visible(timeout=10000)
            record("W1. HR writes a question and its rubric", True)
        except Exception as e:
            shot(hr_page, "w1"); record("W1. HR writes a question and its rubric", False, str(e)[:300])

        try:
            hr_page.get_by_role("button", name="Generate technical paper").click()
            expect(hr_page.get_by_text("rubric, confirmed by a person")).to_be_visible(timeout=60000)
            record("W2. Question is published in the technical paper", True)
        except Exception as e:
            shot(hr_page, "w2"); record("W2. Question is published in the technical paper", False, str(e)[:300])

        try:
            stages = api("GET", f"/api/campaigns/{cid}", token=hr)["campaign"]["plan"].get("stages", [])
            if "aptitude" in stages:  # invitations need every planned paper
                api("POST", f"/api/campaigns/{cid}/assessments/generate", token=hr, json={"kind": "aptitude"})
            api("POST", f"/api/campaigns/{cid}/invitations", token=hr, json={"confirm": True})
            cand = api("POST", "/api/auth/candidate-login", json={"email": email, "reference": reference})["token"]
            cand_page.goto(f"{BASE}/#/login")
            cand_page.get_by_label("Email address used in your application").fill(email)
            cand_page.get_by_label("Application reference").fill(reference)
            cand_page.get_by_role("button", name="Open candidate portal").click()
            cand_page.locator("div.rounded.border", has_text="Technical Assessment").get_by_role(
                "button", name="Start assessment").click()
            cand_page.wait_for_url("**/portal/exam/**", timeout=10000)
            sid = cand_page.url.split("/portal/exam/")[-1].split("?")[0]
            order = [q["qtype"] for q in api("GET", f"/api/portal/sessions/{sid}", token=cand)["questions"]]
            position = order.index("subjective") + 1
            cand_page.locator(f"button[title^='Question {position} ']").click()
            expect(cand_page.get_by_text(QUESTION)).to_be_visible()
            assert "speeds up" not in cand_page.content()  # the rubric is not sent to the candidate
            cand_page.get_by_label("Your answer").fill(ANSWER)
            cand_page.locator(f"button[title^='Question {1 if position > 1 else 2} ']").click()  # leaving a question saves it
            cand_page.wait_for_timeout(1500)
            cand_page.get_by_role("button", name="Submit assessment").click()
            expect(cand_page.get_by_text("After your written answers are reviewed")).to_be_visible(timeout=15000)
            record("W3. Candidate answers and sees that review is pending", True)
        except Exception as e:
            shot(cand_page, "w3"); record("W3. Candidate answers and sees that review is pending", False, str(e)[:300])

        try:
            hr_page.reload()
            hr_page.get_by_label("Select campaign").select_option(cid)
            expect(hr_page.get_by_text("Written answers to confirm (1 waiting)")).to_be_visible(timeout=10000)
            expect(hr_page.get_by_text("“An index speeds up lookups.”")).to_be_visible()  # verbatim evidence
            marks = hr_page.get_by_label("Marks for Writes become slower")
            expect(marks).to_have_value("2")
            marks.fill("1")  # the reviewer may change a suggestion
            hr_page.get_by_role("button", name="Confirm marks").click()
            expect(hr_page.get_by_text("Written answers to confirm (0 waiting)")).to_be_visible(timeout=10000)
            record("W4. HR sees evidence and confirms the marks", True)
        except Exception as e:
            shot(hr_page, "w4"); record("W4. HR sees evidence and confirms the marks", False, str(e)[:300])

        try:
            hr_page.goto(f"{BASE}/#/hr/candidates/{app_id}")
            hr_page.get_by_role("tab", name="Assessments & marks").click()
            expect(hr_page.get_by_text("changed by the reviewer from 4")).to_be_visible(timeout=10000)
            expect(hr_page.get_by_text("3 / 4").first).to_be_visible()
            record("W5. Confirmed written answer appears in the candidate report", True)
        except Exception as e:
            shot(hr_page, "w5"); record("W5. Confirmed written answer appears in the candidate report", False, str(e)[:300])
        browser.close()

    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
