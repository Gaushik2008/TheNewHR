"""Demo seed helpers: create the demo organisation and HR users. Synthetic data only."""
from __future__ import annotations

import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import SessionLocal, init_db
from .models import Organization, User
from .security import hash_password
from .utils import new_id, now_iso

DEMO_ORG = "Demo Company (synthetic)"
DEMO_HR_EMAIL = "hr@thenewhr.local"
DEMO_HR_PASSWORD = "demo1234"
DEMO_RECRUITER_EMAIL = "recruiter@thenewhr.local"


def ensure_demo_users(db: Session, password: str | None = None) -> dict:
    """Create demo HR accounts on first run. Passwords can be overridden in the environment.

    The public demonstration passes a random ``password`` nobody knows: visitors enter through
    /api/auth/demo-login, so no published password exists there."""
    org = db.scalar(select(Organization).where(Organization.name == DEMO_ORG))
    if org is None:
        org = Organization(id=new_id("org_"), name=DEMO_ORG, created_at=now_iso())
        db.add(org)
        db.flush()
    accounts = [
        (DEMO_HR_EMAIL, password or os.getenv("THENEWHR_DEMO_HR_PASSWORD", DEMO_HR_PASSWORD), "hr_admin", "Demo HR Admin"),
        (DEMO_RECRUITER_EMAIL, password or os.getenv("THENEWHR_DEMO_RECRUITER_PASSWORD", DEMO_HR_PASSWORD), "recruiter", "Demo Recruiter"),
    ]
    created = []
    for email, password, role, name in accounts:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(
                id=new_id("user_"), org_id=org.id, email=email, password_hash=hash_password(password),
                role=role, display_name=name, created_at=now_iso(),
            )
            db.add(user)
            db.flush()
            created.append(email)
    return {"org_id": org.id, "created": created}


if __name__ == "__main__":
    init_db()
    with SessionLocal() as db:
        info = ensure_demo_users(db)
        db.commit()
        print("Demo organisation ready:", info["org_id"])
        print("HR login:", DEMO_HR_EMAIL, "/", os.getenv("THENEWHR_DEMO_HR_PASSWORD", DEMO_HR_PASSWORD))
        print("Recruiter login:", DEMO_RECRUITER_EMAIL, "/", os.getenv("THENEWHR_DEMO_RECRUITER_PASSWORD", DEMO_HR_PASSWORD))
