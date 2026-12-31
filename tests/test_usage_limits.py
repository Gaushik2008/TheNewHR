"""Durable usage protection: persistence, atomicity, concurrency and bypass resistance.

These tests target the Phase 3 requirements: counters live in PostgreSQL/SQLite
(not process memory), concurrent requests cannot race past a cap, restarting the
process does not reset them, and issuing a new session/token does not either.
"""
from __future__ import annotations

import threading

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from conftest import apply_candidate, make_campaign
from thenewhr import usage
from thenewhr.config import settings
from thenewhr.db import Base, engine
from thenewhr.models import UsageCounter, UsageLease  # noqa: F401  (registers all tables)

OBJECTIVE = (
    "Launch a recruitment campaign for 2 software developers. Collect applications until January 10, 2027. "
    "Conduct a 45-minute aptitude test, a 20-minute group discussion and a 90-minute technical examination."
)


@pytest.fixture(autouse=True)
def _clean_usage():
    # Service-level tests do not all request the HTTP `client` fixture, so make
    # sure the schema exists before touching the usage tables.
    Base.metadata.create_all(bind=engine)
    usage.reset_runtime_state()
    yield
    usage.reset_runtime_state()


# ---------------------------------------------------------------------------
# Atomic counters: persistence and concurrency
# ---------------------------------------------------------------------------

def test_counter_persists_to_database_and_survives_a_fresh_engine():
    usage.bump("tenant", "org_persist", "assessments", "day", 7)
    # A brand-new engine/session to the same database proves the value is stored,
    # not held in this process's memory.
    other = create_engine(settings.db_url)
    try:
        with Session(other) as db:
            value = db.scalar(select(UsageCounter.value).where(
                UsageCounter.scope == "tenant", UsageCounter.subject == "org_persist",
                UsageCounter.metric == "assessments", UsageCounter.period == "day"))
            assert value == 7
    finally:
        other.dispose()


def test_atomic_increment_has_no_lost_updates_under_threads():
    threads_n, per_thread = 8, 10
    errors: list[Exception] = []

    def worker():
        try:
            for _ in range(per_thread):
                usage.bump("ip", "race-ip", "requests", "minute", 1)
        except Exception as exc:  # pragma: no cover - reported below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(threads_n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors
    assert usage.current("ip", "race-ip", "requests", "minute") == threads_n * per_thread


def test_rate_cap_is_exact_under_concurrent_calls():
    limit, threads_n, per_thread = 16, 6, 8
    allowed: list[bool] = []
    lock = threading.Lock()

    def worker():
        for _ in range(per_thread):
            ok, _count, _retry = usage.rate_decision(
                scope="session", subject="race-user", limit=limit, period="minute")
            with lock:
                allowed.append(ok)

    threads = [threading.Thread(target=worker) for _ in range(threads_n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(allowed) == threads_n * per_thread
    # Atomic increment-then-compare means exactly `limit` calls win; no race overshoots.
    assert sum(allowed) == limit


def test_restart_does_not_reset_daily_budget(monkeypatch):
    monkeypatch.setenv("THENEWHR_LLM_DAILY_CALLS", "2")
    assert usage.prepare_hosted_call("org_r")["proceed"] is True
    assert usage.prepare_hosted_call("org_r")["proceed"] is True
    # Simulate a restart by dropping every in-memory lock/cache; the database counter remains.
    usage._key_locks.clear()
    decision = usage.prepare_hosted_call("org_r")
    assert decision["proceed"] is False and "budget" in decision["reason"]


# ---------------------------------------------------------------------------
# Concurrency leases
# ---------------------------------------------------------------------------

def test_concurrency_leases_cap_slots_and_reclaim_expired():
    owner1 = usage.acquire_slot(scope="global", subject="g", metric="model_concurrency", limit=2)
    owner2 = usage.acquire_slot(scope="global", subject="g", metric="model_concurrency", limit=2)
    assert owner1 and owner2
    assert usage.acquire_slot(scope="global", subject="g", metric="model_concurrency", limit=2) is None
    usage.release_slot(owner1)
    owner3 = usage.acquire_slot(scope="global", subject="g", metric="model_concurrency", limit=2)
    assert owner3
    usage.release_slot(owner2)
    usage.release_slot(owner3)


def test_expired_lease_is_reclaimed():
    import time

    from thenewhr.db import SessionLocal
    with SessionLocal() as db:
        db.add(UsageLease(id="ul_expired", scope="tenant", subject="org_x", metric="heavy",
                          owner="dead-owner", acquired_at=time.time() - 1000,
                          expires_at=time.time() - 1))
        db.commit()
    owner = usage.acquire_slot(scope="tenant", subject="org_x", metric="heavy", limit=1, ttl_seconds=60)
    assert owner is not None
    usage.release_slot(owner)


# ---------------------------------------------------------------------------
# Kill switch
# ---------------------------------------------------------------------------

def test_kill_switch_blocks_hosted_calls_durably():
    assert usage.kill_switch_on() is False
    usage.set_kill_switch(True)
    try:
        assert usage.kill_switch_on() is True
        decision = usage.prepare_hosted_call("org_kill")
        assert decision["proceed"] is False and "kill switch" in decision["reason"]
    finally:
        usage.set_kill_switch(False)
    assert usage.kill_switch_on() is False


def test_admin_usage_endpoint_and_kill_switch_require_admin(client, hr):
    # Admin can read usage and flip the switch.
    snap = client.get("/api/admin/usage", headers=hr["headers"])
    assert snap.status_code == 200
    body = snap.json()
    assert "limits" in body and body["limits"]["max_active_campaigns"] >= 0
    flipped = client.post("/api/admin/llm/kill-switch", json={"enabled": True}, headers=hr["headers"])
    assert flipped.status_code == 200 and flipped.json()["kill_switch"] is True
    assert usage.kill_switch_on() is True
    client.post("/api/admin/llm/kill-switch", json={"enabled": False}, headers=hr["headers"])

    # A recruiter (non-admin) cannot operate the switch.
    login = client.post("/api/auth/login", json={"email": "recruiter@thenewhr.local", "password": "demo1234"})
    assert login.status_code == 200
    recruiter = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.get("/api/admin/usage", headers=recruiter).status_code == 403
    assert client.post("/api/admin/llm/kill-switch", json={"enabled": True}, headers=recruiter).status_code == 403


# ---------------------------------------------------------------------------
# HTTP-enforced quotas
# ---------------------------------------------------------------------------

def test_session_rate_limit_survives_relogin(client, monkeypatch):
    monkeypatch.delenv("THENEWHR_RATE_LIMIT_PER_MINUTE", raising=False)
    monkeypatch.setenv("THENEWHR_SESSION_RATE_PER_MINUTE", "3")
    usage.reset_runtime_state()

    def token():
        r = client.post("/api/auth/login", json={"email": "hr@thenewhr.local", "password": "demo1234"})
        assert r.status_code == 200
        return {"Authorization": f"Bearer {r.json()['token']}"}

    h1 = token()
    codes = [client.get("/api/overview", headers=h1).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    # A brand-new token for the same account must not reset the per-account bucket.
    h2 = token()
    assert client.get("/api/overview", headers=h2).status_code == 429


def test_active_campaign_cap(client, hr, monkeypatch):
    monkeypatch.setenv("THENEWHR_MAX_ACTIVE_CAMPAIGNS", "1")
    payload = {"source_text": OBJECTIVE, "required_skills": ["Python", "SQL", "Docker", "Java"]}
    first = client.post("/api/campaigns", json=payload, headers=hr["headers"])
    assert first.status_code == 200, first.text
    second = client.post("/api/campaigns", json=payload, headers=hr["headers"])
    assert second.status_code == 429 and "campaign limit" in second.json()["detail"]


def test_assessment_generation_quota(client, hr, monkeypatch):
    monkeypatch.setenv("THENEWHR_ASSESSMENT_DAILY", "1")
    campaign = make_campaign(client, hr)
    apply_candidate(client, campaign["id"], "Quota Candidate", "quota@example.test")
    # Assessment generation opens after evidence review has run.
    reviewed = client.post(f"/api/campaigns/{campaign['id']}/evidence-review", headers=hr["headers"])
    assert reviewed.status_code == 200, reviewed.text
    usage.reset_runtime_state()  # setup must not consume the assessment quota bucket
    first = client.post(f"/api/campaigns/{campaign['id']}/assessments/generate",
                        json={"kind": "aptitude"}, headers=hr["headers"])
    assert first.status_code == 200, first.text
    second = client.post(f"/api/campaigns/{campaign['id']}/assessments/generate",
                         json={"kind": "technical"}, headers=hr["headers"])
    assert second.status_code == 429 and "Assessment generation" in second.json()["detail"]


def test_file_upload_quota(client, hr, monkeypatch):
    monkeypatch.setenv("THENEWHR_UPLOAD_DAILY", "1")
    campaign = make_campaign(client, hr)
    resume = (b"Upload One\nExample University\nBuilt Python APIs and SQL reports.\n"
              b"Used Docker and Java services.\n")
    first = client.post(
        "/api/portal/applications",
        data={"campaign_id": campaign["id"], "name": "Upload One", "email": "upload1@example.test"},
        files={"resume": ("one.txt", resume, "text/plain")})
    assert first.status_code == 200, first.text

    # Usage accounting must commit with the request (same connection), not be swallowed by a
    # cross-connection SQLite lock; the byte counter therefore persists after the response.
    from thenewhr.db import SessionLocal
    org_id = hr["user"]["org_id"]
    with SessionLocal() as check:
        byte_total = check.scalar(select(UsageCounter.value).where(
            UsageCounter.scope == "tenant", UsageCounter.subject == org_id,
            UsageCounter.metric == "upload_bytes", UsageCounter.period == "day"))
        upload_count = check.scalar(select(UsageCounter.value).where(
            UsageCounter.scope == "tenant", UsageCounter.subject == org_id,
            UsageCounter.metric == "uploads", UsageCounter.period == "day"))
    assert byte_total and byte_total > 0
    assert upload_count == 1

    second = client.post(
        "/api/portal/applications",
        data={"campaign_id": campaign["id"], "name": "Upload Two", "email": "upload2@example.test"},
        files={"resume": ("two.txt", resume.replace(b"One", b"Two"), "text/plain")})
    assert second.status_code == 429 and "upload" in second.json()["detail"].lower()
