"""Capture screenshots of the main screens from a running, populated server.

    THENEWHR_BASE_URL=http://127.0.0.1:8099 python3 scripts/screenshots.py docs/screenshots/after
Populate the server first with scripts/demo_end_to_end.py. Synthetic data only.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

BASE = os.getenv("THENEWHR_BASE_URL", "http://127.0.0.1:8099")
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "docs/screenshots/after")
PAGES = ["hr/overview", "hr/campaigns", "hr/candidates", "hr/assessments", "hr/communications",
         "hr/agents", "hr/evaluations", "hr/workspace", "hr/settings", "hr/interviews", "hr/observability"]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    hr = requests.post(BASE + "/api/auth/login", json={"email": "hr@thenewhr.local", "password": "demo1234"}, timeout=30).json()
    headers = {"Authorization": f"Bearer {hr['token']}"}
    campaigns = requests.get(BASE + "/api/campaigns", headers=headers, timeout=30).json()["campaigns"]
    extra = []
    if campaigns:
        cid = campaigns[0]["id"]
        extra.append((f"hr/campaigns/{cid}", "hr_campaign_detail"))
        apps = requests.get(BASE + f"/api/campaigns/{cid}/applications", headers=headers, timeout=30).json()["applications"]
        if apps:
            extra.append((f"hr/candidates/{apps[0]['id']}", "hr_candidate_detail"))
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for width, tag in ((1440, "desktop"), (390, "mobile")):
            ctx = browser.new_context(viewport={"width": width, "height": 900})
            page = ctx.new_page()
            page.goto(BASE + "/#/login")
            page.wait_for_timeout(800)
            page.screenshot(path=str(OUT / f"{tag}_login.png"), full_page=True)
            page.evaluate("([t]) => { localStorage.setItem('thenewhr_token', t); localStorage.setItem('thenewhr_kind', 'user'); }", [hr["token"]])
            page.goto(BASE + "/#/hr/overview")
            page.reload()
            for route, name in [(r, r.replace("/", "_")) for r in PAGES] + extra:
                if tag == "mobile" and name not in {"hr_overview", "hr_candidates", "hr_agents", "hr_campaign_detail"}:
                    continue
                page.goto(BASE + f"/#/{route}")
                page.wait_for_timeout(1500)
                page.screenshot(path=str(OUT / f"{tag}_{name}.png"), full_page=True)
            ctx.close()
        browser.close()
    print(f"{len(list(OUT.glob('*.png')))} screenshots in {OUT}")


if __name__ == "__main__":
    main()
