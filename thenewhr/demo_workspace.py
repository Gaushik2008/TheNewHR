"""Isolated synthetic workspaces for the one-click public demonstration.

Every visitor entering through ``/api/auth/demo-login`` receives their own
organisation, recruiter account and synthetic dataset. Organisations are the
existing tenant boundary: every business query is already scoped by
``principal.org_id``, so a separate organisation gives a judge a private
workspace that other visitors cannot read or modify.

A returning browser is recognised by an opaque, hashed resume token delivered in
an httpOnly cookie (and returned once in the JSON body for non-browser clients).
Workspaces expire; :func:`purge_expired` removes the whole tenant aggregate.

Nothing here ever contains real candidate data. All people, addresses and
resumes are deterministic ``example.test`` fixtures.
"""
from __future__ import annotations

import hashlib
import logging
import secrets
import time
from contextlib import contextmanager
from unittest.mock import patch

from sqlalchemy import select

from . import models, orchestration as orch
from .config import settings
from .db import Base, SessionLocal
from .llm import LLMUnavailable
from .models import DemoWorkspace, Organization, User
from .security import hash_password
from .utils import new_id, now_iso

log = logging.getLogger("thenewhr.demo")

DEMO_OBJECTIVE = (
    "Launch a recruitment campaign for 2 software developers. Collect applications until January 10, 2027. "
    "Conduct a 45-minute aptitude test, a 20-minute group discussion and a 90-minute technical examination."
)

_SEED_PEOPLE = [
    ("Asha Rao", "asha.rao@example.test",
     "Asha Rao\nExample University\nBuilt a Python API for order tracking.\n"
     "Wrote SQL queries for weekly sales reports.\nDeployed services with Docker images.\n"
     "Built Java services with Spring Boot."),
    ("Ben Cole", "ben.cole@example.test",
     "Ben Cole\nExample University\nBuilt a Python API for order tracking.\n"
     "Wrote SQL queries for weekly sales reports.\nDeployed services with Docker images.\nNo SQL experience."),
    ("Chen Li", "chen.li@example.test",
     "Chen Li\nExample Institute of Technology\nBuilt a Python API for order tracking.\n"
     "Developed a Python data pipeline for invoices.\nBuilt JavaScript widgets for dashboards."),
    ("Diya Nair", "diya.nair@example.test",
     "Diya Nair\nExample University\nBuilt Java services with Spring Boot.\n"
     "Wrote SQL reports for finance teams.\nUsed Docker for local test environments."),
    ("Eli Park", "eli.park@example.test",
     "Eli Park\nExample Institute of Technology\nDeveloped Python scripts for data cleanup.\n"
     "Built JavaScript widgets for dashboards.\nWrote SQL queries for weekly sales reports."),
    ("Farah Khan", "farah.khan@example.test",
     "Farah Khan\nExample University\nBuilt a Python API for order tracking.\n"
     "Wrote SQL queries for weekly sales reports.\nDeployed services with Docker images."),
]


def hash_resume_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@contextmanager
def _force_deterministic():
    """Seed data with local rules only: fast, free, and identical with or without a hosted key."""
    unavailable = LLMUnavailable("demo seed uses deterministic rules")
    with patch("thenewhr.llm.chat", side_effect=unavailable), \
            patch("thenewhr.llm.chat_json", side_effect=unavailable):
        yield


def seed_workspace_data(db, org: Organization, user: User) -> str | None:
    """Create a compact but real recruitment dataset inside one workspace.

    Uses the same service layer as the API, so every row is valid and the
    workspace immediately has a campaign, applications, evidence, agent traces
    and notifications. Returns the campaign id, or None when seeding is disabled.
    """
    if not settings.demo_seed_enabled:
        return None
    payload = {
        "name": "Software Developer hiring campaign (sample)",
        "company_name": "TheNewHR Synthetic Demo",
        "job_title": "Software Developer",
        "description": DEMO_OBJECTIVE,
        "openings": 2,
        "application_deadline": "2027-01-10",
        "required_skills": ["Python", "SQL", "Docker", "Java"],
        "preferred_skills": ["JavaScript"],
        "stages": ["aptitude", "group_discussion", "technical"],
        "config": {"recruiter": {"name": "Demo Recruiter", "email": user.email}},
        "source_text": DEMO_OBJECTIVE,
    }
    campaign = orch.create_campaign(db, org_id=org.id, user_id=user.id, payload=payload)
    orch.activate_campaign(db, campaign, user.id)
    for name, email, resume in _SEED_PEOPLE:
        orch.submit_application(
            db, campaign, name=name, email=email, resume_text=resume,
            institution="Example University", source="demo_seed",
        )
    # Persist the core workspace before optional enrichment, so an evidence-review
    # failure can roll back only its own work and never discard the campaign/applications.
    db.commit()
    # Evidence review is the richest first screen and creates agent runs/traces.
    try:
        with _force_deterministic():
            orch.run_evidence_review(db, campaign, user.id)
        db.commit()
    except Exception:
        log.exception("demo evidence seed failed for %s", org.id)
        db.rollback()
    return campaign.id


def create_workspace(db, *, label: str = "judge") -> tuple[DemoWorkspace, User, str]:
    """Provision a brand-new isolated workspace. Returns (workspace, user, raw resume token)."""
    org = Organization(
        id=new_id("org_"), name=f"Demo Workspace {secrets.token_hex(3)} (synthetic)",
        is_demo=True, created_at=now_iso(),
    )
    db.add(org)
    db.flush()
    user = User(
        id=new_id("user_"), org_id=org.id,
        email=f"demo-{org.id[-12:]}@visitors.thenewhr.local",
        password_hash=hash_password(secrets.token_urlsafe(24)),  # nobody knows it; entry is demo-login
        role="recruiter", display_name="Demo Recruiter", created_at=now_iso(),
    )
    db.add(user)
    db.flush()
    raw_token = secrets.token_urlsafe(32)
    ttl_seconds = max(1, settings.demo_workspace_ttl_hours) * 3600
    workspace = DemoWorkspace(
        id=new_id("dws_"), org_id=org.id, owner_user_id=user.id,
        token_hash=hash_resume_token(raw_token), label=label[:120],
        status="active", created_at=now_iso(), last_seen=now_iso(),
        expires_at=time.time() + ttl_seconds,
    )
    db.add(workspace)
    db.flush()
    seed_workspace_data(db, org, user)
    db.commit()
    return workspace, user, raw_token


def resume_workspace(db, raw_token: str | None) -> tuple[DemoWorkspace, User] | None:
    """Return the active workspace + owner for a resume token, or None."""
    if not raw_token:
        return None
    workspace = db.scalar(select(DemoWorkspace).where(DemoWorkspace.token_hash == hash_resume_token(raw_token)))
    if not workspace or workspace.status != "active":
        return None
    if workspace.expires_at < time.time():
        workspace.status = "expired"
        db.commit()
        return None
    user = db.get(User, workspace.owner_user_id)
    if not user or user.org_id != workspace.org_id:
        return None
    workspace.last_seen = now_iso()
    db.commit()
    return workspace, user


def resolve_workspace_org(db, raw_token: str | None) -> str | None:
    """Read-only: return the active workspace's organisation for a resume token, else None."""
    if not raw_token:
        return None
    workspace = db.scalar(select(DemoWorkspace).where(DemoWorkspace.token_hash == hash_resume_token(raw_token)))
    if not workspace or workspace.status != "active" or workspace.expires_at < time.time():
        return None
    return workspace.org_id


def delete_org_tree(db, org_id: str) -> None:
    """Delete every row owned by one organisation, in foreign-key order.

    Ownership is propagated from tables carrying ``org_id`` through declared
    foreign keys, so child tables without an explicit tenant column are removed
    too. The caller is responsible for authorisation; this performs no checks.
    """
    tables = Base.metadata.sorted_tables  # parents first

    # 1) Resolve the primary-key ids owned by this organisation, parents -> children.
    owned: dict[str, set[str]] = {}
    for table in tables:
        if "id" not in table.c:
            continue
        if "org_id" in table.c:
            ids = {row[0] for row in db.execute(
                select(table.c.id).where(table.c.org_id == org_id)).all()}
            if ids:
                owned[table.name] = ids
            continue
        ids: set[str] = set()
        for fk in table.foreign_keys:
            parent_ids = owned.get(fk.column.table.name)
            if parent_ids:
                ids.update(row[0] for row in db.execute(
                    select(table.c.id).where(fk.parent.in_(parent_ids))).all())
        if ids:
            owned[table.name] = ids

    # 2) Delete children before parents.
    for table in reversed(tables):
        ids = owned.get(table.name)
        if ids and "id" in table.c:
            db.execute(table.delete().where(table.c.id.in_(ids)))

    # 3) Keyed auth rows and the workspace/usage bookkeeping that have no `id`
    #    or use scope/subject rather than org_id.
    user_ids = owned.get("users", set())
    if user_ids:
        db.execute(models.UserMfa.__table__.delete().where(models.UserMfa.user_id.in_(user_ids)))
        db.execute(models.RevokedToken.__table__.delete().where(models.RevokedToken.subject.in_(user_ids)))
        db.execute(models.SessionCutoff.__table__.delete().where(models.SessionCutoff.subject.in_(user_ids)))
    db.execute(DemoWorkspace.__table__.delete().where(DemoWorkspace.org_id == org_id))
    db.execute(models.UsageCounter.__table__.delete().where(
        models.UsageCounter.scope == "tenant", models.UsageCounter.subject == org_id))
    db.execute(models.UsageLease.__table__.delete().where(
        models.UsageLease.scope == "tenant", models.UsageLease.subject == org_id))
    db.execute(Organization.__table__.delete().where(Organization.id == org_id))
    db.commit()


def reset_workspace(db, org_id: str) -> tuple[DemoWorkspace, User, str]:
    """Destroy the caller's own workspace and provision a fresh one."""
    delete_org_tree(db, org_id)
    return create_workspace(db, label="judge-reset")


def purge_expired(db=None) -> int:
    """Hard-delete all expired demo workspaces. Returns the number removed."""
    own_session = db is None
    db = db or SessionLocal()
    try:
        expired = [(w.id, w.org_id) for w in db.scalars(
            select(DemoWorkspace).where(
                DemoWorkspace.status == "active",
                DemoWorkspace.expires_at < time.time(),
            )
        ).all()]
        for _workspace_id, org_id in expired:
            try:
                delete_org_tree(db, org_id)
            except Exception:
                log.exception("failed to purge demo org %s", org_id)
                db.rollback()
        return len(expired)
    finally:
        if own_session:
            db.close()
