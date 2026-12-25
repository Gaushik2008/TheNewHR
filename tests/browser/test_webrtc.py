"""Two candidates in separate browser contexts join one discussion room and connect peer to peer.

Run with the app server already running (default http://127.0.0.1:8099):
    THENEWHR_BASE_URL=http://127.0.0.1:8099 python3 tests/browser/test_webrtc.py
Chromium's fake camera and microphone are used; no real device is opened.
"""
from __future__ import annotations

import os
import sys
import time

import requests
from playwright.sync_api import sync_playwright

BASE = os.getenv("THENEWHR_BASE_URL", "http://127.0.0.1:8099")
# Record every RTCPeerConnection the page creates so the test can read its state.
TRACK_PCS = """
window.__pcs = [];
const Native = window.RTCPeerConnection;
window.RTCPeerConnection = function (...args) { const pc = new Native(...args); window.__pcs.push(pc); return pc; };
window.RTCPeerConnection.prototype = Native.prototype;
"""
results: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def api(method: str, path: str, token: str = "", **kw):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = requests.request(method, BASE + path, headers=headers, timeout=60, **kw)
    response.raise_for_status()
    return response.json()


def setup() -> tuple[str, list[dict]]:
    hr = api("POST", "/api/auth/login", json={"email": "hr@thenewhr.local", "password": "demo1234"})["token"]
    cid = api("POST", "/api/campaigns", hr, json={
        "source_text": "Hire 2 software developers. Conduct a 20-minute group discussion.",
        "required_skills": ["Python"], "stages": ["group_discussion"]})["id"]
    api("POST", f"/api/campaigns/{cid}/activate", hr)
    people = []
    stamp = int(time.time())
    for i in range(2):
        email = f"rtc{stamp}-{i}@example.test"
        response = requests.post(BASE + "/api/portal/applications", timeout=60, data={
            "campaign_id": cid, "name": f"Rtc Person {i}", "email": email,
            "resume_text": "Built a Python API for order tracking.\nWrote SQL queries for weekly reports.\n"})
        response.raise_for_status()
        app = response.json()
        people.append({"email": email, "reference": app["reference"]})
    api("POST", f"/api/campaigns/{cid}/evidence-review", hr)
    for a in api("GET", f"/api/campaigns/{cid}/applications", hr)["applications"]:
        api("POST", f"/api/applications/{a['id']}/review", hr, json={
            "stage": "evidence", "decision": "shortlist", "note": "WebRTC test.", "confirm": True})
    group = api("POST", f"/api/campaigns/{cid}/gd-groups", hr, json={})["groups"][0]
    for person in people:
        person["token"] = api("POST", "/api/auth/candidate-login", json=person)["token"]
    return group["id"], people


def connected(page) -> bool:
    return page.evaluate("() => (window.__pcs || []).some(pc => pc.connectionState === 'connected')")


def receiving(page) -> int:
    """Live remote tracks on connections that are actually connected."""
    return page.evaluate("() => (window.__pcs || []).filter(pc => pc.connectionState === 'connected').reduce((n, pc) => n + pc.getReceivers().filter(r => r.track && r.track.readyState === 'live').length, 0)")


def main() -> int:
    group_id, people = setup()
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        pages = []
        for person in people:
            ctx = browser.new_context(permissions=["camera", "microphone"])
            ctx.add_init_script(TRACK_PCS)
            page = ctx.new_page()
            pages.append(page)
        try:
            for i, (page, person) in enumerate(zip(pages, people)):
                page.goto(BASE + "/#/login")
                page.evaluate("localStorage.clear()")
                page.get_by_label("Email address used in your application").fill(person["email"])
                page.get_by_label("Application reference").fill(person["reference"])
                page.get_by_role("button", name="Open candidate portal").click()
                page.wait_for_url("**/#/portal", timeout=15000)
                page.goto(BASE + f"/#/portal/gd/{group_id}")
                page.get_by_role("button", name="Join discussion room").click()
                page.wait_for_timeout(1500)
                record(f"participant {i + 1} joined", True)
            deadline = time.time() + 40
            while time.time() < deadline and not all(connected(pg) for pg in pages):
                pages[0].wait_for_timeout(500)
            record("peer connection established on both sides", all(connected(pg) for pg in pages),
                   str([pg.evaluate("() => (window.__pcs||[]).map(pc => pc.connectionState)") for pg in pages]))
            tracks = [receiving(pg) for pg in pages]
            record("each side receives live remote media", all(t >= 1 for t in tracks), f"live remote tracks: {tracks}")
            # Reconnection: participant 2 reloads the page and joins again.
            pages[1].reload()
            pages[1].goto(BASE + f"/#/portal/gd/{group_id}")
            pages[1].get_by_role("button", name="Join discussion room").click()
            deadline = time.time() + 40
            while time.time() < deadline and not connected(pages[1]):
                pages[1].wait_for_timeout(500)
            record("participant 2 reconnects after a reload", connected(pages[1]),
                   str(pages[1].evaluate("() => (window.__pcs||[]).map(pc => pc.connectionState)")))
            pages[0].locator("#gd-message").fill("Testing the text channel alongside audio.")
            pages[0].get_by_role("button", name="Send message").click()
            pages[1].get_by_text("Testing the text channel alongside audio.").wait_for(timeout=15000)
            record("text chat reaches the other participant", "Testing the text channel" in pages[1].content())
        except Exception as exc:
            record("unexpected error", False, str(exc)[:300])
        finally:
            browser.close()
    passed = sum(ok for _, ok, _ in results)
    print(f"{passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
