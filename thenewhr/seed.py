"""Demo seed helpers: create the demo organisation and HR users. Synthetic data only."""
from __future__ import annotations

import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import SessionLocal, init_db
from .models import Organization, User
from .security import hash_password, valid_email, verify_password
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
        org = Organization(id=new_id("org_"), name=DEMO_ORG, is_demo=True, created_at=now_iso())
        db.add(org)
        db.flush()
    elif not org.is_demo:
        org.is_demo = True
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


def ensure_production_admin(db: Session) -> None:
    """Initialize a fresh installation once, without publishing or logging its password.

    Never replace an existing user's password on a deploy. A database populated with the
    public local demo password must not be exposed on the internet.
    """
    users = list(db.scalars(select(User)).all())
    for user in users:
        if user.email in {DEMO_HR_EMAIL, DEMO_RECRUITER_EMAIL} and verify_password(DEMO_HR_PASSWORD, user.password_hash):
            raise RuntimeError("Published local demo credentials remain in this database. Use a fresh database or rotate those accounts first.")
    if any(user.role == "hr_admin" for user in users):
        return
    if users:
        raise RuntimeError("Existing users but no HR administrator; operator recovery is required.")
    password = os.getenv("THENEWHR_BOOTSTRAP_ADMIN_PASSWORD", "")
    email = os.getenv("THENEWHR_BOOTSTRAP_ADMIN_EMAIL", DEMO_HR_EMAIL).strip().lower()
    if len(password) < 16 or password == DEMO_HR_PASSWORD:
        raise RuntimeError("Set a private THENEWHR_BOOTSTRAP_ADMIN_PASSWORD (at least 16 characters) to initialize the first HR administrator.")
    if not valid_email(email):
        raise RuntimeError("THENEWHR_BOOTSTRAP_ADMIN_EMAIL must be a valid email address.")
    org = Organization(id=new_id("org_"), name=DEMO_ORG, created_at=now_iso())
    db.add(org)
    db.flush()
    db.add(User(id=new_id("user_"), org_id=org.id, email=email,
                password_hash=hash_password(password), role="hr_admin",
                display_name="HR Administrator", created_at=now_iso()))
    db.flush()


if __name__ == "__main__":
    init_db()
    with SessionLocal() as db:
        info = ensure_demo_users(db)
        db.commit()
        print("Demo organisation ready:", info["org_id"])
        print("HR login:", DEMO_HR_EMAIL, "/", os.getenv("THENEWHR_DEMO_HR_PASSWORD", DEMO_HR_PASSWORD))
        print("Recruiter login:", DEMO_RECRUITER_EMAIL, "/", os.getenv("THENEWHR_DEMO_RECRUITER_PASSWORD", DEMO_HR_PASSWORD))
