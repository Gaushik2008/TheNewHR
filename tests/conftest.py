"""Shared pytest fixtures. A temporary SQLite database is used for every test session."""
from __future__ import annotations

import os
import tempfile

import pytest

os.environ.setdefault("THENEWHR_DB", tempfile.mktemp(prefix="thenewhr_test_", suffix=".sqlite"))
os.environ.pop("SMTP_HOST", None)
os.environ["THENEWHR_DEMO_MODE"] = "1"
os.environ["THENEWHR_SKIP_ENV_FILE"] = "1"  # tests never read real keys from a local .env
for _name in ("NVIDIA_NIM_API_KEY", "NVIDIA_API_KEY"):
    os.environ.pop(_name, None)
os.environ["FI_API_KEY"] = ""
os.environ["FI_SECRET_KEY"] = ""

from fastapi.testclient import TestClient  # noqa: E402

from thenewhr.db import Base, SessionLocal, engine  # noqa: E402
from thenewhr.main import app  # noqa: E402
from thenewhr.seed import DEMO_HR_EMAIL, DEMO_HR_PASSWORD, ensure_demo_users  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        ensure_demo_users(db)
        db.commit()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def hr(client):
    res = client.post("/api/auth/login", json={"email": DEMO_HR_EMAIL, "password": DEMO_HR_PASSWORD})
    assert res.status_code == 200, res.text
    token = res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    user = client.get("/api/auth/me", headers=headers).json()
    return {"headers": headers, "user": user, "token": token}


ELIGIBILITY_TEXT = (
    "Launch a recruitment campaign for 2 software developers. Collect applications until January 10, 2027. "
    "Conduct a 45-minute aptitude test, a 20-minute group discussion and a 90-minute technical examination."
)


def make_campaign(client, hr, text=ELIGIBILITY_TEXT, skills=None, **extra):
    payload = {"source_text": text, "required_skills": skills or ["Python", "SQL", "Docker", "Java"], **extra}
    res = client.post("/api/campaigns", json=payload, headers=hr["headers"])
    assert res.status_code == 200, res.text
    campaign = res.json()
    res = client.post(f"/api/campaigns/{campaign['id']}/activate", headers=hr["headers"])
    assert res.status_code == 200, res.text
    return campaign


def apply_candidate(client, campaign_id, name, email, resume_text=None, **extra):
    if resume_text is None:
        resume_text = (
            f"{name}\nExample University\nBuilt a Python API for order tracking.\n"
            "Wrote SQL queries for weekly sales reports.\nDeployed services with Docker.\n"
            "Built JavaScript widgets.\n"
        )
    data = {"campaign_id": campaign_id, "name": name, "email": email, "resume_text": resume_text, **extra}
    res = client.post("/api/portal/applications", data=data)
    assert res.status_code == 200, res.text
    return res.json()
