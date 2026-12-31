"""Authentication, token handling, RBAC helpers and audit helpers."""
from __future__ import annotations

import base64
import hashlib
import hmac
import struct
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

    from .utils import new_id, now

    data = dict(payload)
    data["exp"] = now() + timedelta(hours=app_settings.token_ttl_hours)
    data["iat"] = now()
    data["jti"] = new_id("tok_")   # lets one token be revoked at sign-out
    data["ist"] = time.time()      # issue time with sub-second precision, compared with the session cut-off
    return jwt.encode(data, app_settings.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, app_settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:  # type: ignore[attr-defined]
        raise HTTPException(status_code=401, detail="Invalid or expired session.") from exc


def revoke_token(db: Session, data: dict) -> None:
    """Sign out: this token stops working now."""
    from .models import RevokedToken
    if data.get("jti") and not db.get(RevokedToken, data["jti"]):
        db.add(RevokedToken(jti=data["jti"], subject=str(data.get("sub")), expires_at=float(data.get("exp") or 0)))
    db.query(RevokedToken).filter(RevokedToken.expires_at < time.time()).delete()  # expired entries are no longer needed
    db.flush()


def invalidate_sessions(db: Session, subject: str) -> None:
    """Every token already issued to this user or candidate stops working."""
    from .models import SessionCutoff
    row = db.get(SessionCutoff, subject)
    if row:
        row.not_after = time.time()
    else:
        db.add(SessionCutoff(subject=subject, not_after=time.time()))
    db.flush()


def _check_not_revoked(db: Session, data: dict) -> None:
    from .models import RevokedToken, SessionCutoff
    if data.get("jti") and db.get(RevokedToken, data["jti"]):
        raise HTTPException(status_code=401, detail="This session was signed out.")
    cutoff = db.get(SessionCutoff, str(data.get("sub")))
    if cutoff and float(data.get("ist") or 0) <= cutoff.not_after:
        raise HTTPException(status_code=401, detail="This session is no longer valid. Sign in again.")


# --- Time-based one-time passwords (RFC 6238), standard library only ---------

def totp_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode()


def totp_code(secret: str, at: float | None = None, step: int = 30) -> str:
    counter = int((time.time() if at is None else at) // step)
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    return f"{(struct.unpack('>I', digest[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def totp_valid(secret: str, code: str) -> bool:
    """Accept the current 30-second step and the one before or after it (clock drift)."""
    code = (code or "").strip()
    return len(code) == 6 and any(hmac.compare_digest(totp_code(secret, time.time() + drift * 30), code) for drift in (-1, 0, 1))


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


def rate_identity(token: str | None) -> str:
    """Stable account id for per-session rate limiting, without raising.

    The signature is verified (a forged token cannot choose a bucket). Expired
    tokens still identify their account so an expired session cannot reset the
    per-account limit by presenting the old token; the IP bucket remains the
    unauthenticated backstop.
    """
    if not token:
        return ""
    try:
        data = jwt.decode(token, app_settings.jwt_secret, algorithms=[ALGORITHM],
                          options={"verify_exp": False})
        return str(data.get("sub") or "")
    except jwt.PyJWTError:
        return ""


def current_principal(request: Request, db: Session = Depends(get_db)) -> Principal:
    token = _token_from_request(request)
    if not token:
        raise HTTPException(status_code=401, detail="Sign in required.")
    data = decode_token(token)
    _check_not_revoked(db, data)
    request.state.token_data = data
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
# Login throttling (durable minute buckets in the usage_counters table)
# ---------------------------------------------------------------------------
LOGIN_MAX_FAILURES = int(os.getenv("THENEWHR_LOGIN_MAX_FAILURES", "5"))
LOGIN_WINDOW_SECONDS = int(os.getenv("THENEWHR_LOGIN_WINDOW_SECONDS", "300"))
# Minute buckets that cover the configured window (default 5 minutes).
_LOGIN_BUCKETS = max(2, round(LOGIN_WINDOW_SECONDS / 60))
LOGIN_FAILURE_METRIC = "login_failures"


def login_throttle(key: str) -> None:
    """Raise 429 when this client+account has too many failures in the recent window.

    Counts are durable database buckets, so a restart or a new worker does not reset them.
    """
    from . import usage

    failures = usage.window_count("login", key, LOGIN_FAILURE_METRIC, "minute", _LOGIN_BUCKETS)
    if failures >= LOGIN_MAX_FAILURES:
        raise HTTPException(status_code=429, detail="Too many failed sign-in attempts. Try again later.",
                            headers={"Retry-After": "60"})


def login_failed(key: str) -> None:
    from . import usage

    usage.bump("login", key, LOGIN_FAILURE_METRIC, "minute", 1)


def login_succeeded(key: str) -> None:
    from . import usage

    usage.clear_metric("login", key, LOGIN_FAILURE_METRIC)
