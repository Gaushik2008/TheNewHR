"""Future AGI integration.

Local evaluation uses the official ``fi.evals.evaluate`` API with ``engine="local"``.
Cloud Observe spans are enabled only when FI_API_KEY and FI_SECRET_KEY are set.
Only sanitized metadata (ids, counts, outcomes) is attached to spans.
"""
from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy.orm import Session

from . import observability
from .config import settings
from .models import EvaluationResult
from .utils import dumps, new_id, now_iso

try:  # Official Future AGI evaluation SDK
    import os as _os
    # Default: off in production, on elsewhere. Set THENEWHR_FI_LOCAL_EVALS=1 to use the SDK evaluators in production.
    if _os.getenv("THENEWHR_FI_LOCAL_EVALS", "0" if _os.getenv("THENEWHR_ENV", "").lower() == "production" else "1") == "0":
        # Isolation switch: the SDK's evaluate() loads LiteLLM (open advisories, see SECURITY.md). With it off the
        # same checks run on the built-in evaluators and LiteLLM is never imported into this process.
        raise ImportError("Future AGI local evaluators are switched off")
    from fi.evals import evaluate as _fi_evaluate  # type: ignore

    FI_EVALS_AVAILABLE = True
except Exception:  # pragma: no cover - optional dependency guard
    _fi_evaluate = None
    FI_EVALS_AVAILABLE = False

_observe_provider = None
_observe_checked = False


@lru_cache(maxsize=1)
def observe_provider():
    """Register the Future AGI Observe provider once, only when credentials exist."""
    global _observe_provider, _observe_checked
    if _observe_checked:
        return _observe_provider
    _observe_checked = True
    if not settings.future_agi_observe:
        return None
    try:  # pragma: no cover - needs cloud credentials
        from fi_instrumentation import register  # type: ignore
        from fi_instrumentation.fi_types import ProjectType  # type: ignore

        _observe_provider = register(project_name="TheNewHR", project_type=ProjectType.OBSERVE)
    except Exception:
        _observe_provider = None
    return _observe_provider


@contextmanager
def observe_span(name: str, attributes: dict[str, Any] | None = None):
    """Sanitized Observe span. Falls back to a no-op context manager locally."""
    provider = observe_provider()
    if provider is None:
        yield None
        return
    span = provider.get_tracer("thenewhr").start_as_current_span(
        name, record_exception=False, set_status_on_exception=False
    )
    with span as active:  # pragma: no cover - needs cloud credentials
        if attributes and active is not None:
            safe = {
                k: v
                for k, v in attributes.items()
                if isinstance(v, (int, float, bool, str)) and len(str(v)) <= 120
            }
            active.set_attributes(safe)
        yield active


def evaluate_equals(output: str, expected: str) -> dict[str, Any]:
    """Exact comparison through Future AGI's local evaluator (official SDK)."""
    if FI_EVALS_AVAILABLE:
        try:
            result = _fi_evaluate(
                "equals", engine="local", output=str(output), expected_output=str(expected)
            )
            return {
                "evaluator": "future_agi.local.equals",
                "mode": "local",
                "passed": bool(result.passed) and str(output) == str(expected),
                "score": float(getattr(result, "score", 0.0) or 0.0),
            }
        except Exception:
            pass
    return {
        "evaluator": "deterministic.equals",
        "mode": "local",
        "passed": str(output) == str(expected),
        "score": 1.0 if str(output) == str(expected) else 0.0,
    }


def evaluate_is_json(output: str) -> dict[str, Any]:
    """Check that model output is valid JSON through the Future AGI local evaluator."""
    import json as _json

    if FI_EVALS_AVAILABLE:
        try:
            result = _fi_evaluate("is_json", engine="local", output=str(output))
            return {
                "evaluator": "future_agi.local.is_json",
                "mode": "local",
                "passed": bool(result.passed),
                "score": float(getattr(result, "score", 0.0) or 0.0),
            }
        except Exception:
            pass
    try:
        _json.loads(str(output))
        ok = True
    except Exception:
        ok = False
    return {"evaluator": "deterministic.is_json", "mode": "local", "passed": ok,
            "score": 1.0 if ok else 0.0}


def evaluate_contains(output: str, expected: str) -> dict[str, Any]:
    if FI_EVALS_AVAILABLE:
        try:
            result = _fi_evaluate(
                "contains", engine="local", output=str(output), expected_output=str(expected)
            )
            return {
                "evaluator": "future_agi.local.contains",
                "mode": "local",
                "passed": bool(result.passed) and str(expected) in str(output),
                "score": float(getattr(result, "score", 0.0) or 0.0),
            }
        except Exception:
            pass
    ok = str(expected) in str(output)
    return {
        "evaluator": "deterministic.contains",
        "mode": "local",
        "passed": ok,
        "score": 1.0 if ok else 0.0,
    }


def record_evaluation(
    db: Session,
    *,
    org_id: str,
    campaign_id: str = "",
    task_id: str = "",
    result: dict[str, Any],
    subject_type: str = "",
    subject_id: str = "",
    detail: dict[str, Any] | None = None,
) -> EvaluationResult:
    row = EvaluationResult(
        id=new_id(),
        org_id=org_id,
        campaign_id=campaign_id or "",
        task_id=task_id or "",
        evaluator=result.get("evaluator", "deterministic.equals"),
        mode=result.get("mode", "local"),
        subject_type=subject_type,
        subject_id=subject_id,
        score=float(result.get("score", 0.0)),
        passed=bool(result.get("passed", False)),
        detail=dumps(detail or {}),
        created_at=now_iso(),
    )
    db.add(row)
    observability.emit("evaluation", row.evaluator, {"evaluator": row.evaluator, "mode": row.mode, "passed": row.passed,
                                                      "score": row.score, "subject_type": subject_type, "campaign_id": row.campaign_id})
    return row


# ---------------------------------------------------------------------------
# Future AGI Guard (local scanners from the official SDK; no API key, no network)
# ---------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _guard_pipeline():
    try:
        from fi.evals.guardrails.scanners import (  # type: ignore
            InvisibleCharScanner, JailbreakScanner, ScannerPipeline, SecretsScanner,
        )
        return ScannerPipeline([JailbreakScanner(), InvisibleCharScanner(), SecretsScanner()])
    except Exception:  # pragma: no cover - optional dependency guard
        return None


def guard_scan(text: str) -> dict[str, Any]:
    """Screen untrusted text before it reaches a model or is credited as evidence.

    This is a second layer. The deterministic rules in ``privacy`` are enforced whether or not the SDK loads.
    """
    pipeline = _guard_pipeline()
    if pipeline is None or not (text or "").strip():
        return {"passed": True, "blocked_by": [], "engine": "unavailable" if pipeline is None else "future_agi.guardrails.local"}
    result = pipeline.scan(text)
    if not result.passed:
        observability.emit("guardrail", "blocked", {"blocked_by": list(result.blocked_by), "status": "blocked"})
    return {"passed": bool(result.passed), "blocked_by": list(result.blocked_by),
            "engine": "future_agi.guardrails.local", "latency_ms": round(result.total_latency_ms, 3)}
