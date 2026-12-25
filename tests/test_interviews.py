"""Interview scheduling: conflicts, availability, time zones, rescheduling, reminders, feedback."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from conftest import apply_candidate, make_campaign
from thenewhr import interviews

GOOD_SCORES = {c: {"score": 4, "evidence": "Explained the trade-offs clearly with an example."} for c, _, _ in interviews.INTERVIEW_RUBRIC}


def _ready(client, hr, n=2):
    H = hr["headers"]
    cid = make_campaign(client, hr)["id"]
    people = [apply_candidate(client, cid, f"Interviewee {i}", f"int{i}@example.test") for i in range(n)]
    client.post(f"/api/campaigns/{cid}/evidence-review", headers=H)
    apps = client.get(f"/api/campaigns/{cid}/applications", headers=H).json()["applications"]
    return cid, apps, people


def _shortlist(client, hr, app_id):
    return client.post(f"/api/applications/{app_id}/review", headers=hr["headers"], json={
        "stage": "evidence", "decision": "shortlist", "note": "Reviewed by HR.", "confirm": True})


def _slot(days=3, hour=10, tz="Asia/Kolkata"):
    day = (datetime.now(ZoneInfo(tz)) + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return day.strftime("%Y-%m-%dT%H:%M"), day


def test_schedule_conflicts_timezones_and_reschedule(client, hr):
    H = hr["headers"]
    cid, apps, people = _ready(client, hr)
    local, moment = _slot()
    body = {"application_id": apps[0]["id"], "local_time": local, "timezone": "Asia/Kolkata", "duration_minutes": 45}
    refused = client.post(f"/api/campaigns/{cid}/interviews", json=body, headers=H)
    assert refused.status_code == 400 and "shortlisted" in refused.json()["detail"]  # no interview before a human shortlist
    for a in apps:
        _shortlist(client, hr, a["id"])
    made = client.post(f"/api/campaigns/{cid}/interviews", json=body, headers=H)
    assert made.status_code == 200, made.text
    interview = made.json()
    assert interview["starts_at"] == moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # stored in UTC
    assert "Asia/Kolkata" in interview["candidate_local"] and f"{moment:%H:%M}" in interview["candidate_local"]
    assert interview["calendar"] == "local_mock"
    # Same interviewer, overlapping time, other candidate: refused.
    clash = client.post(f"/api/campaigns/{cid}/interviews", headers=H,
                        json={**body, "application_id": apps[1]["id"], "local_time": (moment + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M")})
    assert clash.status_code == 400 and "interviewer has another interview" in clash.json()["detail"]
    # Same candidate again at the same time: refused too.
    assert "candidate has another interview" in client.post(f"/api/campaigns/{cid}/interviews", json=body, headers=H).json()["detail"]
    past = client.post(f"/api/campaigns/{cid}/interviews", headers=H, json={**body, "application_id": apps[1]["id"], "local_time": "2020-01-01T10:00"})
    assert past.status_code == 400 and "future" in past.json()["detail"]
    bad_zone = client.post(f"/api/campaigns/{cid}/interviews", headers=H, json={**body, "application_id": apps[1]["id"], "timezone": "Mars/Phobos"})
    assert bad_zone.status_code == 400 and "time zone" in bad_zone.json()["detail"]
    # The candidate is invited once, sees the interview, and may ask for another time.
    messages = client.get(f"/api/campaigns/{cid}/communications", headers=H).json()["messages"]
    assert len([m for m in messages if m["kind"] == "interview_invitation"]) == 1
    cand = client.post("/api/auth/candidate-login", json={"email": "int0@example.test", "reference": people[0]["reference"]}).json()
    CH = {"Authorization": f"Bearer {cand['token']}"}
    mine = client.get("/api/portal/interviews", headers=CH).json()["interviews"]
    assert len(mine) == 1 and "feedback" not in mine[0]
    other = client.post("/api/auth/candidate-login", json={"email": "int1@example.test", "reference": people[1]["reference"]}).json()
    OH = {"Authorization": f"Bearer {other['token']}"}
    assert client.get("/api/portal/interviews", headers=OH).json()["interviews"] == []
    assert client.post(f"/api/portal/interviews/{interview['id']}/reschedule-request", json={"note": "x"}, headers=OH).status_code == 404
    asked = client.post(f"/api/portal/interviews/{interview['id']}/reschedule-request", json={"note": "I have an exam that morning."}, headers=CH)
    assert asked.json()["status"] == "reschedule_requested"
    client.post(f"/api/portal/interviews/{interview['id']}/reschedule-request", json={"note": "again"}, headers=CH)
    notes = [n for n in client.get(f"/api/campaigns/{cid}/communications", headers=H).json()["notifications"] if n["kind"] == "interview_reschedule"]
    assert len(notes) == 1  # HR is told once
    new_local = (moment + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
    moved = client.post(f"/api/interviews/{interview['id']}/reschedule", json={"local_time": new_local, "timezone": "Asia/Kolkata"}, headers=H).json()
    assert moved["status"] == "scheduled" and moved["version"] == 2
    messages = client.get(f"/api/campaigns/{cid}/communications", headers=H).json()["messages"]
    assert len([m for m in messages if m["kind"] == "interview_invitation"]) == 2  # one per version, not per retry


def test_availability_slots_reminders_and_feedback(client, hr):
    H = hr["headers"]
    cid, apps, _people = _ready(client, hr, n=1)
    _shortlist(client, hr, apps[0]["id"])
    local, moment = _slot(days=1, hour=10, tz="UTC")
    weekday = moment.weekday()
    assert client.put("/api/interviewers/me/availability", headers=H, json={
        "timezone": "UTC", "slots": [{"weekday": weekday, "start": "09:00", "end": "12:00"}]}).status_code == 200
    body = {"application_id": apps[0]["id"], "timezone": "UTC", "duration_minutes": 45}
    outside = client.post(f"/api/campaigns/{cid}/interviews", headers=H, json={**body, "local_time": moment.replace(hour=15).strftime("%Y-%m-%dT%H:%M")})
    assert outside.status_code == 400 and "availability" in outside.json()["detail"]
    slots = client.get(f"/api/campaigns/{cid}/interviews/slots?application_id={apps[0]['id']}", headers=H).json()["slots_utc"]
    assert slots and all(datetime.fromisoformat(s.replace("Z", "+00:00")).weekday() == weekday for s in slots)
    made = client.post(f"/api/campaigns/{cid}/interviews", headers=H, json={**body, "local_time": slots[0][:16]})
    assert made.status_code == 200, made.text
    interview_id = made.json()["id"]
    first = client.post("/api/interviews/reminders/run", headers=H).json()["reminders_sent"]
    again = client.post("/api/interviews/reminders/run", headers=H).json()["reminders_sent"]
    starts_soon = datetime.fromisoformat(slots[0].replace("Z", "+00:00")) <= datetime.now(timezone.utc) + timedelta(hours=24)
    assert first == (1 if starts_soon else 0) and again == 0  # never a second reminder for the same slot
    # Feedback: every criterion needs a rating and an observation; nothing outside the rubric.
    fb = f"/api/interviews/{interview_id}/feedback"
    assert client.post(fb, headers=H, json={"scores": {}, "recommendation": "advance"}).status_code == 400
    no_evidence = {**GOOD_SCORES, "communication": {"score": 5, "evidence": ""}}
    assert "observed" in client.post(fb, headers=H, json={"scores": no_evidence, "recommendation": "advance"}).json()["detail"]
    extra = {**GOOD_SCORES, "culture_fit": {"score": 5, "evidence": "Seemed like one of us overall."}}
    assert "not in the interview rubric" in client.post(fb, headers=H, json={"scores": extra, "recommendation": "advance"}).json()["detail"]
    assert client.post(fb, headers=H, json={"scores": GOOD_SCORES, "recommendation": "hire_now"}).status_code == 400
    done = client.post(fb, headers=H, json={"scores": GOOD_SCORES, "recommendation": "advance", "notes": "Solid."}).json()
    assert done["status"] == "completed" and done["feedback"]["weighted_score"] == 75.0 and done["feedback"]["approved"] is False
    assert client.post(fb, headers=H, json={"scores": GOOD_SCORES, "recommendation": "advance"}).status_code == 400  # once only
    approved = client.post(f"/api/interviews/{interview_id}/feedback/approve", headers=H).json()
    assert approved["feedback"]["approved"] is True
    # A confirmed recommendation selects nobody: the application is still only shortlisted.
    status = client.get(f"/api/campaigns/{cid}/applications", headers=H).json()["applications"][0]["status"]
    assert status == "shortlisted"
