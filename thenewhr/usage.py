"""Durable, atomic usage protection and the hosted-inference kill switch.

The earlier implementation kept request timestamps, login failures and the daily
model-call count in module-level dictionaries. Those reset on restart, were not
shared between workers and could be bypassed by opening a new session. This module
stores every counter in the application database instead.

Design notes
------------
* A counter is one row per ``(scope, subject, metric, period, bucket)``. Every
  increment is a single dialect-native ``INSERT ... ON CONFLICT DO UPDATE`` so
  concurrent requests cannot lose updates (and therefore cannot exceed a cap by
  racing it).
* Each helper opens its own short-lived session and commits immediately. Usage
  accounting must survive a business-transaction rollback and must not share a
  transaction with request handlers.
* Concurrency slots are durable leases with an expiry. A process that is killed
  releases its slot automatically when the lease expires; an in-process keyed lock
  serialises the count-then-insert critical section for the single-worker profiles
  we ship, while the database rows make the state restart-safe and multi-worker
  safe on PostgreSQL.
* The module never raises for ordinary accounting failures on best-effort token
  recording; hard quota decisions raise :class:`QuotaExceeded`.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .config import settings
from .db import SessionLocal
from .models import UsageCounter, UsageLease, UsageSetting
from .utils import new_id, now_iso

KILL_SWITCH_KEY = "hosted_inference_kill_switch"


class QuotaExceeded(HTTPException):
    """429 with a Retry-After header, raised when a durable limit is reached."""

    def __init__(self, detail: str, *, retry_after: int | None = None):
        headers = {"Retry-After": str(max(1, int(retry_after)))} if retry_after else None
        super().__init__(status_code=429, detail=detail, headers=headers)


# ---------------------------------------------------------------------------
# Time buckets
# ---------------------------------------------------------------------------

def _reset_hour() -> int:
    try:
        return max(0, min(23, int(settings.usage_day_reset_hour)))
    except Exception:
        return 0


def period_bucket(period: str, now: float | None = None) -> str:
    """Stable bucket label for a fixed window. Days roll at THENEWHR_USAGE_DAY_RESET_HOUR."""
    ts = time.time() if now is None else float(now)
    if period == "minute":
        return time.strftime("%Y%m%d%H%M", time.gmtime(ts))
    if period == "hour":
        return time.strftime("%Y%m%d%H", time.gmtime(ts))
    if period == "day":
        shifted = datetime.fromtimestamp(ts, tz=timezone.utc) - timedelta(hours=_reset_hour())
        return shifted.strftime("%Y%m%d")
    if period in {"total", "all"}:
        return "all"
    raise ValueError(f"unknown usage period: {period}")


def retry_after_seconds(period: str, now: float | None = None) -> int:
    ts = time.time() if now is None else float(now)
    if period == "minute":
        return max(1, 60 - int(ts % 60))
    if period == "hour":
        return max(1, 3600 - int(ts % 3600))
    if period == "day":
        current = datetime.fromtimestamp(ts, tz=timezone.utc)
        target = current.replace(hour=_reset_hour(), minute=0, second=0, microsecond=0)
        if target <= current:
            target += timedelta(days=1)
        return max(1, int((target - current).total_seconds()))
    return 60


# ---------------------------------------------------------------------------
# Atomic counters
# ---------------------------------------------------------------------------

def _insert_for(db):
    return pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert


def bump(scope: str, subject: str, metric: str, period: str, amount: int = 1,
         *, now: float | None = None, _db=None) -> int:
    """Atomically add ``amount`` to a bucket and return its new value.

    Pass the request's SQLAlchemy session as ``_db`` when calling inside a request that has already
    written rows: the upsert then runs on the *same connection/transaction*, avoiding a second SQLite
    writer blocking on the request's uncommitted write lock. The request owns commit/rollback in that
    case. With no session, a short-lived session is opened and committed independently (middleware).
    """
    bucket = period_bucket(period, now)
    subject = subject or ""
    own_session = _db is None
    db = _db if _db is not None else SessionLocal()
    try:
        insert = _insert_for(db)
        values = {
            "id": new_id("uc_"), "scope": scope, "subject": subject, "metric": metric,
            "period": period, "bucket": bucket, "value": amount, "updated_at": now_iso(),
        }
        stmt = (
            insert(UsageCounter)
            .values(**values)
            .on_conflict_do_update(
                index_elements=["scope", "subject", "metric", "period", "bucket"],
                set_={"value": UsageCounter.value + amount, "updated_at": now_iso()},
            )
            .returning(UsageCounter.value)
        )
        value = db.execute(stmt).scalar_one()
        if own_session:
            db.commit()
        return int(value)
    except Exception:
        if own_session:
            db.rollback()
        raise
    finally:
        if own_session:
            db.close()


def current(scope: str, subject: str, metric: str, period: str, *, now: float | None = None, _db=None) -> int:
    bucket = period_bucket(period, now)
    own_session = _db is None
    db = _db if _db is not None else SessionLocal()
    try:
        value = db.scalar(
            select(UsageCounter.value).where(
                UsageCounter.scope == scope,
                UsageCounter.subject == (subject or ""),
                UsageCounter.metric == metric,
                UsageCounter.period == period,
                UsageCounter.bucket == bucket,
            )
        )
        return int(value or 0)
    finally:
        if own_session:
            db.close()


_PERIOD_SECONDS = {"minute": 60, "hour": 3600, "day": 86400}


def window_count(scope: str, subject: str, metric: str, period: str = "minute",
                 buckets: int = 5, now: float | None = None) -> int:
    """Sum the current bucket and the previous ``buckets - 1`` buckets.

    Used for durable sliding-ish windows such as the five-minute login-failure throttle.
    """
    step = _PERIOD_SECONDS.get(period, 60)
    ts = time.time() if now is None else float(now)
    total = 0
    for offset in range(max(1, buckets)):
        total += current(scope, subject, metric, period, now=ts - offset * step)
    return total


def clear_metric(scope: str, subject: str, metric: str) -> None:
    """Delete every bucket of one counter series (e.g. after a successful sign-in)."""
    with SessionLocal() as db:
        db.query(UsageCounter).filter(
            UsageCounter.scope == scope,
            UsageCounter.subject == (subject or ""),
            UsageCounter.metric == metric,
        ).delete(synchronize_session=False)
        db.commit()


def rate_decision(*, scope: str, subject: str, limit: int, period: str = "minute",
                  metric: str = "requests", now: float | None = None) -> tuple[bool, int, int]:
    """Increment a rate bucket and decide. Returns (allowed, count, retry_after).

    A non-positive limit disables the check without writing anything.
    """
    try:
        limit = int(limit or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        return True, 0, 0
    count = bump(scope, subject, metric, period, 1, now=now)
    if count > limit:
        return False, count, retry_after_seconds(period, now)
    return True, count, 0


def enforce_quota(*, scope: str, subject: str, metric: str, limit: int, period: str = "day",
                  amount: int = 1, label: str = "usage", _db=None) -> int:
    """Atomic cumulative quota. Raises 429 once the bucket exceeds ``limit``."""
    try:
        limit = int(limit or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        return 0
    used = bump(scope, subject, metric, period, amount, _db=_db)
    if used > limit:
        raise QuotaExceeded(
            f"{label} limit reached for this workspace ({limit} per {period}). "
            "The counter resets automatically, or start a fresh demonstration workspace.",
            retry_after=retry_after_seconds(period),
        )
    return used


# ---------------------------------------------------------------------------
# Concurrency leases
# ---------------------------------------------------------------------------

_key_locks: dict[str, threading.Lock] = {}
_key_locks_guard = threading.Lock()


def _key_lock(key: str) -> threading.Lock:
    with _key_locks_guard:
        lock = _key_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _key_locks[key] = lock
        return lock


def acquire_slot(*, scope: str, subject: str, metric: str, limit: int,
                 ttl_seconds: int = 300) -> str | None:
    """Acquire a concurrency slot. Returns an owner token, or None when at capacity.

    Expired leases are removed first, so a crashed holder releases automatically.
    """
    try:
        limit = int(limit or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        return None
    subject = subject or ""
    with _key_lock(f"{scope}|{subject}|{metric}"):
        now = time.time()
        with SessionLocal() as db:
            db.query(UsageLease).filter(
                UsageLease.scope == scope,
                UsageLease.subject == subject,
                UsageLease.metric == metric,
                UsageLease.expires_at < now,
            ).delete(synchronize_session=False)
            active = db.scalar(
                select(func.count())
                .select_from(UsageLease)
                .where(
                    UsageLease.scope == scope,
                    UsageLease.subject == subject,
                    UsageLease.metric == metric,
                    UsageLease.expires_at >= now,
                )
            )
            if int(active or 0) >= limit:
                db.commit()
                return None
            owner = new_id("lease_")
            db.add(UsageLease(
                id=new_id("ul_"), scope=scope, subject=subject, metric=metric,
                owner=owner, acquired_at=now, expires_at=now + ttl_seconds,
            ))
            db.commit()
            return owner


def release_slot(owner: str | None) -> None:
    if not owner:
        return
    try:
        with SessionLocal() as db:
            db.query(UsageLease).filter(UsageLease.owner == owner).delete(synchronize_session=False)
            db.commit()
    except Exception:
        # Releasing a slot is best-effort; its TTL guarantees eventual release.
        pass


# ---------------------------------------------------------------------------
# Kill switch and hosted-model governance
# ---------------------------------------------------------------------------

def kill_switch_on() -> bool:
    """True when hosted inference must not be used (environment or durable admin switch)."""
    if getattr(settings, "hosted_kill_switch", False):
        return True
    try:
        with SessionLocal() as db:
            row = db.get(UsageSetting, KILL_SWITCH_KEY)
            return bool(row and row.value == "1")
    except Exception:
        # A missing/locked settings table must not take down deterministic flows.
        return False


def set_kill_switch(enabled: bool) -> bool:
    with SessionLocal() as db:
        row = db.get(UsageSetting, KILL_SWITCH_KEY)
        if row is None:
            db.add(UsageSetting(key=KILL_SWITCH_KEY, value="1" if enabled else "0",
                                updated_at=now_iso()))
        else:
            row.value = "1" if enabled else "0"
            row.updated_at = now_iso()
        db.commit()
    return enabled


def prepare_hosted_call(org_id: str) -> dict:
    """Govern one logical hosted model call.

    Returns ``{"proceed": bool, "reason": str, "lease": owner|None}``. Callers that
    receive ``proceed=False`` should restrict the provider chain to local/offline
    providers (or raise the returned reason), mirroring the existing fallback path.
    Call counters are incremented here, before the request, so concurrent calls
    cannot race past a daily ceiling.
    """
    org = org_id or "unscoped"
    if kill_switch_on():
        return {"proceed": False, "reason": "hosted inference is disabled by the emergency kill switch", "lease": None}

    global_limit = settings.llm_daily_calls
    if global_limit and global_limit > 0:
        used = bump("global", "global", "model_calls", "day", 1)
        if used > global_limit:
            return {"proceed": False, "reason": "global daily hosted-model call budget exhausted", "lease": None}

    tenant_limit = settings.tenant_daily_model_calls
    if tenant_limit and tenant_limit > 0:
        used = bump("tenant", org, "model_calls", "day", 1)
        if used > tenant_limit:
            return {"proceed": False, "reason": "workspace daily hosted-model call budget exhausted", "lease": None}

    global_tokens = settings.global_daily_tokens
    if global_tokens and global_tokens > 0 and current("global", "global", "model_tokens", "day") >= global_tokens:
        return {"proceed": False, "reason": "global daily hosted-model token budget exhausted", "lease": None}

    tenant_tokens = settings.tenant_daily_tokens
    if tenant_tokens and tenant_tokens > 0 and current("tenant", org, "model_tokens", "day") >= tenant_tokens:
        return {"proceed": False, "reason": "workspace daily hosted-model token budget exhausted", "lease": None}

    concurrency = settings.max_concurrent_model_calls
    lease = acquire_slot(scope="global", subject="global", metric="model_concurrency",
                         limit=concurrency, ttl_seconds=300)
    if concurrency and concurrency > 0 and lease is None:
        return {"proceed": False, "reason": "hosted model concurrency limit reached; retry shortly", "lease": None}

    return {"proceed": True, "reason": "", "lease": lease}


def record_model_tokens(org_id: str, total_tokens: int, _db=None) -> None:
    total = int(total_tokens or 0)
    if total <= 0:
        return
    try:
        bump("global", "global", "model_tokens", "day", total, _db=_db)
        if org_id:
            bump("tenant", org_id, "model_tokens", "day", total, _db=_db)
    except Exception:
        # Token accounting must never break a completed model call; LLMInvocation is the durable record.
        pass


def usage_snapshot(org_id: str | None = None) -> dict:
    """Current-day usage for the admin/operations view."""
    def row(scope: str, subject: str) -> dict:
        return {
            "model_calls_today": current(scope, subject, "model_calls", "day"),
            "model_tokens_today": current(scope, subject, "model_tokens", "day"),
            "requests_this_minute": current(scope, subject, "requests", "minute"),
        }

    with SessionLocal() as db:
        active_leases = db.scalar(
            select(func.count()).select_from(UsageLease).where(UsageLease.expires_at >= time.time())
        )
    return {
        "global": row("global", "global"),
        "tenant": row("tenant", org_id) if org_id else None,
        "active_model_leases": int(active_leases or 0),
        "kill_switch": kill_switch_on(),
        "limits": {
            "rate_per_minute_per_ip": settings.rate_limit_per_minute,
            "rate_per_minute_per_session": settings.session_rate_per_minute,
            "global_daily_model_calls": settings.llm_daily_calls,
            "tenant_daily_model_calls": settings.tenant_daily_model_calls,
            "global_daily_tokens": settings.global_daily_tokens,
            "tenant_daily_tokens": settings.tenant_daily_tokens,
            "max_concurrent_model_calls": settings.max_concurrent_model_calls,
            "assessment_daily": settings.assessment_daily_limit,
            "upload_daily": settings.upload_daily_limit,
            "upload_bytes_daily": settings.upload_bytes_daily_limit,
            "max_active_campaigns": settings.max_active_campaigns,
            "demo_workspace_ttl_hours": settings.demo_workspace_ttl_hours,
        },
    }


def reset_runtime_state() -> None:
    """Test helper: clear counters, leases and runtime settings."""
    with SessionLocal() as db:
        db.query(UsageCounter).delete(synchronize_session=False)
        db.query(UsageLease).delete(synchronize_session=False)
        db.query(UsageSetting).delete(synchronize_session=False)
        db.commit()
