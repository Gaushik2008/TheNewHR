"""Trace events for Future AGI Observe, with local operation as the default.

Every event passes one redaction step and is kept in a small in-process buffer so the
observability screen and the tests can show exactly what would be exported. With
``FI_API_KEY`` and ``FI_SECRET_KEY`` set, the same events are also sent as spans through the
official ``fi_instrumentation`` SDK. Without keys nothing leaves the process.

Cloud export was first run on 2026-12-26: the collector accepted the spans (HTTP 200). Whether they are
visible in the dashboard is for a person to confirm; ``scripts/verify_future_agi_cloud.py`` is the check.
"""
from __future__ import annotations

import os
import re
import time
from collections import deque
from functools import lru_cache
from typing import Any

KINDS = ("agent", "tool", "evaluation", "guardrail", "llm", "retry", "self_correction", "human_gate")
# Only these attribute names may leave the process. No resume text, email body, name or address.
ALLOWED = {
    "agent", "tool", "task_type", "attempt", "attempts", "status", "campaign_id", "run_id", "workflow_id",
    "evaluator", "mode", "passed", "score", "subject_type", "blocked_by", "provider", "model", "purpose",
    "latency_ms", "prompt_tokens", "completion_tokens", "cost_usd", "fallback_used", "error_type", "reason_code",
}
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_buffer: deque[dict] = deque(maxlen=500)
_dropped = {"attributes": 0}


def redact(attributes: dict[str, Any] | None) -> dict[str, Any]:
    """Keep allow-listed, short, scalar attributes; drop everything else and anything that looks like an email."""
    safe: dict[str, Any] = {}
    for key, value in (attributes or {}).items():
        if isinstance(value, (list, tuple)):
            value = ",".join(str(v) for v in value)[:120]
        if key not in ALLOWED or not isinstance(value, (int, float, bool, str)) or len(str(value)) > 120 \
                or (isinstance(value, str) and _EMAIL.search(value)):
            _dropped["attributes"] += 1
            continue
        safe[key] = value
    return safe


def config_status(env: dict | None = None) -> dict:
    env = os.environ if env is None else env
    key, secret = bool(env.get("FI_API_KEY")), bool(env.get("FI_SECRET_KEY"))
    problems = []
    if key != secret:
        problems.append("Set both FI_API_KEY and FI_SECRET_KEY; only one is present.")
    try:
        import fi_instrumentation  # noqa: F401
        sdk = True
    except Exception:
        sdk = False
        problems.append("The fi-instrumentation-otel package is not installed.")
    enabled = key and secret and sdk
    return {
        "sdk_installed": sdk, "api_key_present": key, "secret_key_present": secret,
        "project_name": env.get("FI_PROJECT_NAME", "TheNewHR"),
        "export": "cloud" if enabled else "offline",
        "detail": ("Events are exported to Future AGI Observe." if enabled else
                   "Offline: events stay in this process. Nothing is sent to Future AGI."),
        "problems": problems,
        # True only when someone has checked the dashboard and set it; the application cannot see the dashboard.
        "cloud_verified": str(env.get("THENEWHR_FI_CLOUD_VERIFIED", "")).lower() in {"1", "true", "yes"},
    }


@lru_cache(maxsize=1)
def _provider():
    if config_status()["export"] != "cloud":
        return None
    try:  # pragma: no cover - needs cloud credentials
        from fi_instrumentation import register
        from fi_instrumentation.fi_types import ProjectType
        return register(project_name=config_status()["project_name"], project_type=ProjectType.OBSERVE)
    except Exception:
        return None


def emit(kind: str, name: str, attributes: dict[str, Any] | None = None) -> dict:
    """Record one trace event. Never raises: tracing must not break recruitment work."""
    event = {"kind": kind if kind in KINDS else "agent", "name": str(name)[:120], "at": time.time(),
             "attributes": redact(attributes), "exported": False}
    try:
        provider = _provider()
        if provider is not None:  # pragma: no cover - needs cloud credentials
            with provider.get_tracer("thenewhr").start_as_current_span(f"thenewhr.{event['kind']}.{event['name']}") as span:
                span.set_attributes({f"thenewhr.{k}": v for k, v in event["attributes"].items()})
            event["exported"] = True
    except Exception:
        event["exported"] = False
    _buffer.append(event)
    return event


def recent(limit: int = 100, kind: str = "") -> list[dict]:
    events = [e for e in _buffer if not kind or e["kind"] == kind]
    return list(reversed(events))[:limit]


def summary() -> dict:
    counts = {kind: 0 for kind in KINDS}
    for event in _buffer:
        counts[event["kind"]] += 1
    return {"config": config_status(), "buffered_events": len(_buffer), "by_kind": counts,
            "exported_events": sum(1 for e in _buffer if e["exported"]), "attributes_dropped_by_redaction": _dropped["attributes"],
            "allowed_attributes": sorted(ALLOWED),
            "redaction": "Allow-listed scalar attributes of at most 120 characters. No resume text, message body, "
                         "candidate name or email address is ever attached to an event."}


def reset() -> None:
    _buffer.clear()
    _dropped["attributes"] = 0
