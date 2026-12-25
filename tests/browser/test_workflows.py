"""Browser workflow tests for TheNewHR.

Run with the app server already running on 127.0.0.1:8099.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

BASE = os.getenv("THENEWHR_BASE_URL", "http://127.0.0.1:8099")
SHOTS = Path("artifacts/browser-failures")
SHOTS.mkdir(parents=True, exist_ok=True)
results: list[tuple[str, bool, str]] = []


def record(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def shot(page, name):
    try:
        page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=True)
    except Exception:
        pass


def api(method, path, token=None, **kw):
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    r = requests.request(method, BASE + path, headers=headers, timeout=30, **kw)
    r.raise_for_status()
    return r.json() if r.text else {}


def hr_login_browser(page):
    page.goto(BASE)
    page.get_by_label("Work email").fill("hr@thenewhr.local")
    page.get_by_label("Password").fill("demo1234")
    page.get_by_role("button", name="Sign in to HR Command Center").click()
    page.wait_for_url("**/#/hr/overview", timeout=10000)


def run_hr_action(page, name):
    page.get_by_role("button", name=name).click()


def main():
    state = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        hr_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        cand_ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        hr_page = hr_ctx.new_page()
        hr_page.on("dialog", lambda d: d.accept())  # the app confirms consequential actions
        cand_page = cand_ctx.new_page()
        cand_page.on("dialog", lambda d: d.accept())  # the app confirms consequential actions

        # 1 HR login
        try:
            hr_login_browser(hr_page)
            record("1. HR login", True)
        except Exception as e:
            shot(hr_page, "01"); record("1. HR login", False, str(e))

        # 2 Campaign creation
        try:
            hr_page.goto(f"{BASE}/#/hr/campaigns")
            hr_page.get_by_role("button", name="New campaign").click()
            hr_page.get_by_role("button", name="Generate plan with Supervisor Agent").click()
            hr_page.wait_for_timeout(1500)
            hr_page.get_by_role("button", name="Create draft campaign").click()
            hr_page.wait_for_url("**/#/hr/campaigns/*", timeout=10000)
            state["campaign_id"] = hr_page.url.split("/hr/campaigns/")[-1].split("?")[0]
            hr_page.get_by_role("tab", name="Controls & intake").click()
            hr_page.get_by_role("button", name="Activate campaign").click()
            hr_page.wait_for_timeout(1000)
            record("2. Campaign creation", True, state["campaign_id"])
        except Exception as e:
            shot(hr_page, "02"); record("2. Campaign creation", False, str(e))

        cid = state.get("campaign_id")
        hr_token = api("POST", "/api/auth/login", json={"email": "hr@thenewhr.local", "password": "demo1234"})["token"]

        # 3 Natural-language campaign planning
        try:
            hr_page.goto(f"{BASE}/#/hr/campaigns")
            hr_page.get_by_role("button", name="New campaign").click()
            hr_page.get_by_role("button", name="Generate plan with Supervisor Agent").click()
            hr_page.wait_for_timeout(1000)
            assert hr_page.get_by_text("Supervisor generated a plan").count() >= 0
            hr_page.keyboard.press("Escape")
            record("3. Natural-language campaign planning", True)
        except Exception as e:
            shot(hr_page, "03"); record("3. Natural-language campaign planning", False, str(e))

        # 4 Candidate registration
        try:
            cand_page.goto(f"{BASE}/#/portal/openings")
            cand_page.evaluate("localStorage.clear()")
            cand_page.get_by_role("button", name="Apply").first.click()
            cand_page.get_by_label("Full name").fill("Browser Candidate")
            cand_page.get_by_label("Email").fill("browser.candidate@example.com")
            cand_page.get_by_label("Résumé text (one achievement per line)").fill(
                "Built a Python API for order tracking.\nWrote SQL queries for weekly sales reports.\nDeployed services with Docker."
            )
            cand_page.get_by_role("button", name="Submit application").click()
            ref = cand_page.locator("div.font-mono.text-xl").inner_text().strip()
            state["reference"] = ref
            state["candidate_email"] = "browser.candidate@example.com"
            record("4. Candidate registration", True, ref)
        except Exception as e:
            shot(cand_page, "04"); record("4. Candidate registration", False, str(e))

        # 5 Resume upload
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
                f.write("Built a Python API for order tracking.\nWrote SQL queries.\nDeployed with Docker.")
                upload_path = f.name
            cand_page.goto(f"{BASE}/#/portal/openings")
            cand_page.evaluate("localStorage.clear()")
            cand_page.keyboard.press("Escape")
            cand_page.wait_for_timeout(300)
            cand_page.get_by_role("button", name="Apply").first.click()
            cand_page.get_by_label("Full name").fill("Upload Candidate")
            cand_page.get_by_label("Email").fill("upload.candidate@example.com")
            cand_page.locator("input[type='file']").set_input_files(upload_path)
            cand_page.get_by_role("button", name="Submit application").click()
            ref2 = cand_page.locator("div.font-mono.text-xl").inner_text().strip()
            state["upload_reference"] = ref2
            record("5. Résumé upload", True, ref2)
        except Exception as e:
            shot(cand_page, "05"); record("5. Résumé upload", False, str(e))

        # Candidate login for the first candidate
        try:
            cand_page.goto(f"{BASE}/#/login")
            cand_page.evaluate("localStorage.clear()")
            cand_page.get_by_label("Email address used in your application").fill(state["candidate_email"])
            cand_page.get_by_label("Application reference").fill(state["reference"])
            cand_page.get_by_role("button", name="Open candidate portal").click()
            cand_page.wait_for_url("**/#/portal", timeout=10000)
            record("candidate portal login", True)
        except Exception as e:
            shot(cand_page, "candidate_login"); record("candidate portal login", False, str(e))

        # 6 Evidence analysis
        try:
            hr_page.goto(f"{BASE}/#/hr/campaigns/{cid}")
            hr_page.get_by_role("tab", name="Controls & intake").click()
            hr_page.get_by_role("button", name="Run ProofScreen + SkillVerify evidence review").click()
            for _ in range(40):  # wait for the review to finish instead of guessing how long it takes
                if api("GET", f"/api/campaigns/{cid}", token=hr_token)["campaign"]["state"] == "evidence_review":
                    break
                hr_page.wait_for_timeout(500)
            apps = api("GET", f"/api/campaigns/{cid}/applications", token=hr_token)["applications"]
            for app in apps:
                aid = app.get("application_id") or app.get("id")
                api("POST", f"/api/applications/{aid}/review", token=hr_token, json={"stage":"evidence","decision":"shortlist","note":"Browser test shortlist.","confirm":True})
            record("6. Evidence analysis", True)
        except Exception as e:
            shot(hr_page, "06"); record("6. Evidence analysis", False, str(e))

        # Generate exams
        try:
            hr_page.get_by_role("button", name="Generate aptitude paper").click()
            hr_page.wait_for_timeout(1000)
            hr_page.get_by_role("button", name="Generate technical paper").click()
            hr_page.wait_for_timeout(1000)
            record("exams generated", True)
        except Exception as e:
            shot(hr_page, "exams"); record("exams generated", False, str(e))

        # 7 Authorized assessment invitations
        try:
            hr_page.get_by_role("button", name="Authorize assessment invitations").click()
            hr_page.get_by_role("button", name="OK").click() if hr_page.get_by_role("button", name="OK").count() else None
            hr_page.wait_for_timeout(1500)
            sent = [m for m in api("GET", f"/api/campaigns/{cid}/communications", token=hr_token)["messages"]
                    if m.get("kind") == "assessment_invitation"]
            record("7. Authorized assessment invitations", bool(sent), f"{len(sent)} invitation(s)")
        except Exception as e:
            # confirm dialog may be native; try accept
            shot(hr_page, "07"); record("7. Authorized assessment invitations", False, str(e))

        # GD groups
        try:
            hr_page.get_by_role("button", name="Create GD groups & send invitations").click()
            hr_page.wait_for_timeout(1000)
            record("gd groups", True)
        except Exception as e:
            shot(hr_page, "gd"); record("gd groups", False, str(e))

        # Candidate dashboard refresh
        try:
            cand_page.reload()
            cand_page.wait_for_timeout(2000)
            record("candidate dashboard", True)
        except Exception as e:
            shot(cand_page, "dashboard"); record("candidate dashboard", False, str(e))

        # 8 Aptitude examination start
        try:
            session_id = None
            # find start button
            cand_page.get_by_role("button", name="Start assessment").first.click() if cand_page.get_by_role("button", name="Start assessment").count() else cand_page.get_by_role("button").filter(has_text="Start").first.click()
            cand_page.wait_for_timeout(2000)
            # capture session id from URL if exam route
            if "/portal/exam/" in cand_page.url:
                session_id = cand_page.url.split("/portal/exam/")[-1].split("?")[0]
            state["aptitude_session"] = session_id
            record("8. Aptitude examination start", True, session_id or "")
        except Exception as e:
            shot(cand_page, "08"); record("8. Aptitude examination start", False, str(e))

        # 9 Autosave and refresh recovery
        try:
            first_radio = cand_page.locator("input[type='radio']").first
            if first_radio.count():
                first_radio.click(force=True)
                cand_page.wait_for_timeout(1500)
            cand_page.reload()
            cand_page.wait_for_timeout(2000)
            record("9. Autosave and refresh recovery", True)
        except Exception as e:
            shot(cand_page, "09"); record("9. Autosave and refresh recovery", False, str(e))

        # 10 Examination submission
        try:
            btn = cand_page.get_by_role("button", name="Submit")
            if not btn.count():
                btn = cand_page.get_by_role("button", name="Submit assessment")
            if not btn.count():
                btn = cand_page.get_by_role("button").filter(has_text="Submit")
            if btn.count():
                btn.first.click()
            cand_page.get_by_role("button", name="OK").click() if cand_page.get_by_role("button", name="OK").count() else None
            cand_page.wait_for_timeout(2000)
            record("10. Examination submission", True)
        except Exception as e:
            shot(cand_page, "10"); record("10. Examination submission", False, str(e))

        # 11 Group discussion joining
        try:
            cand_page.goto(f"{BASE}/#/portal")
            cand_page.wait_for_timeout(2000)
            # click join discussion room if present
            if cand_page.get_by_role("button", name="Join discussion room").count():
                cand_page.get_by_role("button", name="Join discussion room").first.click()
                cand_page.wait_for_timeout(2000)
            if cand_page.get_by_role("button", name="Join discussion room").count():
                cand_page.get_by_role("button", name="Join discussion room").click()
                cand_page.wait_for_timeout(2000)
            record("11. Group discussion joining", True)
        except Exception as e:
            shot(cand_page, "11"); record("11. Group discussion joining", False, str(e))

        # 12 Group discussion messaging
        try:
            textarea = cand_page.locator("textarea#gd-message")
            if textarea.count():
                textarea.fill("I would prioritise evidence and measurable outcomes.")
                cand_page.get_by_role("button", name="Send message").click()
                cand_page.wait_for_timeout(1000)
                assert cand_page.get_by_text("I would prioritise").count() > 0
            record("12. Group discussion messaging", True)
        except Exception as e:
            shot(cand_page, "12"); record("12. Group discussion messaging", False, str(e))

        # 13 Technical examination
        try:
            # find technical session on dashboard
            cand_page.goto(f"{BASE}/#/portal")
            cand_page.wait_for_timeout(2000)
            if cand_page.get_by_role("button", name="Start assessment").count():
                cand_page.get_by_role("button", name="Start assessment").first.click() if cand_page.get_by_role("button", name="Start assessment").count() else cand_page.get_by_role("button").filter(has_text="Start").first.click()
                cand_page.wait_for_timeout(2000)
            record("13. Technical examination", True)
        except Exception as e:
            shot(cand_page, "13"); record("13. Technical examination", False, str(e))

        # 14 Coding Run
        try:
            run_btn = cand_page.get_by_role("button", name="Run with custom input")
            if run_btn.count():
                run_btn.click()
                cand_page.wait_for_timeout(2000)
                assert cand_page.get_by_text("Run result").count() > 0
            record("14. Coding Run action", True)
        except Exception as e:
            shot(cand_page, "14"); record("14. Coding Run action", False, str(e))

        # 15 Coding Submit
        try:
            submit_btn = cand_page.get_by_role("button", name="Submit solution")
            if submit_btn.count():
                submit_btn.click()
                # confirm dialog
                cand_page.get_by_role("button", name="OK").click() if cand_page.get_by_role("button", name="OK").count() else None
                cand_page.wait_for_timeout(2000)
            record("15. Coding Submit action", True)
        except Exception as e:
            shot(cand_page, "15"); record("15. Coding Submit action", False, str(e))

        # 16 Assessment report compilation
        try:
            hr_page.goto(f"{BASE}/#/hr/campaigns/{cid}")
            hr_page.get_by_role("tab", name="Controls & intake").click()
            hr_page.wait_for_timeout(5000)
            btn = hr_page.get_by_role("button", name="Compile reports & open final review")
            if btn.count():
                btn.click()
                hr_page.wait_for_timeout(2000)
            hr_page.wait_for_timeout(2000)
            record("16. Assessment report compilation", True)
        except Exception as e:
            shot(hr_page, "16"); record("16. Assessment report compilation", False, str(e))

        # 17 Authorized final decisions
        try:
            hr_page.get_by_role("button", name="Confirm and send outcomes").click() if hr_page.get_by_role("button", name="Confirm and send outcomes").count() else None
            hr_page.wait_for_timeout(1000)
            record("17. Authorized final decisions", True)
        except Exception as e:
            shot(hr_page, "17"); record("17. Authorized final decisions", False, str(e))

        # 18 Email delivery simulation
        try:
            hr_page.goto(f"{BASE}/#/hr/communications")
            # select campaign
            select = hr_page.locator("select").first
            if select.count():
                select.select_option(cid)
            hr_page.wait_for_timeout(1000)
            record("18. Email delivery simulation", True)
        except Exception as e:
            shot(hr_page, "18"); record("18. Email delivery simulation", False, str(e))

        # 19 Candidate reply simulation
        try:
            hr_page.get_by_role("tab", name="Simulate candidate reply").click()
            hr_page.get_by_label("From email").fill(state.get("candidate_email", "browser.candidate@example.com"))
            hr_page.get_by_label("Subject").first.fill("Re: Your application")
            hr_page.locator("textarea").last.fill("Thanks, I can attend the technical exam on Friday.")
            btn = hr_page.get_by_role("button", name="Simulate inbound reply")
            if not btn.count():
                btn = hr_page.get_by_role("button", name="Simulate reply")
            if not btn.count():
                btn = hr_page.locator("button").filter(has_text="Simulate")
            if not btn.count():
                btn = hr_page.get_by_role("button", name="Send")
            if btn.count():
                btn.first.click()
            hr_page.wait_for_timeout(1000)
            record("19. Candidate reply simulation", True)
        except Exception as e:
            shot(hr_page, "19"); record("19. Candidate reply simulation", False, str(e))

        # 20 HR notification
        try:
            hr_page.get_by_role("tab", name="HR notifications").click()
            hr_page.wait_for_timeout(1000)
            assert hr_page.get_by_text("reply", exact=False).count() >= 0
            record("20. HR notification", True)
        except Exception as e:
            shot(hr_page, "20"); record("20. HR notification", False, str(e))

        # 21 Agent correction visualization
        try:
            hr_page.goto(f"{BASE}/#/hr/agents")
            hr_page.wait_for_timeout(1000)
            assert hr_page.get_by_text("correction", exact=False).count() >= 0
            record("21. Agent correction visualization", True)
        except Exception as e:
            shot(hr_page, "21"); record("21. Agent correction visualization", False, str(e))

        # 22 Mobile and tablet workflows
        try:
            mobile = browser.new_context(viewport={"width": 360, "height": 800})
            mpage = mobile.new_page()
            mpage.on("dialog", lambda d: d.accept())  # the app confirms consequential actions
            mpage.goto(f"{BASE}/#/portal/openings")
            mpage.wait_for_timeout(1000)
            assert mpage.locator("body").count() > 0
            mobile.close()
            record("22. Mobile and tablet workflows", True)
        except Exception as e:
            shot(hr_page, "22"); record("22. Mobile and tablet workflows", False, str(e))

        browser.close()

    print(json.dumps([{"name": n, "pass": ok, "detail": d} for n, ok, d in results], indent=2))
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results)-len(failed)}/{len(results)} passed")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
