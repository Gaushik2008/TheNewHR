"""Automated accessibility audit (axe-core, WCAG 2.0/2.1/2.2 A and AA rules) and overflow check.

Run with the app server running and populated (scripts/demo_end_to_end.py gives realistic pages):
    THENEWHR_BASE_URL=http://127.0.0.1:8099 python3 tests/browser/test_accessibility.py
Automated rules find only part of what WCAG covers; keyboard and screen-reader checks stay manual.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

BASE = os.getenv("THENEWHR_BASE_URL", "http://127.0.0.1:8099")
AXE = Path(__file__).resolve().parents[2] / "frontend" / "node_modules" / "axe-core" / "axe.min.js"
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
HR_PAGES = ["hr/overview", "hr/campaigns", "hr/candidates", "hr/assessments", "hr/communications",
            "hr/agents", "hr/evaluations", "hr/workspace", "hr/settings", "hr/interviews", "hr/observability"]
WIDTHS = [360, 768, 1280, 1920]


def audit(page, name: str, report: dict) -> None:
    page.wait_for_timeout(1200)
    page.add_script_tag(path=str(AXE))
    result = page.evaluate("(tags) => axe.run(document, {runOnly: {type: 'tag', values: tags}})", TAGS)
    overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    report[name] = {
        "violations": [{"id": v["id"], "impact": v["impact"], "nodes": len(v["nodes"]), "help": v["help"],
                        "example": v["nodes"][0]["html"][:160]} for v in result["violations"]],
        "passes": len(result["passes"]), "horizontal_overflow_px": max(0, overflow),
        "heading": page.evaluate("() => (document.querySelector('h1, h2') || {}).textContent || ''")[:60],
    }


def main() -> int:
    hr = requests.post(BASE + "/api/auth/login", json={"email": "hr@thenewhr.local", "password": "demo1234"}, timeout=30).json()
    campaigns = requests.get(BASE + "/api/campaigns", headers={"Authorization": f"Bearer {hr['token']}"}, timeout=30).json()
    campaign_id = (campaigns.get("campaigns") or [{}])[0].get("id", "")
    open_campaign = requests.post(BASE + "/api/campaigns", headers={"Authorization": f"Bearer {hr['token']}"}, timeout=30, json={
        "source_text": "Hire 1 software developer. Conduct an aptitude test.", "required_skills": ["Python"]}).json()["id"]
    requests.post(BASE + f"/api/campaigns/{open_campaign}/activate", headers={"Authorization": f"Bearer {hr['token']}"}, timeout=30)
    email = f"a11y-{os.getpid()}@example.test"
    applied = requests.post(BASE + "/api/portal/applications", timeout=30, data={
        "campaign_id": open_campaign, "name": "Access Check", "email": email,
        "resume_text": "Built a Python API for order tracking.\nWrote SQL queries for weekly reports.\n"}).json()
    candidate_token = requests.post(BASE + "/api/auth/candidate-login", timeout=30,
                                    json={"email": email, "reference": applied["reference"]}).json()["token"]
    report: dict = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width in WIDTHS:
            ctx = browser.new_context(viewport={"width": width, "height": 900})
            page = ctx.new_page()
            page.goto(BASE + "/#/login")
            audit(page, f"{width}px login", report)
            page.goto(BASE + "/#/portal/openings")
            audit(page, f"{width}px portal/openings", report)
            page.evaluate("([t]) => { localStorage.setItem('thenewhr_token', t); localStorage.setItem('thenewhr_kind', 'user'); }", [hr["token"]])
            pages = HR_PAGES + ([f"hr/campaigns/{campaign_id}"] if campaign_id else [])
            page.goto(BASE + "/#/hr/overview")
            page.reload()  # pick up the session once; later pages are hash navigations
            for route in (pages if width in (360, 1280) else pages[:3]):
                page.goto(BASE + f"/#/{route}")
                page.get_by_role("navigation", name="Primary").wait_for(timeout=15000)  # the signed-in shell, not a loading state
                audit(page, f"{width}px {route.replace(campaign_id, ':id') if campaign_id else route}", report)
            ctx.close()
            # Candidate portal dashboard (signed in as a synthetic applicant).
            ctx = browser.new_context(viewport={"width": width, "height": 900})
            page = ctx.new_page()
            page.goto(BASE + "/#/login")
            page.evaluate("([t]) => { localStorage.setItem('thenewhr_token', t); localStorage.setItem('thenewhr_kind', 'candidate'); }", [candidate_token])
            page.goto(BASE + "/#/portal")
            page.reload()
            page.get_by_role("button", name="Sign out").wait_for(timeout=15000)
            audit(page, f"{width}px portal dashboard", report)
            ctx.close()
        browser.close()
    out = Path(__file__).resolve().parents[2] / "benchmarks" / "accessibility_report.json"
    out.write_text(json.dumps(report, indent=2) + "\n")
    total = sum(len(r["violations"]) for r in report.values())
    overflowing = [n for n, r in report.items() if r["horizontal_overflow_px"] > 0]
    by_rule: dict[str, int] = {}
    for r in report.values():
        for v in r["violations"]:
            by_rule[f"{v['id']} ({v['impact']})"] = by_rule.get(f"{v['id']} ({v['impact']})", 0) + v["nodes"]
    print(f"pages audited: {len(report)} · pages with violations: {sum(1 for r in report.values() if r['violations'])} · rule violations: {total}")
    print("by rule (elements):", json.dumps(by_rule, indent=1))
    print("pages with horizontal overflow:", overflowing)
    return 0 if total == 0 and not overflowing else 1


if __name__ == "__main__":
    sys.exit(main())
