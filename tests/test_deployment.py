"""Deployment-specific safeguards and compatibility checks."""
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from thenewhr import agents, models, questions, sandbox
from thenewhr.config import Settings, production_config_errors
from thenewhr.db import Base, make_engine
from thenewhr.seed import ensure_demo_users, ensure_production_admin
from thenewhr.security import verify_password
from thenewhr.utils import dumps


def test_managed_postgres_urls_use_psycopg3(monkeypatch):
    for prefix in ("postgres://", "postgresql://", "postgresql+psycopg://"):
        monkeypatch.setenv("THENEWHR_DB_URL", prefix + "user:secret@db/demo?sslmode=require")
        assert Settings().db_url == "postgresql+psycopg://user:secret@db/demo?sslmode=require"


def test_cloud_configuration_is_only_allowed_with_explicit_no_coding():
    env = {"THENEWHR_ENV": "production", "THENEWHR_DEMO_MODE": "0",
           "THENEWHR_DB_URL": "postgresql://user:private@db/demo",
           "THENEWHR_JWT_SECRET": "s" * 48, "THENEWHR_SANDBOX_RUNTIME": "none",
           "THENEWHR_SANDBOX_POLICY": "strict"}
    assert production_config_errors(env) == []
    assert production_config_errors({**env, "THENEWHR_SANDBOX_RUNTIME": "auto"})
    assert production_config_errors({**env, "THENEWHR_SANDBOX_POLICY": "permissive"})
    assert production_config_errors({**env, "THENEWHR_BOOTSTRAP_ADMIN_PASSWORD": "demo1234"})


def test_disabled_sandbox_and_hosted_assessment(monkeypatch):
    monkeypatch.setenv("THENEWHR_SANDBOX_RUNTIME", "none")
    monkeypatch.setenv("THENEWHR_SANDBOX_POLICY", "strict")
    monkeypatch.delenv("THENEWHR_JUDGE_URL", raising=False)
    sandbox._local_status.cache_clear()
    try:
        assert not sandbox.isolation_status()["available"]
        assert not any(sandbox.available_languages().values())
        assert sandbox.run_code("python", "print(123)").status == "unavailable"
        monkeypatch.setenv("THENEWHR_SANDBOX_POLICY", "permissive")
        assert sandbox.run_code("python", "print(123)").status == "unavailable"
        plan = agents.SupervisorAgent.parse_request("Hire 2 software developers.")
        assert "coding" not in plan["stages"]
        assert plan["config"]["technical"]["coding_count"] == 0
        assert plan["config"]["weights"]["coding"] == 0
        campaign = SimpleNamespace(job_title="Software Developer", config=dumps(plan["config"]))
        bp = questions.build_blueprint(campaign, "technical")
        assert bp["coding_count"] == 0
        assert all(q["qtype"] != "coding" for q in questions.generate_paper(bp, "hosted").questions)
    finally:
        sandbox._local_status.cache_clear()


def test_private_admin_bootstrap_is_idempotent_and_rejects_demo_password(monkeypatch):
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        monkeypatch.delenv("THENEWHR_BOOTSTRAP_ADMIN_PASSWORD", raising=False)
        with pytest.raises(RuntimeError, match="private"):
            ensure_production_admin(db)
        monkeypatch.setenv("THENEWHR_BOOTSTRAP_ADMIN_EMAIL", "hr@example.test")
        monkeypatch.setenv("THENEWHR_BOOTSTRAP_ADMIN_PASSWORD", "private-test-only-credential")
        ensure_production_admin(db)
        db.commit()
        user = db.scalar(select(models.User))
        assert user.email == "hr@example.test" and user.role == "hr_admin"
        assert verify_password("private-test-only-credential", user.password_hash)
        monkeypatch.setenv("THENEWHR_BOOTSTRAP_ADMIN_PASSWORD", "other-test-only-credential")
        ensure_production_admin(db)
        db.commit()
        assert len(db.scalars(select(models.User)).all()) == 1
        assert verify_password("private-test-only-credential", user.password_hash)
        ensure_demo_users(db)
        db.commit()
        with pytest.raises(RuntimeError, match="Published local demo"):
            ensure_production_admin(db)
    engine.dispose()
