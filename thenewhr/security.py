"""Authentication, token handling, RBAC helpers and audit helpers."""
from __future__ import annotations

import time

import os

import re
from dataclasses import dataclass

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings as app_settings
from .db import get_db
from .models import AuditEvent, Candidate, User
from .utils import dumps, new_id, now_iso

_hasher = PasswordHasher()
ALGORITHM = "HS256"
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    if not password or not password_hash:
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, Exception):
        return False


def valid_email(email: str | None) -> bool:
    return bool(email and EMAIL_RE.match(email.strip()))


def create_token(payload: dict) -> str:
    from datetime import timedelta

    from .utils import now

    data = dict(payload)
    data["exp"] = now() + timedelta(hours=app_settings.token_ttl_hours)
    data["iat"] = now()
    return jwt.encode(data, app_settings.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, app_settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:  # type: ignore[attr-defined]
        raise HTTPException(status_code=401, detail="Invalid or expired session.") from exc


@dataclass
class Principal:
    kind: str  # user | candidate
    id: str
    org_id: str | None
    role: str
    email: str
    name: str
    candidate_id: str | None = None


def _token_from_request(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header.split(" ", 1)[1].strip()
    return None


def current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    token = _token_from_request(request)
    if not token:
        raise HTTPException(status_code=401, detail="Sign in required.")
    data = decode_token(token)
    if data.get("kind") == "candidate":
        cand = db.get(Candidate, data.get("sub"))
        if not cand:
            raise HTTPException(status_code=401, detail="Session no longer valid.")
        return Principal(
            kind="candidate",
            id=cand.id,
            org_id=cand.org_id,
            role="candidate",
            email=cand.email,
            name=cand.name,
            candidate_id=cand.id,
        )
    user = db.get(User, data.get("sub"))
    if not user:
        raise HTTPException(status_code=401, detail="Session no longer valid.")
    return Principal(
        kind="user",
        id=user.id,
        org_id=user.org_id,
        role=user.role,
        email=user.email,
        name=user.display_name or user.email,
    )


def require_hr(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.kind != "user" or principal.role not in {"hr_admin", "recruiter"}:
        raise HTTPException(status_code=403, detail="HR access required.")
    return principal


def require_candidate(principal: Principal = Depends(current_principal)) -> Principal:
    if principal.kind != "candidate" or not principal.candidate_id:
        raise HTTPException(status_code=403, detail="Candidate access required.")
    return principal


def audit(
    db: Session,
    *,
    org_id: str,
    action: str,
    actor_type: str = "system",
    actor_id: str = "",
    campaign_id: str = "",
    entity_type: str = "",
    entity_id: str = "",
    detail: dict | None = None,
) -> AuditEvent:
    event = AuditEvent(
        id=new_id(),
        org_id=org_id,
        campaign_id=campaign_id or "",
        actor_type=actor_type,
        actor_id=actor_id or "",
        action=action,
        entity_type=entity_type,
        entity_id=entity_id or "",
        detail=dumps(detail or {}),
        created_at=now_iso(),
    )
    db.add(event)
    return event


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


# ---------------------------------------------------------------------------
# Login throttling
# ---------------------------------------------------------------------------
LOGIN_MAX_FAILURES = int(os.getenv("THENEWHR_LOGIN_MAX_FAILURES", "5"))
LOGIN_WINDOW_SECONDS = int(os.getenv("THENEWHR_LOGIN_WINDOW_SECONDS", "300"))
# shortcut: failures are kept in this process's memory, move to Redis or the database when running several workers.
_login_failures: dict[str, list[float]] = {}


def login_throttle(key: str) -> None:
    """Raise 429 when this client and account have failed too often in the window."""
    now = time.monotonic()
    recent = [t for t in _login_failures.get(key, []) if now - t < LOGIN_WINDOW_SECONDS]
    _login_failures[key] = recent
    if len(recent) >= LOGIN_MAX_FAILURES:
        retry = int(LOGIN_WINDOW_SECONDS - (now - recent[0])) + 1
        raise HTTPException(status_code=429, detail="Too many failed sign-in attempts. Try again later.",
                            headers={"Retry-After": str(retry)})


def login_failed(key: str) -> None:
    _login_failures.setdefault(key, []).append(time.monotonic())
    if len(_login_failures) > 10000:  # bound memory under a spray of distinct keys
        _login_failures.pop(next(iter(_login_failures)))


def login_succeeded(key: str) -> None:
    _login_failures.pop(key, None)
