"""FastAPI application: HR Command Center API, candidate portal, exams, communications and SSE events."""
from __future__ import annotations

import asyncio
import csv
import hmac
import io
import json
import logging
import os
import re
import time
from typing import Any, Optional

from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from . import comms, demo_workspace, email_providers, evalsuite, exams, gd, github as github_client, interviews, llm, memory as agent_memory, models, observability, orchestration as orch, planner, rubric, sandbox, screening, usage, workflow
from .config import settings
from .db import SessionLocal, get_db, init_db
from .documents import parse_document, safe_extract_zip
from .config import production_config_errors
from .evaluation import FI_EVALS_AVAILABLE, guard_scan
from .models import (
    AgentRun, AgentTask, Application, AssessmentBlueprint, AssessmentResult, Campaign, Candidate, DiscussionGroup, DiscussionMember, DiscussionSession, EmailMessage, EmailThread,
    Examination, ExaminationSession, HumanReview, Notification, PublicSourceObservation,
    Question, ResumeDocument,
)
from .security import (
    Principal, audit, create_token, current_principal, get_user_by_email, invalidate_sessions, login_failed,
    login_succeeded, login_throttle, rate_identity, require_candidate, require_hr, revoke_token, totp_secret,
    totp_valid, valid_email, verify_password,
)
from .utils import dumps, loads, new_id, now_iso, truncate

app = FastAPI(title="TheNewHR API", version="0.2.0", docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.on_event("startup")
def _startup() -> None:
    problems = production_config_errors()
    if problems:  # refuse to start rather than run production with demo or default settings
        raise RuntimeError("Unsafe production configuration: " + " ".join(problems))
    init_db()
    with SessionLocal() as db:  # runs the previous process left open are closed, never replayed
        orch.recover_interrupted_runs(db)
        orch.enforce_retention(db, settings.retention_days)
        db.commit()
    if settings.public_demo:
        import secrets

        from .seed import DEMO_ORG, ensure_demo_users

        # Remove workspaces whose TTL elapsed while the process was stopped.
        try:
            demo_workspace.purge_expired()
        except Exception:  # cleanup must not block startup; the next start retries
            logging.getLogger("thenewhr.demo").exception("startup demo cleanup failed")

        with SessionLocal() as db:
            # A public demo may hold the shared template org and many isolated visitor
            # workspaces, all flagged synthetic. It must never hold a real organisation.
            real_orgs = db.scalar(
                select(func.count()).select_from(models.Organization).where(
                    models.Organization.name != DEMO_ORG,
                    models.Organization.is_demo.isnot(True),
                )
            )
            if real_orgs:  # never open a database that holds a real organisation to anonymous visitors
                raise RuntimeError("THENEWHR_PUBLIC_DEMO refuses to start: this database holds a non-synthetic organisation.")
            template = db.scalar(select(models.Organization).where(models.Organization.name == DEMO_ORG))
            if template is not None and not template.is_demo:
                template.is_demo = True
            ensure_demo_users(db, password=secrets.token_urlsafe(32))  # nobody knows it; entry is /api/auth/demo-login
            db.commit()
    elif settings.demo_mode:
        from .seed import ensure_demo_users

        with SessionLocal() as db:
            ensure_demo_users(db)
            db.commit()
    elif os.getenv("THENEWHR_ENV", "development").lower() == "production":
        from .seed import ensure_production_admin

        with SessionLocal() as db:
            ensure_production_admin(db)
            db.commit()


_access_log = logging.getLogger("thenewhr.access")
# Closed in the public demonstration: they would lock other visitors out, delete data or reach outside.
PUBLIC_DEMO_BLOCKED = re.compile(r"^/api/(auth/mfa/|auth/logout-all$|admin/|candidates/[^/]+/erase$|integrations/|llm/test$|campaigns/[^/]+/emails/poll$)")


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    return header.split(" ", 1)[1].strip() if header.lower().startswith("bearer ") else ""


def _refuse(request: Request) -> tuple[int, str, dict | None] | None:
    """Durable per-address and per-account request limits, plus public-demo route closures.

    Counters are atomic rows in the application database (see :mod:`thenewhr.usage`),
    so a restart or a freshly issued token does not reset them. The account bucket is
    keyed by the stable user id, not the token jti, so signing in again cannot bypass it.
    """
    path = request.url.path
    if not path.startswith("/api/") or path == "/api/live":
        return None
    if settings.public_demo and request.method != "GET" and PUBLIC_DEMO_BLOCKED.match(path):
        return 403, "This action is switched off in the public demonstration.", None

    ip = _client_ip(request)
    ip_limit = settings.rate_limit_per_minute
    if ip_limit:
        allowed, _count, retry = usage.rate_decision(scope="ip", subject=ip, limit=ip_limit)
        if not allowed:
            return 429, "Too many requests from this address. Wait a minute and try again.", {"Retry-After": str(retry)}

    session_limit = settings.session_rate_per_minute
    if session_limit:
        account = rate_identity(_bearer_token(request))
        if account:
            allowed, _count, retry = usage.rate_decision(
                scope="session", subject=account, limit=session_limit)
            if not allowed:
                return 429, "Too many requests for this session. Slow down and try again shortly.", {"Retry-After": str(retry)}
    return None


@app.middleware("http")
async def _structured_access_log(request: Request, call_next):
    """One JSON line per request. No query string, body, token or personal data is logged."""
    started = time.perf_counter()
    status = 500
    try:
        # The limiter does synchronous database work; keep it off the event loop.
        refusal = await run_in_threadpool(_refuse, request)
        if refusal:
            code, detail, headers = refusal
            response = JSONResponse(status_code=code, content={"detail": detail}, headers=headers)
        else:
            response = await call_next(request)
        status = response.status_code
        return response
    finally:
        _access_log.info(json.dumps({
            "ts": now_iso(), "method": request.method, "path": request.url.path, "status": status,
            "ms": round((time.perf_counter() - started) * 1000, 1),
        }))


@app.exception_handler(ValueError)
async def _value_error_handler(_request: Request, exc: ValueError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------

class LoginBody(BaseModel):
    email: str
    password: str
    otp: str = ""


class OtpBody(BaseModel):
    code: str


class CandidateLoginBody(BaseModel):
    email: str
    reference: str


class ParseCampaignBody(BaseModel):
    text: str


class CampaignBody(BaseModel):
    name: Optional[str] = None
    company_name: Optional[str] = None
    job_title: Optional[str] = None
    description: Optional[str] = None
    openings: Optional[int] = None
    required_skills: Optional[list[str]] = None
    preferred_skills: Optional[list[str]] = None
    qualifications: Optional[list[str]] = None
    application_deadline: Optional[str] = None
    stages: Optional[list[str]] = None
    config: Optional[dict] = None
    source_text: Optional[str] = None


class ReviewBody(BaseModel):
    stage: str
    decision: str
    note: str = ""
    confirm: bool = False


class GenerateBody(BaseModel):
    kind: str
    demo_fault: bool = False


class InviteBody(BaseModel):
    confirm: bool = True


class GdCreateBody(BaseModel):
    scheduled_at: Optional[str] = None


class FinalizeBody(BaseModel):
    confirm: bool = True


class InboundBody(BaseModel):
    from_email: str
    subject: str = ""
    body: str
    in_reply_to: str = ""
    references: str = ""
    provider_message_id: str = ""


class AnswerBody(BaseModel):
    question_id: str
    answer: Any = None
    marked_for_review: bool = False


class IntegrityBody(BaseModel):
    event_type: str
    detail: dict | None = None


class CodeRunBody(BaseModel):
    question_id: str
    language: str = "python"
    code: str
    custom_input: str = ""


class CodeSubmitBody(BaseModel):
    question_id: str
    language: str = "python"
    code: str


class GdMessageBody(BaseModel):
    text: str


class GdSignalBody(BaseModel):
    to: str = ""
    kind: str
    payload: dict = {}


class GdConsentBody(BaseModel):
    consented: bool = False


class GdTurnBody(BaseModel):
    candidate_id: str = ""
    action: str = "raise"  # raise | lower | grant | release


class GdFollowupBody(BaseModel):
    use_llm: bool = False


class RegradeBody(BaseModel):
    corrected_keys: dict
    reason: str


class AccommodationBody(BaseModel):
    extra_minutes: int = 0


class ObjectiveBody(BaseModel):
    objective: str = ""
    config: Optional[dict] = None
    stages: Optional[list[str]] = None
    use_llm: Optional[bool] = None


class WorkspaceRunBody(BaseModel):
    use_llm: Optional[bool] = None


class LLMTestBody(BaseModel):
    prompt: str = "Return strict JSON: {\"ok\": true}"
    provider_chain: Optional[list[str]] = None


class GithubTestBody(BaseModel):
    handle: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _campaign(db: Session, campaign_id: str, principal: Principal) -> Campaign:
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.org_id != principal.org_id or principal.kind != "user":
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return campaign


def _application(db: Session, application_id: str, principal: Principal) -> Application:
    application = db.get(Application, application_id)
    if not application or application.org_id != principal.org_id or principal.kind != "user":
        raise HTTPException(status_code=404, detail="Application not found.")
    return application


def _enforce_campaign_cap(db: Session, org_id: str) -> None:
    """Bound how many non-terminal campaigns one workspace may hold at once."""
    limit = settings.max_active_campaigns
    if not limit:
        return
    active = db.scalar(
        select(func.count()).select_from(Campaign).where(
            Campaign.org_id == org_id, Campaign.state.notin_(["completed", "cancelled"])))
    if int(active or 0) >= limit:
        raise usage.QuotaExceeded(
            f"Active campaign limit reached ({limit}). Complete or cancel an existing campaign before creating another.")


def _guard_file_upload(db: Session, org_id: str, file_count: int = 1) -> None:
    """Durable per-workspace upload count and daily-byte pre-check.

    Uses the request session so the counter shares the request transaction (and its SQLite connection)
    rather than opening a second writer against uncommitted work.
    """
    if file_count <= 0:
        return
    usage.enforce_quota(
        scope="tenant", subject=org_id, metric="uploads",
        limit=settings.upload_daily_limit, amount=file_count, label="Daily file upload", _db=db)
    byte_limit = settings.upload_bytes_daily_limit
    if byte_limit and usage.current("tenant", org_id, "upload_bytes", "day", _db=db) >= byte_limit:
        raise usage.QuotaExceeded("Daily uploaded-data limit reached. The counter resets automatically.")


def _record_upload_bytes(db: Session, org_id: str, application_id: str) -> None:
    """Account the stored resume size for an application in the durable byte counter."""
    if not application_id:
        return
    try:
        db.flush()  # make the just-added ResumeDocument visible to the aggregate query
        total = db.scalar(
            select(func.coalesce(func.sum(ResumeDocument.size_bytes), 0)).where(
                ResumeDocument.application_id == application_id))
        if total:
            usage.bump("tenant", org_id, "upload_bytes", "day", int(total), _db=db)
    except Exception:
        logging.getLogger("thenewhr.usage").exception("upload byte accounting failed")


def _iso(value: Any) -> Any:

    return value


def campaign_to_dict(c: Campaign) -> dict:
    return {
        "id": c.id, "name": c.name, "company_name": c.company_name, "job_title": c.job_title,
        "description": c.description, "openings": c.openings,
        "required_skills": loads(c.required_skills, []), "preferred_skills": loads(c.preferred_skills, []),
        "qualifications": loads(c.qualifications, []), "application_deadline": c.application_deadline,
        "config": loads(c.config, {}), "plan": loads(c.plan, {}), "state": c.state,
        "created_at": c.created_at, "updated_at": c.updated_at,
    }


def application_summary(db: Session, app: Application, pre: dict | None = None) -> dict:
    """``pre`` carries rows already loaded for a whole campaign, so a list costs 4 queries, not 4 per row."""
    if pre is not None:
        candidate, campaign = pre["candidates"].get(app.candidate_id), pre["campaign"]
        ev, results = pre["evidence"].get(app.id, []), pre["results"].get(app.id, [])
        return _application_summary(app, candidate, campaign, ev, results)
    candidate = db.get(Candidate, app.candidate_id)
    campaign = db.get(Campaign, app.campaign_id)
    ev = db.scalars(select(models.EvidenceRecord).where(models.EvidenceRecord.application_id == app.id)).all()
    results = db.scalars(select(AssessmentResult).where(AssessmentResult.application_id == app.id)).all()
    return _application_summary(app, candidate, campaign, ev, results)


def _application_summary(app: Application, candidate, campaign, ev, results) -> dict:
    rows = [{"status": e.status, "quote": e.quote} for e in ev]
    cov = screening.coverage(rows) if rows else {"total": 0, "covered": 0, "ratio": 0, "evidence_found": 0,
                                                  "partial": 0, "ambiguous": 0, "requires_clarification": 0, "no_evidence": 0}
    return {
        "id": app.id, "reference": app.reference, "campaign_id": app.campaign_id,
        "campaign_title": campaign.name if campaign else "",
        "status": app.status, "source": app.source, "created_at": app.created_at, "updated_at": app.updated_at,
        "candidate": {"id": candidate.id, "name": candidate.name, "email": candidate.email, "phone": candidate.phone,
                      "accommodations": candidate.accommodations} if candidate else None,
        "coverage": cov,
        "assessments": [{"kind": r.kind, "score": r.score, "max_score": r.max_score, "graded_at": r.graded_at,
                         "status": r.status} for r in results],
    }


# ---------------------------------------------------------------------------
# Health & auth
# ---------------------------------------------------------------------------

@app.get("/api/live")
def live():
    """Liveness: the process answers. Readiness (database, sandbox) is /api/health."""
    mode = "public_demo" if settings.public_demo else "local_demo" if settings.demo_mode else "production"
    return {"status": "alive", "mode": mode}  # the sign-in page shows demo help only in a demo


@app.get("/api/ready")
def ready(db: Session = Depends(get_db)):
    """Lightweight public readiness probe: database and built UI, without provider details."""
    db.execute(text("select 1"))
    if not (settings.frontend_dist / "index.html").is_file():
        raise HTTPException(status_code=503, detail="Frontend build unavailable.")
    return {"status": "ready"}


@app.get("/api/public-config")
def public_config():
    """Expose only whether published local-demo credentials are intended to be used."""
    return {"local_demo": settings.demo_mode and not os.getenv("THENEWHR_DEMO_HR_PASSWORD"),
            "coding_disabled": settings.coding_disabled, "public_demo": settings.public_demo}


@app.get("/api/health")
def health(request: Request, db: Session = Depends(get_db)):
    db.execute(text("select 1"))
    if os.getenv("THENEWHR_ENV", "development").lower() == "production":
        try:  # in production the details below are for signed-in HR; anyone else learns only that it is up
            require_hr(current_principal(request, db))
        except HTTPException:
            return {"status": "ok"}
    return {
        "status": "ok",
        "version": app.version,
        "future_agi": {"local_evaluation_sdk": FI_EVALS_AVAILABLE, "observe_configured": settings.future_agi_observe,
                       "guard": guard_scan("health check")["engine"]},
        "email_mode": "smtp" if settings.smtp_enabled else "simulated_outbox",
        "llm_provider": settings.llm_provider,
        "llm": llm.provider_status(),
        "sandbox_languages": sandbox.available_languages(),
        "sandbox": sandbox.isolation_status(),
        "language_isolation": sandbox.isolation_status()["detail"],
    }


def _login_key(request: Request, account: str) -> str:
    return f"{request.client.host if request.client else 'unknown'}|{account.strip().lower()}"


@app.post("/api/auth/login")
def login(body: LoginBody, request: Request, db: Session = Depends(get_db)):
    key = _login_key(request, body.email)
    login_throttle(key)
    user = get_user_by_email(db, body.email)
    if not user or not verify_password(body.password, user.password_hash):
        login_failed(key)
        raise HTTPException(status_code=401, detail="Email or password is incorrect.")
    mfa = db.get(models.UserMfa, user.id)
    if mfa and mfa.enabled and not totp_valid(mfa.secret, body.otp):
        login_failed(key)  # a wrong or missing code counts as a failed attempt
        raise HTTPException(status_code=401, detail="A valid authenticator code is required.",
                            headers={"X-MFA-Required": "totp"})
    login_succeeded(key)
    token = create_token({"kind": "user", "sub": user.id, "role": user.role, "org_id": user.org_id})
    return {"token": token, "user": {"id": user.id, "email": user.email, "name": user.display_name,
                                     "role": user.role, "org_id": user.org_id}}


@app.post("/api/auth/demo-login")
def demo_login(request: Request, response: Response, db: Session = Depends(get_db)):
    """Public demonstration entry: an isolated synthetic workspace per visitor.

    A returning browser presents the opaque workspace token (httpOnly cookie or the
    ``X-Demo-Token`` header) and resumes the same private workspace. A new visitor
    gets a freshly provisioned organisation seeded with synthetic data. Visitors
    never share an organisation, so they cannot see each other's campaigns,
    candidates, assessments, communications or traces.
    """
    if not settings.public_demo:
        raise HTTPException(status_code=404, detail="Not found.")

    resume_token = request.cookies.get("thenewhr_demo") or request.headers.get("x-demo-token", "").strip()
    resumed = demo_workspace.resume_workspace(db, resume_token) if resume_token else None
    if resumed is not None:
        workspace, user = resumed
        raw_token = resume_token
    else:
        # Bound workspace creation per address so repeated demo-login calls cannot
        # manufacture unlimited tenants (the per-account bucket does not exist pre-login).
        allowed, _count, retry = usage.rate_decision(
            scope="ip", subject=_client_ip(request),
            limit=settings.demo_workspaces_per_ip_hour, period="hour", metric="workspaces")
        if not allowed:
            raise usage.QuotaExceeded(
                "Too many demonstration workspaces were created from this address. Try again later.",
                retry_after=retry)
        workspace, user, raw_token = demo_workspace.create_workspace(db)

    token = create_token({
        "kind": "user", "sub": user.id, "role": user.role, "org_id": user.org_id,
        "demo_ws": workspace.id,
    })
    response.set_cookie(
        "thenewhr_demo", raw_token,
        max_age=max(1, settings.demo_workspace_ttl_hours) * 3600,
        httponly=True, samesite="lax", path="/",
        secure=request.url.scheme == "https",
    )
    return {
        "token": token,
        "workspace_token": raw_token,
        "user": {"id": user.id, "email": user.email, "name": user.display_name,
                 "role": user.role, "org_id": user.org_id},
        "workspace": {"id": workspace.id, "expires_at": workspace.expires_at,
                      "ttl_hours": settings.demo_workspace_ttl_hours},
    }


@app.post("/api/demo/reset")
def demo_reset(request: Request, response: Response,
               principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    """Reset ONLY the caller's own demonstration workspace. Never takes an org id."""
    if not settings.public_demo:
        raise HTTPException(status_code=404, detail="Not found.")
    workspace, user, raw_token = demo_workspace.reset_workspace(db, principal.org_id)
    token = create_token({
        "kind": "user", "sub": user.id, "role": user.role, "org_id": user.org_id,
        "demo_ws": workspace.id,
    })
    response.set_cookie(
        "thenewhr_demo", raw_token,
        max_age=max(1, settings.demo_workspace_ttl_hours) * 3600,
        httponly=True, samesite="lax", path="/", secure=request.url.scheme == "https",
    )
    return {
        "token": token, "workspace_token": raw_token,
        "user": {"id": user.id, "email": user.email, "name": user.display_name,
                 "role": user.role, "org_id": user.org_id},
        "workspace": {"id": workspace.id, "expires_at": workspace.expires_at},
        "reset": True,
    }


@app.post("/api/auth/logout")
def logout(request: Request, principal: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Sign out: the presented token is revoked on the server, not just forgotten by the browser."""
    revoke_token(db, request.state.token_data)
    db.commit()
    return {"signed_out": True}


@app.post("/api/auth/logout-all")
def logout_all(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)):
    """Invalidate every session of this account, on every device."""
    invalidate_sessions(db, principal.id)
    audit(db, org_id=principal.org_id or "", actor_type=principal.kind, actor_id=principal.id, action="sessions_invalidated")
    db.commit()
    return {"signed_out_everywhere": True}


@app.post("/api/auth/mfa/setup")
def mfa_setup(principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    """Start enrolling an authenticator app. Nothing is enforced until a code is confirmed."""
    row = db.get(models.UserMfa, principal.id)
    if row and row.enabled:
        raise ValueError("An authenticator is already enabled. Disable it first.")
    secret = totp_secret()
    if row:
        row.secret = secret
    else:
        db.add(models.UserMfa(user_id=principal.id, secret=secret, enabled=False))
    db.commit()
    return {"secret": secret, "otpauth_uri": f"otpauth://totp/TheNewHR:{principal.email}?secret={secret}&issuer=TheNewHR"}


@app.post("/api/auth/mfa/confirm")
def mfa_confirm(body: OtpBody, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    row = db.get(models.UserMfa, principal.id)
    if not row or not totp_valid(row.secret, body.code):
        raise ValueError("That code is not valid. Check the authenticator app and try again.")
    row.enabled, row.confirmed_at = True, now_iso()
    audit(db, org_id=principal.org_id or "", actor_type="user", actor_id=principal.id, action="mfa_enabled")
    db.commit()
    return {"mfa_enabled": True}


@app.post("/api/auth/mfa/disable")
def mfa_disable(body: OtpBody, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    row = db.get(models.UserMfa, principal.id)
    if not row or not row.enabled or not totp_valid(row.secret, body.code):
        raise ValueError("A valid authenticator code is required to turn this off.")
    db.delete(row)
    audit(db, org_id=principal.org_id or "", actor_type="user", actor_id=principal.id, action="mfa_disabled")
    db.commit()
    return {"mfa_enabled": False}


@app.post("/api/admin/retention/run")
def run_retention(principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    """Blank stored resume text older than the retention period. Also runs at every start."""
    if principal.role != "hr_admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    purged = orch.enforce_retention(db, settings.retention_days)
    audit(db, org_id=principal.org_id or "", actor_type="user", actor_id=principal.id, action="retention_enforced",
          detail={"documents": purged, "days": settings.retention_days})
    db.commit()
    return {"documents_purged": purged, "retention_days": settings.retention_days}


class KillSwitchBody(BaseModel):
    enabled: bool


@app.get("/api/admin/usage")
def admin_usage(principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    """Durable usage counters and active limits for the administrator."""
    if principal.role != "hr_admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    return usage.usage_snapshot(principal.org_id)


@app.post("/api/admin/llm/kill-switch")
def admin_llm_kill_switch(body: KillSwitchBody, principal: Principal = Depends(require_hr),
                          db: Session = Depends(get_db)):
    """Emergency stop for hosted inference. Durable across restarts; deterministic rules keep working."""
    if principal.role != "hr_admin":
        raise HTTPException(status_code=403, detail="Administrator access required.")
    usage.set_kill_switch(body.enabled)
    audit(db, org_id=principal.org_id or "", actor_type="user", actor_id=principal.id,
          action="hosted_inference_kill_switch", detail={"enabled": body.enabled})
    db.commit()
    return {"kill_switch": body.enabled, "hosted_inference": "disabled" if body.enabled else "enabled"}


@app.post("/api/auth/candidate-login")
def candidate_login(body: CandidateLoginBody, request: Request, db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    ref = body.reference.strip().upper()
    key = _login_key(request, email)  # the reference is short, so guesses per email are limited
    login_throttle(key)
    app_row = db.scalar(select(Application).where(Application.reference == ref))
    candidate = db.get(Candidate, app_row.candidate_id) if app_row else None
    if not candidate or candidate.email != email:
        login_failed(key)
        raise HTTPException(status_code=401, detail="Email or application reference is incorrect.")
    login_succeeded(key)
    token = create_token({"kind": "candidate", "sub": candidate.id, "role": "candidate", "org_id": candidate.org_id})
    return {"token": token, "candidate": {"id": candidate.id, "name": candidate.name, "email": candidate.email}}


@app.get("/api/auth/me")
def me(principal: Principal = Depends(current_principal)):
    return {"kind": principal.kind, "id": principal.id, "name": principal.name, "email": principal.email,
            "role": principal.role, "org_id": principal.org_id, "candidate_id": principal.candidate_id}


# ---------------------------------------------------------------------------
# HR: overview and campaigns
# ---------------------------------------------------------------------------

@app.get("/api/overview")
def overview(principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    return orch.org_overview(db, principal.org_id)


@app.get("/api/agents")
def agents(_principal: Principal = Depends(require_hr)):
    from .agents import AGENT_REGISTRY

    return {"agents": list(AGENT_REGISTRY.values())}


@app.post("/api/campaigns/parse")
def parse_campaign(body: ParseCampaignBody, _principal: Principal = Depends(require_hr)):
    return orch.parse_campaign_text(body.text)


@app.post("/api/campaigns")
def create_campaign(body: CampaignBody, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    _enforce_campaign_cap(db, principal.org_id)
    campaign = orch.create_campaign(db, org_id=principal.org_id, user_id=principal.id, payload=body.model_dump())
    db.commit()
    return campaign_to_dict(campaign)


@app.get("/api/campaigns")
def list_campaigns(principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    rows = db.scalars(select(Campaign).where(Campaign.org_id == principal.org_id).order_by(Campaign.created_at.desc())).all()
    return {"campaigns": [campaign_to_dict(c) for c in rows]}


@app.get("/api/campaigns/{campaign_id}")
def get_campaign(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    return campaign_overview_full(db, campaign)


def campaign_overview_full(db: Session, campaign: Campaign) -> dict:
    base = orch.campaign_overview(db, campaign)
    base["requirements"] = [
        {"id": r.id, "text": r.text, "skill": r.skill, "kind": r.kind}
        for r in db.scalars(select(models.CampaignRequirement).where(models.CampaignRequirement.campaign_id == campaign.id)).all()
    ]
    base["messages"] = messages_for_campaign(db, campaign.id, limit=100)  # the full list is /communications
    base["notifications"] = notifications_for_campaign(db, campaign.id)
    return base


@app.patch("/api/campaigns/{campaign_id}")
def edit_campaign(campaign_id: str, body: CampaignBody, principal: Principal = Depends(require_hr),
                  db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    orch.update_campaign(db, campaign, body.model_dump(exclude_none=True), principal.id)
    db.commit()
    return campaign_to_dict(campaign)


@app.post("/api/campaigns/{campaign_id}/activate")
def activate(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    out = orch.activate_campaign(db, campaign, principal.id)
    db.commit()
    return {"campaign": campaign_to_dict(campaign), "result": out}


@app.post("/api/campaigns/{campaign_id}/pause")
def pause(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    if campaign.state in {"completed", "cancelled"}:
        raise ValueError("The campaign cannot be paused from this state.")
    previous = campaign.state
    orch.set_campaign_state(db, campaign, "paused", principal.id, "campaign_paused")
    meta = loads(campaign.plan, {}) or {}
    meta["paused_from"] = previous
    campaign.plan = dumps(meta)
    db.commit()
    return campaign_to_dict(campaign)


@app.post("/api/campaigns/{campaign_id}/resume")
def resume(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    if campaign.state != "paused":
        raise ValueError("Only paused campaigns can be resumed.")
    meta = loads(campaign.plan, {}) or {}
    previous = meta.get("paused_from") or "draft"
    if previous == "paused":
        previous = "draft"
    campaign.state = previous
    campaign.updated_at = now_iso()
    audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
          action="campaign_resumed", entity_type="campaign", entity_id=campaign.id, detail={"state": previous})
    db.commit()
    return campaign_to_dict(campaign)


@app.post("/api/campaigns/{campaign_id}/cancel")
def cancel(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    if campaign.state == "completed":
        raise ValueError("Completed campaigns cannot be cancelled.")
    orch.set_campaign_state(db, campaign, "cancelled", principal.id, "campaign_cancelled")
    db.commit()
    return campaign_to_dict(campaign)


@app.post("/api/campaigns/{campaign_id}/complete")
def complete(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    out = orch.complete_campaign(db, campaign, principal)
    db.commit()
    return out


@app.get("/api/campaigns/{campaign_id}/advance")
def advance(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    from .agents import SupervisorAgent

    next_step = SupervisorAgent.next_action(db, campaign)
    orch.audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
               action="supervisor_advised", entity_type="campaign", entity_id=campaign.id,
               detail={"action": next_step["action"]})
    db.commit()
    return next_step


@app.post("/api/campaigns/{campaign_id}/evidence-review")
def evidence_review(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    out = orch.run_evidence_review(db, campaign, principal.id)
    db.commit()
    return out


@app.post("/api/campaigns/{campaign_id}/invitations")
def invite(campaign_id: str, body: InviteBody, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    if not body.confirm:
        raise ValueError("Explicit authorization is required to send assessment invitations.")
    campaign = _campaign(db, campaign_id, principal)
    out = orch.invite_assessments(db, campaign, principal)
    db.commit()
    return out


@app.post("/api/campaigns/{campaign_id}/advance")
def advance_autopilot(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    """Supervisor autopilot: run routine stages up to the next human decision."""
    campaign = _campaign(db, campaign_id, principal)
    out = orch.advance_campaign(db, campaign, principal)
    db.commit()
    return out


@app.post("/api/campaigns/{campaign_id}/final-review")
def final_review(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    out = orch.compile_and_open_final_review(db, campaign, principal)
    db.commit()
    return out


@app.post("/api/campaigns/{campaign_id}/finalize")
def finalize(campaign_id: str, body: FinalizeBody, principal: Principal = Depends(require_hr),
             db: Session = Depends(get_db)):
    if not body.confirm:
        raise ValueError("Explicit confirmation is required to send outcome communications.")
    campaign = _campaign(db, campaign_id, principal)
    out = orch.finalize_selection(db, campaign, principal)
    db.commit()
    return out


# ---------------------------------------------------------------------------
# HR: candidates and applications
# ---------------------------------------------------------------------------

@app.get("/api/campaigns/{campaign_id}/applications")
def campaign_applications(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    # Deliberately not paginated yet: the HR table filters client-side. Lookups are batched instead.
    apps = db.scalars(select(Application).where(Application.campaign_id == campaign.id).order_by(Application.created_at)).all()
    pre: dict = {"campaign": campaign, "evidence": {}, "results": {}}
    pre["candidates"] = {c.id: c for c in db.scalars(
        select(Candidate).where(Candidate.id.in_(select(Application.candidate_id).where(Application.campaign_id == campaign.id)))).all()}
    for e in db.scalars(select(models.EvidenceRecord).where(models.EvidenceRecord.application_id.in_(
            select(Application.id).where(Application.campaign_id == campaign.id)))).all():
        pre["evidence"].setdefault(e.application_id, []).append(e)
    for r in db.scalars(select(AssessmentResult).where(AssessmentResult.application_id.in_(
            select(Application.id).where(Application.campaign_id == campaign.id)))).all():
        pre["results"].setdefault(r.application_id, []).append(r)
    return {"applications": [application_summary(db, a, pre) for a in apps]}


# ---------------------------------------------------------------------------
# Interviews
# ---------------------------------------------------------------------------

class AvailabilityBody(BaseModel):
    timezone: str = "UTC"
    slots: list[dict]


class InterviewBody(BaseModel):
    application_id: str
    interviewer_id: str = ""
    local_time: str
    timezone: str = "UTC"
    duration_minutes: int = 45


class RescheduleBody(BaseModel):
    local_time: str
    timezone: str = "UTC"


class FeedbackBody(BaseModel):
    scores: dict
    recommendation: str
    notes: str = ""


class NoteBody(BaseModel):
    note: str = ""


def _interview(db: Session, interview_id: str, principal: Principal) -> models.Interview:
    interview = db.get(models.Interview, interview_id)
    if not interview or interview.org_id != principal.org_id:
        raise HTTPException(status_code=404, detail="Interview not found.")
    return interview


@app.get("/api/interviews/rubric")
def interview_rubric(_principal: Principal = Depends(require_hr)):
    return {"criteria": [{"id": c, "description": d, "weight": w} for c, d, w in interviews.INTERVIEW_RUBRIC],
            "scale": "1 (not shown) to 5 (strong)", "recommendations": sorted(interviews.RECOMMENDATIONS)}


@app.put("/api/interviewers/me/availability")
def put_availability(body: AvailabilityBody, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    out = interviews.set_availability(db, db.get(models.User, principal.id), body.slots, body.timezone)
    db.commit()
    return {"availability": out}


@app.get("/api/campaigns/{campaign_id}/interviews")
def list_interviews(campaign_id: str, timezone: str = "UTC", principal: Principal = Depends(require_hr),
                    db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    rows = db.scalars(select(models.Interview).where(models.Interview.campaign_id == campaign.id)
                      .order_by(models.Interview.starts_at)).all()
    return {"interviews": [interviews.view(db, r, timezone) for r in rows], "calendar": "local_mock",
            "interviewers": [{"id": u.id, "name": u.display_name} for u in
                             db.scalars(select(models.User).where(models.User.org_id == principal.org_id)).all()]}


@app.get("/api/campaigns/{campaign_id}/interviews/slots")
def interview_slots(campaign_id: str, application_id: str, interviewer_id: str = "", duration_minutes: int = 45,
                    principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    application = db.get(Application, application_id)
    if not application or application.campaign_id != campaign.id:
        raise HTTPException(status_code=404, detail="Application not found.")
    return {"slots_utc": interviews.suggest_slots(db, interviewer_id=interviewer_id or principal.id,
                                                  candidate_id=application.candidate_id, minutes=duration_minutes)}


@app.post("/api/campaigns/{campaign_id}/interviews")
def schedule_interview(campaign_id: str, body: InterviewBody, principal: Principal = Depends(require_hr),
                       db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    application = db.get(Application, body.application_id)
    interviewer = db.get(models.User, body.interviewer_id or principal.id)
    if not application or application.campaign_id != campaign.id or not interviewer or interviewer.org_id != principal.org_id:
        raise HTTPException(status_code=404, detail="Application or interviewer not found.")
    interview = interviews.schedule(db, campaign=campaign, application=application, interviewer=interviewer,
                                    local_time=body.local_time, tz=body.timezone, minutes=body.duration_minutes,
                                    created_by=principal.id)
    audit(db, org_id=principal.org_id, actor_type="user", actor_id=principal.id, action="interview_scheduled",
          entity_type="interview", entity_id=interview.id, detail={"starts_at": interview.starts_at})
    db.commit()
    return interviews.view(db, interview, body.timezone)


@app.post("/api/interviews/{interview_id}/reschedule")
def reschedule_interview(interview_id: str, body: RescheduleBody, principal: Principal = Depends(require_hr),
                         db: Session = Depends(get_db)):
    interview = interviews.reschedule(db, _interview(db, interview_id, principal), local_time=body.local_time, tz=body.timezone)
    db.commit()
    return interviews.view(db, interview, body.timezone)


@app.post("/api/interviews/{interview_id}/cancel")
def cancel_interview(interview_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    interview = interviews.cancel(db, _interview(db, interview_id, principal))
    db.commit()
    return interviews.view(db, interview)


@app.post("/api/interviews/{interview_id}/feedback")
def interview_feedback(interview_id: str, body: FeedbackBody, principal: Principal = Depends(require_hr),
                       db: Session = Depends(get_db)):
    interview = _interview(db, interview_id, principal)
    interviews.submit_feedback(db, interview, db.get(models.User, principal.id), scores=body.scores,
                               recommendation=body.recommendation, notes=body.notes)
    db.commit()
    return interviews.view(db, interview)


@app.post("/api/interviews/{interview_id}/feedback/approve")
def approve_interview_feedback(interview_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    interview = _interview(db, interview_id, principal)
    feedback = db.scalar(select(models.InterviewFeedback).where(models.InterviewFeedback.interview_id == interview.id))
    if not feedback:
        raise HTTPException(status_code=404, detail="No feedback has been submitted.")
    interviews.approve_recommendation(db, feedback, db.get(models.User, principal.id))
    audit(db, org_id=principal.org_id, actor_type="user", actor_id=principal.id, action="interview_recommendation_confirmed",
          entity_type="interview", entity_id=interview.id, detail={"recommendation": feedback.recommendation})
    db.commit()
    return interviews.view(db, interview)


@app.post("/api/interviews/reminders/run")
def run_interview_reminders(principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    sent = interviews.send_due_reminders(db, principal.org_id)
    db.commit()
    return {"reminders_sent": sent}


@app.get("/api/portal/interviews")
def portal_interviews(timezone: str = "", principal: Principal = Depends(require_candidate), db: Session = Depends(get_db)):
    rows = db.scalars(select(models.Interview).where(models.Interview.candidate_id == principal.candidate_id)
                      .order_by(models.Interview.starts_at)).all()
    out = []
    for r in rows:  # a candidate sees the time and the interviewer, never the feedback
        item = interviews.view(db, r, timezone or r.candidate_timezone)
        item.pop("feedback")
        out.append(item)
    return {"interviews": out}


@app.post("/api/portal/interviews/{interview_id}/reschedule-request")
def portal_reschedule_request(interview_id: str, body: NoteBody, principal: Principal = Depends(require_candidate),
                              db: Session = Depends(get_db)):
    interview = db.get(models.Interview, interview_id)
    if not interview or interview.candidate_id != principal.candidate_id:
        raise HTTPException(status_code=404, detail="Interview not found.")
    interviews.request_reschedule(db, interview, principal.candidate_id, body.note)
    db.commit()
    return {"status": interview.status}


@app.get("/api/observability")
def observability_view(kind: str = "", principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    """What is traced, what is exported, and what stays local. Totals come from the database."""
    evals = db.execute(select(models.EvaluationResult.evaluator, models.EvaluationResult.passed, func.count())
                       .where(models.EvaluationResult.org_id == principal.org_id)
                       .group_by(models.EvaluationResult.evaluator, models.EvaluationResult.passed)).all()
    by_evaluator: dict[str, dict] = {}
    for evaluator, passed, count in evals:
        by_evaluator.setdefault(evaluator, {"passed": 0, "failed": 0})["passed" if passed else "failed"] += count
    calls = db.scalars(select(models.LLMInvocation).where(models.LLMInvocation.org_id == principal.org_id)).all()
    latencies = sorted(c.latency_ms for c in calls if c.status != "error")
    retried = db.scalar(select(func.count()).select_from(AgentTask).where(AgentTask.org_id == principal.org_id, AgentTask.attempt > 1))
    return {
        **observability.summary(),
        "recent": observability.recent(100, kind),
        "totals": {
            "evaluations": by_evaluator,
            "model_calls": {"count": len(calls), "errors": sum(1 for c in calls if c.status == "error"),
                            "fallbacks": sum(1 for c in calls if c.fallback_used),
                            "prompt_tokens": sum(c.prompt_tokens for c in calls),
                            "completion_tokens": sum(c.completion_tokens for c in calls),
                            "cost_usd": round(sum(c.cost_usd for c in calls), 6),
                            "latency_ms_p50": latencies[len(latencies) // 2] if latencies else None,
                            "latency_ms_p95": latencies[int(len(latencies) * 0.95) - 1] if latencies else None},
            "tasks_retried": retried,
        },
        "note": "The event buffer is per process and is cleared on restart. Totals are read from the database.",
    }


class RubricBody(BaseModel):
    answer: str = Field(max_length=20000)
    rubric: dict
    use_llm: bool | None = None


@app.post("/api/assessments/free-text/evaluate")
def evaluate_free_text(body: RubricBody, principal: Principal = Depends(require_hr)):
    """Suggested rubric marks for a free-text answer, with evidence and review flags. HR only."""
    return rubric.evaluate(body.answer, body.rubric, use_llm=body.use_llm)


class EraseBody(BaseModel):
    confirm: bool = False
    reason: str = ""


@app.post("/api/candidates/{candidate_id}/erase")
def erase_candidate(candidate_id: str, body: EraseBody, principal: Principal = Depends(require_hr),
                    db: Session = Depends(get_db)):
    """Erase a candidate's personal data on request. Rows stay so audit history and counts remain consistent."""
    candidate = db.get(Candidate, candidate_id)
    if not candidate or candidate.org_id != principal.org_id:
        raise HTTPException(status_code=404, detail="Candidate not found.")
    if not body.confirm or len(body.reason.strip()) < 5:
        raise ValueError("Erasure is permanent. Confirm it and give a reason.")
    app_ids = [a.id for a in db.scalars(select(Application).where(Application.candidate_id == candidate.id)).all()]
    removed = {"documents": 0, "evidence_quotes": 0, "messages": 0, "transcript_lines": 0}
    for doc in db.scalars(select(models.ResumeDocument).where(models.ResumeDocument.application_id.in_(app_ids))).all():
        doc.raw_text, doc.text, doc.pages, doc.filename = "", "", "[]", "erased"
        removed["documents"] += 1
    for ev in db.scalars(select(models.EvidenceRecord).where(models.EvidenceRecord.application_id.in_(app_ids))).all():
        if ev.quote:
            ev.quote, removed["evidence_quotes"] = "", removed["evidence_quotes"] + 1
    for msg in db.scalars(select(EmailMessage).where(EmailMessage.application_id.in_(app_ids))).all():
        msg.body, msg.subject, msg.to_email, msg.from_email = "[erased]", "[erased]", "", ""
        removed["messages"] += 1
    for line in db.scalars(select(models.DiscussionTranscript).where(models.DiscussionTranscript.speaker == candidate.name)).all():
        line.text, line.speaker = "[erased]", "Erased participant"
        removed["transcript_lines"] += 1
    candidate.name, candidate.phone, candidate.accommodations = "Erased candidate", "", ""
    candidate.email = f"erased-{candidate.id}@erased.invalid"  # can no longer sign in or be contacted
    invalidate_sessions(db, candidate.id)
    audit(db, org_id=principal.org_id, actor_type="user", actor_id=principal.id, action="candidate_data_erased",
          entity_type="candidate", entity_id=candidate.id, detail={"reason": body.reason[:300], **removed})
    db.commit()
    return {"erased": True, "candidate_id": candidate.id, **removed}


@app.get("/api/campaigns/{campaign_id}/exceptions")
def campaign_exceptions(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    apps = db.scalars(select(Application).where(Application.campaign_id == campaign.id)).all()
    exceptions = []
    for app in apps:
        ev = db.scalars(select(models.EvidenceRecord).where(models.EvidenceRecord.application_id == app.id)).all()
        clarify = [e for e in ev if e.status in {"requires_clarification", "ambiguous_evidence"}]
        if clarify:
            exceptions.append({
                "type": "evidence_clarification", "application_id": app.id, "reference": app.reference,
                "skills": [e.skill for e in clarify],
                "detail": "; ".join(f"{e.skill}: {e.clarification}" for e in clarify if e.clarification),
            })
        obs = db.scalars(select(PublicSourceObservation).where(PublicSourceObservation.application_id == app.id)).all()
        for o in obs:
            if o.status in {"unavailable", "not_provided", "no_repositories"}:
                exceptions.append({
                    "type": "public_work_unverified", "application_id": app.id, "reference": app.reference,
                    "detail": o.limitations,
                })
    runs = db.scalars(select(AgentRun).where(AgentRun.campaign_id == campaign.id, AgentRun.status == "failed")).all()
    for r in runs:
        exceptions.append({"type": "agent_run_failed", "run_id": r.id, "trigger": r.trigger, "detail": r.error})
    for c in db.scalars(select(Candidate).where(Candidate.org_id == campaign.org_id)).all():
        if c.accommodations and any(a.candidate_id == c.id and a.campaign_id == campaign.id for a in apps):
            exceptions.append({"type": "accommodation_request", "candidate_id": c.id, "reference": "",
                               "detail": truncate(c.accommodations, 300)})
    return {"exceptions": exceptions}


def _sessions_awaiting_review(db: Session, session_ids: list[str]) -> set[str]:
    return set(db.scalars(select(AssessmentResult.session_id).where(
        AssessmentResult.session_id.in_(session_ids), AssessmentResult.status == exams.NEEDS_REVIEW)).all()) if session_ids else set()


def application_detail(db: Session, application: Application, as_candidate: bool = False) -> dict:
    campaign = db.get(Campaign, application.campaign_id)
    report = __import__("thenewhr.agents", fromlist=["EvaluationAgent"]).EvaluationAgent.compile_report(db, application, campaign)
    doc = db.scalar(
        select(ResumeDocument).where(ResumeDocument.application_id == application.id).order_by(ResumeDocument.created_at.desc())
    )
    observations = db.scalars(select(PublicSourceObservation).where(PublicSourceObservation.application_id == application.id)).all()
    sessions = db.scalars(select(ExaminationSession).where(ExaminationSession.application_id == application.id)).all()
    sessions_out = []
    for s in sessions:
        exam = db.get(Examination, s.examination_id)
        sessions_out.append({
            "id": s.id, "examination_id": s.examination_id, "kind": exam.kind if exam else "",
            "title": exam.title if exam else "", "status": s.status, "started_at": s.started_at,
            "expires_at": s.expires_at, "submitted_at": s.submitted_at, "score": s.score, "max_score": s.max_score,
            "remaining_seconds": exams.remaining_seconds(s) if s.status == "in_progress" else 0,
            "integrity_events": loads(s.integrity_events, []),
            "accommodation_minutes": s.accommodation_minutes,
        })
    subs = db.scalars(select(models.CodingSubmission).where(models.CodingSubmission.application_id == application.id)
                      .order_by(models.CodingSubmission.created_at.desc())).all()
    gd_rows = db.execute(
        select(DiscussionMember, DiscussionGroup, DiscussionSession)
        .join(DiscussionGroup, DiscussionGroup.id == DiscussionMember.group_id)
        .outerjoin(DiscussionSession, DiscussionSession.group_id == DiscussionGroup.id)
        .where(DiscussionMember.application_id == application.id)
    ).all()
    discussions = []
    for member, group, session in gd_rows:
        discussions.append({
            "group_id": group.id, "group_name": group.name, "topic": group.topic, "scheduled_at": group.scheduled_at,
            "status": session.status if session else group.status, "session_id": session.id if session else "",
            "transcript": gd.transcript_view(db, session.id)["transcript"] if session else [],
            "summary": loads(session.summary, {}) if session else {},
        })
    thread = db.scalar(select(EmailThread).where(EmailThread.application_id == application.id).order_by(EmailThread.created_at.desc()))
    messages = []
    if thread:
        messages = [
            {"id": m.id, "direction": m.direction, "kind": m.kind, "subject": m.subject, "body": m.body,
             "status": m.status, "provider": m.provider, "from_email": m.from_email, "to_email": m.to_email,
             "created_at": m.created_at, "sent_at": m.sent_at, "provider_message_id": m.provider_message_id,
             "in_reply_to": m.in_reply_to}
            for m in db.scalars(select(EmailMessage).where(EmailMessage.thread_id == thread.id).order_by(EmailMessage.created_at)).all()
        ]
    reviews = [
        {"id": r.id, "stage": r.stage, "decision": r.decision, "notes": r.notes, "reviewer_id": r.reviewer_id,
         "created_at": r.created_at}
        for r in db.scalars(select(HumanReview).where(HumanReview.application_id == application.id).order_by(HumanReview.created_at)).all()
    ]
    notes = [
        {"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "payload": loads(n.payload, {}),
         "read": n.read, "created_at": n.created_at}
        for n in db.scalars(select(Notification).where(Notification.application_id == application.id).order_by(Notification.created_at.desc())).all()
    ]
    base = {
        "application": application_summary(db, application),
        "resume": {"filename": doc.filename, "content_type": doc.content_type, "size_bytes": doc.size_bytes,
                   "sha256": doc.sha256, "analysis_redacted": doc.text != doc.raw_text} if doc else None,
        "evidence": report["evidence"],
        "public_evidence": report["public_evidence"],
        "components": report["components"],
        "discussion": report["discussion"],
        "discussion_transcripts": discussions,
        "missing_assessments": report["missing_assessments"],
        "objective_total": report["objective_total"],
        "objective_total_note": report["objective_total_note"],
        "sessions": sessions_out,
        "coding_submissions": [
            {"id": s.id, "question_id": s.question_id, "language": s.language, "status": s.status,
             "tests_passed": s.tests_passed, "tests_total": s.tests_total, "runtime_ms": s.runtime_ms,
             "memory_kb": s.memory_kb, "created_at": s.created_at, "output": s.output, "error": s.error}
            for s in subs
        ],
        "messages": messages,
        "reviews": reviews,
        "notifications": notes,
        "events": [
            {"id": e.id, "action": e.action, "actor_type": e.actor_type, "actor_id": e.actor_id,
             "detail": loads(e.detail, {}), "created_at": e.created_at}
            for e in db.scalars(select(models.AuditEvent).where(models.AuditEvent.entity_id == application.id)
                                .order_by(models.AuditEvent.created_at.desc()).limit(60)).all()
        ],
        "state": campaign.state if campaign else "",
    }
    if as_candidate:
        # Reviewer-facing marking detail stays internal; unconfirmed written-answer marks are not shown as a score.
        base["components"] = [{k: (None if k in {"score", "weighted_points"} and c["status"] == "awaiting_review" else v)
                               for k, v in c.items() if k != "written_answers"} for c in base["components"]]
        base["objective_total"] = None if any(c["status"] == "awaiting_review" for c in base["components"]) else base["objective_total"]
        for row in base["sessions"]:
            if row["id"] in _sessions_awaiting_review(db, [row["id"]]):
                row["score"], row["review_pending"] = None, True
        base.pop("notifications", None)
        base.pop("reviews", None)
        base.pop("events", None)
    return base


@app.get("/api/applications/{application_id}")
def get_application(application_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    application = _application(db, application_id, principal)
    return application_detail(db, application)


@app.post("/api/applications/{application_id}/review")
def review_application(application_id: str, body: ReviewBody, principal: Principal = Depends(require_hr),
                       db: Session = Depends(get_db)):
    application = _application(db, application_id, principal)
    out = orch.record_review_decision(db, principal=principal, application=application, stage=body.stage,
                                      decision=body.decision, note=body.note, confirm=body.confirm)
    db.commit()
    return out


@app.post("/api/applications/{application_id}/accommodation")
def accommodation(application_id: str, body: AccommodationBody, principal: Principal = Depends(require_hr),
                  db: Session = Depends(get_db)):
    application = _application(db, application_id, principal)
    extra = max(0, min(int(body.extra_minutes), 120))
    candidate = db.get(Candidate, application.candidate_id)
    candidate.accommodations = (
        (candidate.accommodations + f"\nApproved extra time: {extra} minutes.").strip()[:1000]
    )
    for s in db.scalars(select(ExaminationSession).where(ExaminationSession.application_id == application.id)).all():
        if s.status in {"scheduled", "in_progress"}:
            s.accommodation_minutes = extra
            if s.status == "in_progress":
                from datetime import timedelta
                from .utils import parse_iso

                expires = parse_iso(s.expires_at)
                if expires:
                    s.expires_at = (expires + timedelta(minutes=extra)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    audit(db, org_id=application.org_id, campaign_id=application.campaign_id, actor_type="user",
          actor_id=principal.id, action="accommodation_applied", entity_type="application",
          entity_id=application.id, detail={"extra_minutes": extra})
    db.commit()
    return {"application_id": application.id, "extra_minutes": extra, "accommodations": candidate.accommodations}


# ---------------------------------------------------------------------------
# HR: assessments, questions, scheduling
# ---------------------------------------------------------------------------

@app.get("/api/campaigns/{campaign_id}/assessments")
def campaign_assessments(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    blueprints = db.scalars(select(AssessmentBlueprint).where(AssessmentBlueprint.campaign_id == campaign.id)
                            .order_by(AssessmentBlueprint.created_at.desc())).all()
    exam_rows = db.scalars(select(Examination).where(Examination.campaign_id == campaign.id)
                           .order_by(Examination.created_at.desc())).all()
    exams_out = []
    for exam in exam_rows:
        qs = db.scalars(select(Question).where(Question.examination_id == exam.id)).all()
        exams_out.append({
            "id": exam.id, "kind": exam.kind, "title": exam.title, "version": exam.version, "status": exam.status,
            "duration_minutes": exam.duration_minutes, "total_marks": exam.total_marks,
            "negative_marking": exam.negative_marking, "published_at": exam.published_at,
            "config": loads(exam.config, {}),
            "questions": [{
                "id": q.id, "topic": q.topic, "difficulty": q.difficulty, "qtype": q.qtype, "text": q.text,
                "options": loads(q.options, []), "answer": loads(q.answer), "explanation": q.explanation,
                "marks": q.marks, "status": q.status, "version": q.version, "validation": loads(q.validation, {}),
                "tests": [{"input": c.input_data, "expected": c.expected_output, "hidden": c.hidden}
                          for c in exams.coding_cases(db, q.id, include_hidden=True)] if q.qtype == "coding" else [],
                "rubric": exams.free_text_rubric(q) if q.qtype == exams.FREE_TEXT else None,
            } for q in qs],
        })
    sessions = db.scalars(select(ExaminationSession).where(ExaminationSession.campaign_id == campaign.id)).all()
    analytics = {
        "sessions_total": len(sessions),
        "by_status": {status: len([s for s in sessions if s.status == status])
                      for status in sorted({s.status for s in sessions})},
        "average_aptitude": None, "average_technical": None,
    }
    results = db.scalars(select(AssessmentResult).where(AssessmentResult.campaign_id == campaign.id)).all()
    for kind in ("aptitude", "technical", "coding"):
        relevant = [r for r in results if r.kind == kind and r.max_score > 0]
        analytics[f"average_{kind}"] = (
            round(sum(r.score / r.max_score for r in relevant) / len(relevant), 3) if relevant else None
        )
    return {
        "blueprints": [{"id": b.id, "kind": b.kind, "version": b.version, "config": loads(b.config, {}),
                        "created_at": b.created_at} for b in blueprints],
        "examinations": exams_out,
        "free_text_drafts": [{"id": q.id, "kind": q.kind, "topic": q.topic, "text": q.text, "marks": q.marks,
                              "rubric": exams.free_text_rubric(q)}
                             for q in db.scalars(select(Question).where(
                                 Question.campaign_id == campaign.id, Question.examination_id.is_(None),
                                 Question.qtype == exams.FREE_TEXT, Question.status == "draft")).all()],
        "sessions": [{"id": s.id, "application_id": s.application_id, "examination_id": s.examination_id,
                      "status": s.status, "started_at": s.started_at, "submitted_at": s.submitted_at,
                      "score": s.score, "max_score": s.max_score} for s in sessions],
        "analytics": analytics,
    }


@app.post("/api/campaigns/{campaign_id}/assessments/generate")
def generate_assessment(campaign_id: str, body: GenerateBody, principal: Principal = Depends(require_hr),
                        db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    usage.enforce_quota(
        scope="tenant", subject=principal.org_id, metric="assessments",
        limit=settings.assessment_daily_limit, period="day", label="Assessment generation", _db=db)
    try:
        out = orch.generate_assessment(db, campaign, body.kind, user_id=principal.id, inject_fault=body.demo_fault)
    except Exception:
        db.commit()  # keep the failed run, tasks and evaluation history for audit
        raise
    db.commit()
    return out


@app.get("/api/campaigns/{campaign_id}/question-bank")
def question_bank(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    rows = db.scalars(select(Question).where(Question.campaign_id == campaign.id).order_by(Question.created_at)).all()
    versions = db.scalars(select(models.QuestionVersion).where(models.QuestionVersion.question_id.in_([q.id for q in rows]))).all()
    return {
        "questions": [{"id": q.id, "examination_id": q.examination_id, "kind": q.kind, "topic": q.topic,
                       "difficulty": q.difficulty, "qtype": q.qtype, "text": q.text, "options": loads(q.options, []),
                       "answer": loads(q.answer), "marks": q.marks, "version": q.version, "status": q.status,
                       "generation": loads(q.generation, {})} for q in rows],
        "versions": [{"question_id": v.question_id, "version": v.version, "validation": loads(v.validation, {}),
                      "created_at": v.created_at} for v in versions],
    }


@app.post("/api/exam-sessions/{session_id}/regrade")
def regrade(session_id: str, body: RegradeBody, principal: Principal = Depends(require_hr),
            db: Session = Depends(get_db)):
    session = db.get(ExaminationSession, session_id)
    if not session or session.campaign_id not in {c.id for c in db.scalars(select(Campaign).where(Campaign.org_id == principal.org_id)).all()}:
        raise HTTPException(status_code=404, detail="Session not found.")
    result = db.scalar(select(AssessmentResult).where(AssessmentResult.session_id == session.id,
                                                     AssessmentResult.kind.in_(["aptitude", "technical"])))
    if not result:
        raise ValueError("This session has no graded objective result.")
    exams.regrade_result(db, result, body.corrected_keys, body.reason, principal.id)
    audit(db, org_id=principal.org_id, campaign_id=session.campaign_id, actor_type="user", actor_id=principal.id,
          action="result_regraded", entity_type="assessment_result", entity_id=result.id,
          detail={"reason": body.reason, "keys": list(body.corrected_keys.keys())})
    db.commit()
    return {"result_id": result.id, "score": result.score, "max_score": result.max_score,
            "regrade_history": loads(result.regrade_history, [])}


class FreeTextQuestionBody(BaseModel):
    kind: str
    text: str
    topic: str = "written answer"
    rubric: dict


class FreeTextConfirmBody(BaseModel):
    scores: dict[str, dict[str, float]] = {}
    note: str = ""
    confirm: bool = False


@app.post("/api/campaigns/{campaign_id}/assessments/free-text-questions")
def add_free_text_question(campaign_id: str, body: FreeTextQuestionBody, principal: Principal = Depends(require_hr),
                           db: Session = Depends(get_db)):
    """Save a written-answer question with its rubric. It is included in the next paper of that kind."""
    campaign = _campaign(db, campaign_id, principal)
    if body.kind not in {"aptitude", "technical"}:
        raise ValueError("Assessment kind must be aptitude or technical.")
    spec = exams.free_text_spec(body.text, body.rubric, body.topic)
    question = Question(id=new_id("q_"), org_id=campaign.org_id, campaign_id=campaign.id, kind=body.kind,
                        topic=spec["topic"], qtype=spec["qtype"], text=spec["text"], marks=spec["marks"],
                        params=dumps(spec["params"]), status="draft", created_at=now_iso())
    db.add(question)
    audit(db, org_id=principal.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
          action="free_text_question_added", entity_type="question", entity_id=question.id, detail={"kind": body.kind})
    db.commit()
    return {"id": question.id, "marks": question.marks, "status": question.status}


@app.delete("/api/campaigns/{campaign_id}/assessments/free-text-questions/{question_id}")
def remove_free_text_question(campaign_id: str, question_id: str, principal: Principal = Depends(require_hr),
                              db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    question = db.get(Question, question_id)
    if not question or question.campaign_id != campaign.id or question.examination_id or question.status != "draft":
        raise HTTPException(status_code=404, detail="Draft question not found.")  # published papers are immutable
    question.status = "withdrawn"
    db.commit()
    return {"id": question.id, "status": question.status}


def _free_text_result(db: Session, session_id: str, principal: Principal) -> tuple[ExaminationSession, AssessmentResult]:
    session = db.get(ExaminationSession, session_id)
    campaign = db.get(Campaign, session.campaign_id) if session else None
    if not campaign or campaign.org_id != principal.org_id:
        raise HTTPException(status_code=404, detail="Session not found.")
    result = db.scalar(select(AssessmentResult).where(AssessmentResult.session_id == session.id,
                                                     AssessmentResult.kind.in_(["aptitude", "technical"])))
    if not result:
        raise HTTPException(status_code=404, detail="This session has no graded result.")
    return session, result


@app.get("/api/campaigns/{campaign_id}/free-text-reviews")
def free_text_reviews(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    """Written answers with suggested marks and evidence, for a person to confirm."""
    campaign = _campaign(db, campaign_id, principal)
    out = []
    for result in db.scalars(select(AssessmentResult).where(AssessmentResult.campaign_id == campaign.id,
                                                            AssessmentResult.session_id.is_not(None))).all():
        items = [i for i in (loads(result.breakdown, {}) or {}).get("items", []) if i.get("qtype") == exams.FREE_TEXT]
        if not items:
            continue
        application = db.get(Application, result.application_id)
        candidate = db.get(Candidate, application.candidate_id) if application else None
        answers = {a.question_id: loads(a.answer) for a in db.scalars(
            select(models.CandidateAnswer).where(models.CandidateAnswer.session_id == result.session_id)).all()}
        out.append({
            "session_id": result.session_id, "result_id": result.id, "kind": result.kind, "status": result.status,
            "score": result.score, "max_score": result.max_score,
            "reference": application.reference if application else "", "candidate": candidate.name if candidate else "",
            "items": [{**i, "text": (db.get(Question, i["question_id"]) or Question(text="")).text,
                       "answer": answers.get(i["question_id"]) or ""} for i in items],
        })
    return {"reviews": out, "pending": sum(1 for r in out if r["status"] == exams.NEEDS_REVIEW)}


@app.post("/api/exam-sessions/{session_id}/free-text/confirm")
def confirm_free_text(session_id: str, body: FreeTextConfirmBody, principal: Principal = Depends(require_hr),
                      db: Session = Depends(get_db)):
    if not body.confirm:
        raise ValueError("Confirmation is required to finalise written-answer marks.")
    session, result = _free_text_result(db, session_id, principal)
    exams.confirm_free_text(db, result, body.scores, principal.id, body.note)
    audit(db, org_id=principal.org_id, campaign_id=session.campaign_id, actor_type="user", actor_id=principal.id,
          action="free_text_marks_confirmed", entity_type="assessment_result", entity_id=result.id,
          detail={"changed_questions": sorted(body.scores), "note": body.note[:300]})
    db.commit()
    return {"result_id": result.id, "status": result.status, "score": result.score, "max_score": result.max_score}


# ---------------------------------------------------------------------------
# HR: group discussions
# ---------------------------------------------------------------------------

@app.get("/api/campaigns/{campaign_id}/gd-groups")
def gd_groups(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    groups = db.scalars(select(DiscussionGroup).where(DiscussionGroup.campaign_id == campaign.id)).all()
    out = []
    for g in groups:
        session = db.scalar(select(DiscussionSession).where(DiscussionSession.group_id == g.id).order_by(DiscussionSession.id))
        out.append({
            "id": g.id, "name": g.name, "topic": g.topic, "scheduled_at": g.scheduled_at,
            "duration_minutes": g.duration_minutes, "status": g.status,
            "session_id": session.id if session else "",
            "session_status": session.status if session else "not_started",
            "members": [{"application_id": m.application_id, "candidate_name": c.name, "candidate_id": c.id}
                        for m, c in gd.group_members(db, g.id)],
            "summary": loads(session.summary, {}) if session else {},
            "transcript": gd.transcript_view(db, session.id)["transcript"] if session else [],
        })
    return {"groups": out, "video_available": False, "mode": "text"}


@app.post("/api/campaigns/{campaign_id}/gd-groups")
def create_gd(campaign_id: str, body: GdCreateBody, principal: Principal = Depends(require_hr),
              db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    out = orch.create_gd_groups(db, campaign, principal, body.scheduled_at)
    db.commit()
    return out


# ---------------------------------------------------------------------------
# HR: communications & notifications
# ---------------------------------------------------------------------------

def messages_for_campaign(db: Session, campaign_id: str, limit: int = 1000) -> list[dict]:
    rows = db.scalars(select(EmailMessage).where(EmailMessage.campaign_id == campaign_id)
                      .order_by(EmailMessage.created_at.desc()).limit(limit)).all()
    return [{
        "id": m.id, "thread_id": m.thread_id, "application_id": m.application_id, "direction": m.direction,
        "kind": m.kind, "to_email": m.to_email, "from_email": m.from_email, "subject": m.subject,
        "body": m.body, "status": m.status, "provider": m.provider, "error": m.error,
        "provider_message_id": m.provider_message_id, "in_reply_to": m.in_reply_to,
        "created_at": m.created_at, "sent_at": m.sent_at,
    } for m in rows]


def notifications_for_campaign(db: Session, campaign_id: str) -> list[dict]:
    rows = db.scalars(select(Notification).where(Notification.campaign_id == campaign_id)
                      .order_by(Notification.created_at.desc())).all()
    return [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "read": n.read,
             "application_id": n.application_id, "candidate_id": n.candidate_id,
             "payload": loads(n.payload, {}), "created_at": n.created_at} for n in rows]


@app.get("/api/campaigns/{campaign_id}/communications")
def communications(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    return {"messages": messages_for_campaign(db, campaign.id),
            "notifications": notifications_for_campaign(db, campaign.id),
            "email_mode": "smtp" if settings.smtp_enabled else "simulated_outbox"}


@app.post("/api/campaigns/{campaign_id}/emails/simulate-inbound")
def simulate_inbound(campaign_id: str, body: InboundBody, principal: Principal = Depends(require_hr),
                     db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    out = orch.handle_inbound_reply(
        db, from_email=body.from_email, subject=body.subject, body=body.body,
        in_reply_to=body.in_reply_to, references=body.references,
        provider_message_id=body.provider_message_id, received_for_campaign=campaign.id,
    )
    db.commit()
    return out


@app.post("/api/notifications/{notification_id}/read")
def read_notification(notification_id: str, principal: Principal = Depends(require_hr),
                      db: Session = Depends(get_db)):
    n = db.get(Notification, notification_id)
    if not n or n.org_id != principal.org_id:
        raise HTTPException(status_code=404, detail="Notification not found.")
    n.read = True
    db.commit()
    return {"id": n.id, "read": True}


class OfferResponseBody(BaseModel):
    status: str
    message_read: bool = False


@app.post("/api/notifications/{notification_id}/confirm-offer-response")
def confirm_offer_response(notification_id: str, body: OfferResponseBody, principal: Principal = Depends(require_hr),
                           db: Session = Depends(get_db)):
    """The only way an offer becomes accepted or declined: HR confirms it after reading the reply."""
    n = db.get(Notification, notification_id)
    if not n or n.org_id != principal.org_id:
        raise HTTPException(status_code=404, detail="Notification not found.")
    try:
        out = orch.confirm_offer_response(db, n, body.status, principal, message_read=body.message_read)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    db.commit()
    return out


# ---------------------------------------------------------------------------
# HR: agent operations
# ---------------------------------------------------------------------------

@app.get("/api/campaigns/{campaign_id}/agent-operations")
def agent_operations(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    return orch.agent_operations(db, campaign.id, principal.org_id)


@app.get("/api/campaigns/{campaign_id}/events")
async def campaign_events(campaign_id: str, request: Request, token: str = ""):
    """Server-sent events for live agent execution updates (token passed as query parameter)."""
    from .security import decode_token

    data = decode_token(token)
    if data.get("kind") != "user":
        raise HTTPException(status_code=401, detail="Sign in required.")

    async def stream():
        last_signature = ""
        for _ in range(600):
            if await request.is_disconnected():
                break
            signature = ""
            payload: dict = {}
            with SessionLocal() as db:
                campaign = db.get(Campaign, campaign_id)
                if not campaign or campaign.org_id != data.get("org_id"):
                    break
                runs = db.scalars(select(AgentRun).where(AgentRun.campaign_id == campaign_id)
                                  .order_by(AgentRun.started_at.desc()).limit(5)).all()
                tasks = db.scalars(select(AgentTask).where(AgentTask.campaign_id == campaign_id)
                                   .order_by(AgentTask.created_at.desc()).limit(10)).all()
                signature = "|".join([campaign.state] + [f"{r.id}:{r.status}" for r in runs] + [f"{t.id}:{t.status}:{t.attempt}" for t in tasks])
                payload = {
                    "campaign_state": campaign.state,
                    "runs": [{"id": r.id, "trigger": r.trigger, "status": r.status, "started_at": r.started_at} for r in runs],
                    "tasks": [{"id": t.id, "agent": t.agent, "task_type": t.task_type, "status": t.status,
                               "attempt": t.attempt, "error": t.error, "finished_at": t.finished_at} for t in tasks],
                    "counts": {
                        "applications": len(db.scalars(select(Application).where(Application.campaign_id == campaign_id)).all()),
                        "notifications": len(db.scalars(select(Notification).where(Notification.campaign_id == campaign_id)).all()),
                    },
                }
            if signature != last_signature:
                last_signature = signature
                yield f"event: update\ndata: {json.dumps(payload)}\n\n"
            await asyncio.sleep(1.5)

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------------------------------------------------------------------
# Application intake: uploads, ZIP and CSV import, email intake simulation
# ---------------------------------------------------------------------------

async def _read_upload(file: UploadFile) -> bytes:
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise ValueError("The uploaded file is larger than the limit.")
    return data


async def _submit_from_file(db: Session, campaign: Campaign, *, file: UploadFile, name: str, email: str,
                            phone: str, accommodations: str, institution: str, github_handle: str,
                            source: str, resume_text: str) -> dict:
    filename = file.filename or "resume.txt"
    data = await file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise ValueError("The uploaded file is larger than the limit.")
    parsed = parse_document(filename, data, file.content_type or "")
    if not parsed.ok:
        raise ValueError(parsed.error)
    return orch.submit_application(
        db, campaign, name=name, email=email, phone=phone, accommodations=accommodations,
        resume_text=parsed.text, filename=parsed.filename, content_type=parsed.content_type,
        pages=parsed.pages, sha256=parsed.sha256, size_bytes=parsed.size_bytes,
        institution=institution, source=source, github_handle=github_handle,
    )


@app.post("/api/portal/applications")
async def portal_apply(
    campaign_id: str = Form(...),
    name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(""),
    accommodations: str = Form(""),
    institution: str = Form(""),
    github_handle: str = Form(""),
    resume_text: str = Form(""),
    resume: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
):
    campaign = db.get(Campaign, campaign_id)
    if not campaign or campaign.state not in {"accepting_applications"}:
        raise ValueError("This campaign is not accepting applications.")
    has_file = resume is not None and bool(resume.filename or "")
    if has_file:
        _guard_file_upload(db, campaign.org_id)
        out = await _submit_from_file(db, campaign, file=resume, name=name, email=email, phone=phone,
                                      accommodations=accommodations, institution=institution,
                                      github_handle=github_handle, source="portal", resume_text=resume_text)
    else:
        out = orch.submit_application(
            db, campaign, name=name, email=email, phone=phone, accommodations=accommodations,
            resume_text=resume_text, institution=institution, source="portal", github_handle=github_handle,
        )
    if has_file:
        _record_upload_bytes(db, campaign.org_id, out.get("application_id"))
    db.commit()
    return out


@app.post("/api/campaigns/{campaign_id}/applications/upload")
async def upload_application(
    campaign_id: str,
    name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(""),
    institution: str = Form(""),
    accommodations: str = Form(""),
    resume_text: str = Form(""),
    resume: Optional[UploadFile] = File(None),
    principal: Principal = Depends(require_hr),
    db: Session = Depends(get_db),
):
    campaign = _campaign(db, campaign_id, principal)
    has_file = resume is not None and bool(resume.filename or "")
    if has_file:
        _guard_file_upload(db, campaign.org_id)
        out = await _submit_from_file(db, campaign, file=resume, name=name, email=email, phone=phone,
                                      accommodations=accommodations, institution=institution,
                                      github_handle="", source="manual_upload", resume_text=resume_text)
    else:
        out = orch.submit_application(
            db, campaign, name=name, email=email, phone=phone, accommodations=accommodations,
            resume_text=resume_text, institution=institution, source="manual_upload",
        )
    if has_file:
        _record_upload_bytes(db, campaign.org_id, out.get("application_id"))
    db.commit()
    return out


@app.post("/api/campaigns/{campaign_id}/applications/bulk")
async def bulk_intake(
    campaign_id: str,
    archive: Optional[UploadFile] = File(None),
    csv_file: Optional[UploadFile] = File(None),
    principal: Principal = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """ZIP of resumes and/or CSV rows (name,email,resume[,phone]). Bad rows fail safely."""
    campaign = _campaign(db, campaign_id, principal)
    results = []
    queue: list[tuple[str, str, str, str, str]] = []  # name,email,phone,filename,text
    if archive is not None and archive.filename:
        data = await _read_upload(archive)
        files, error = safe_extract_zip(data)
        if error:
            raise ValueError(error)
        for filename, content in files:
            parsed = parse_document(filename, content)
            if not parsed.ok:
                results.append({"filename": filename, "ok": False, "error": parsed.error})
                continue
            base = re.sub(r"[^A-Za-z ]+", " ", filename.rsplit(".", 1)[0]).strip() or "Candidate"
            queue.append((base[:80], "", "", filename, parsed.text))
    if csv_file is not None and csv_file.filename:
        raw = (await _read_upload(csv_file)).decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(raw))
        if not reader.fieldnames or not {"name", "email", "resume"}.issubset({f.strip().lower() for f in reader.fieldnames}):
            raise ValueError("CSV needs name, email and resume columns.")
        for i, row in enumerate(reader):
            if i >= 500:
                break
            name = (row.get("name") or "").strip()
            email = (row.get("email") or "").strip()
            resume_text = (row.get("resume") or "").strip()
            phone = (row.get("phone") or "").strip()
            if not valid_email(email) or not resume_text:
                results.append({"row": i + 2, "name": name, "ok": False, "error": "Invalid email or empty resume."})
                continue
            queue.append((name, email, phone, "csv-row.csv", resume_text))
    if not queue and not results:
        raise ValueError("Upload a ZIP of resumes or a CSV file.")
    for name, email, phone, filename, text in queue:
        try:
            if not email:
                results.append({"filename": filename, "ok": False, "error": "Candidate email is required for ZIP intake."})
                continue
            out = orch.submit_application(
                db, campaign, name=name or "Candidate", email=email, phone=phone, resume_text=text,
                filename=filename, source="zip_bulk" if filename != "csv-row.csv" else "csv_bulk",
            )
            results.append({"filename": filename, "ok": True, "reference": out["reference"], "application_id": out["application_id"]})
        except Exception as exc:
            results.append({"filename": filename, "ok": False, "error": str(exc)[:200]})
    db.commit()
    return {"results": results, "accepted": len([r for r in results if r.get("ok")]),
            "rejected": len([r for r in results if not r.get("ok")])}


@app.post("/api/campaigns/{campaign_id}/emails/intake")
async def email_intake(
    campaign_id: str,
    from_email: str = Form(...),
    subject: str = Form("Application"),
    body: str = Form(""),
    name: str = Form(""),
    resume: Optional[UploadFile] = File(None),
    principal: Principal = Depends(require_hr),
    db: Session = Depends(get_db),
):
    """Simulated recruitment mailbox intake: associates an application email with the campaign."""
    campaign = _campaign(db, campaign_id, principal)
    derived_name = name.strip() or from_email.split("@")[0].replace(".", " ").title()
    if resume is not None and resume.filename:
        out = await _submit_from_file(db, campaign, file=resume, name=derived_name, email=from_email.strip(),
                                      phone="", accommodations="", institution="", github_handle="",
                                      source="email_intake", resume_text=body)
    else:
        text = (body or "").strip()
        if len(text) < 20:
            raise ValueError("Email intake needs a résumé attachment or a résumé in the body.")
        out = orch.submit_application(db, campaign, name=derived_name, email=from_email.strip(),
                                      resume_text=text, source="email_intake")
    out["campaign_id"] = campaign.id
    out["subject"] = subject
    db.commit()
    return out


# ---------------------------------------------------------------------------
# Candidate portal
# ---------------------------------------------------------------------------

@app.get("/api/portal/openings")
def portal_openings(request: Request, db: Session = Depends(get_db)):
    query = select(Campaign).where(Campaign.state == "accepting_applications")
    if settings.public_demo:
        # The unauthenticated openings list must not enumerate every judge's campaigns. In the public
        # demonstration it is scoped to the visitor's own workspace cookie/header; a cookieless caller
        # (e.g. a candidate on another device) gets an empty list and uses a campaign-specific link.
        resume = request.cookies.get("thenewhr_demo") or request.headers.get("x-demo-token", "").strip()
        org_id = demo_workspace.resolve_workspace_org(db, resume)
        if not org_id:
            return {"openings": []}
        query = query.where(Campaign.org_id == org_id)
    rows = db.scalars(query.order_by(Campaign.created_at.desc())).all()
    return {"openings": [{
        "id": c.id, "campaign_id": c.id, "job_title": c.job_title, "company_name": c.company_name,
        "description": c.description, "openings": c.openings, "application_deadline": c.application_deadline,
        "required_skills": loads(c.required_skills, []), "state": c.state,
    } for c in rows]}


def _candidate_applications(db: Session, principal: Principal) -> list[Application]:
    return list(db.scalars(
        select(Application).where(Application.candidate_id == principal.candidate_id).order_by(Application.created_at.desc())
    ).all())


@app.get("/api/portal/dashboard")
def portal_dashboard(principal: Principal = Depends(require_candidate), db: Session = Depends(get_db)):
    apps = _candidate_applications(db, principal)
    app_ids = [a.id for a in apps]
    sessions = db.scalars(select(ExaminationSession).where(ExaminationSession.application_id.in_(app_ids))).all() if app_ids else []
    session_out = []
    awaiting = _sessions_awaiting_review(db, [s.id for s in sessions])
    for s in sessions:
        exam = db.get(Examination, s.examination_id)
        session_out.append({
            "id": s.id, "application_id": s.application_id, "examination_id": s.examination_id,
            "kind": exam.kind if exam else "", "title": exam.title if exam else "",
            "duration_minutes": (exam.duration_minutes if exam else 0) + s.accommodation_minutes,
            "status": s.status, "remaining_seconds": exams.remaining_seconds(s) if s.status == "in_progress" else 0,
            "review_pending": s.id in awaiting,  # written answers wait for a person; no score is shown until then
            "score": s.score if s.status in {"submitted", "graded"} and s.id not in awaiting else None,
            "max_score": s.max_score if s.status in {"submitted", "graded"} else None,
        })
    members = db.scalars(select(DiscussionMember).where(DiscussionMember.application_id.in_(app_ids))).all() if app_ids else []
    groups = []
    for m in members:
        g = db.get(DiscussionGroup, m.group_id)
        if not g:
            continue
        session = db.scalar(select(DiscussionSession).where(DiscussionSession.group_id == g.id).order_by(DiscussionSession.id))
        groups.append({
            "id": g.id, "name": g.name, "topic": g.topic, "scheduled_at": g.scheduled_at,
            "duration_minutes": g.duration_minutes, "status": session.status if session else g.status,
            "application_id": m.application_id,
        })
    messages = []
    for app in apps:
        thread = db.scalar(select(EmailThread).where(EmailThread.application_id == app.id).order_by(EmailThread.created_at.desc()))
        if thread:
            for msg in db.scalars(select(EmailMessage).where(EmailMessage.thread_id == thread.id,
                                                             EmailMessage.direction == "outbound").order_by(EmailMessage.created_at.desc())).all():
                messages.append({"id": msg.id, "kind": msg.kind, "subject": msg.subject, "body": msg.body,
                                 "created_at": msg.created_at, "status": msg.status, "application_id": app.id})
    return {
        "candidate": {"id": principal.id, "name": principal.name, "email": principal.email},
        "applications": [application_summary(db, a) for a in apps],
        "sessions": session_out,
        "discussion_groups": groups,
        "messages": messages,
    }


@app.get("/api/portal/applications/{application_id}")
def portal_application(application_id: str, principal: Principal = Depends(require_candidate), db: Session = Depends(get_db)):
    application = db.get(Application, application_id)
    if not application or application.candidate_id != principal.candidate_id:
        raise HTTPException(status_code=404, detail="Application not found.")
    return application_detail(db, application, as_candidate=True)


def _candidate_session(db: Session, session_id: str, principal: Principal) -> ExaminationSession:
    session = db.get(ExaminationSession, session_id)
    if not session or session.candidate_id != principal.candidate_id:
        raise HTTPException(status_code=404, detail="Examination session not found.")
    return session


def _session_state(db: Session, session: ExaminationSession, exam: Examination) -> dict:
    pending = session.id in _sessions_awaiting_review(db, [session.id])
    expired = exams.expire_if_needed(db, session)
    if expired:
        db.commit()
    answers = {
        a.question_id: {"answer": loads(a.answer), "marked_for_review": a.marked_for_review, "saved_at": a.saved_at}
        for a in db.scalars(select(models.CandidateAnswer).where(models.CandidateAnswer.session_id == session.id)).all()
    }
    view = {
        "session_id": session.id,
        "examination_id": session.examination_id,
        "title": exam.title,
        "kind": exam.kind,
        "status": session.status,
        "duration_minutes": exam.duration_minutes + session.accommodation_minutes,
        "remaining_seconds": exams.remaining_seconds(session) if session.status == "in_progress" else 0,
        "started_at": session.started_at,
        "expires_at": session.expires_at,
        "submitted_at": session.submitted_at,
        "server_time": now_iso(),
        "answers": answers,
        "receipt": {"score": None if pending else session.score, "max_score": session.max_score,
                    "graded_at": session.graded_at, "review_pending": pending}
        if session.status in {"submitted", "graded"} else None,
        "accommodation_minutes": session.accommodation_minutes,
    }
    if session.status in {"in_progress", "scheduled"}:
        view["questions"] = exams.candidate_question_view(db, session)
    return view


@app.post("/api/portal/sessions/{session_id}/start")
def start_exam(session_id: str, principal: Principal = Depends(require_candidate), db: Session = Depends(get_db)):
    session = _candidate_session(db, session_id, principal)
    exam = db.get(Examination, session.examination_id)
    if not exam or exam.status != "published":
        raise ValueError("This examination is not published.")
    exams.start_session(db, session, exam)
    db.commit()
    return _session_state(db, session, exam)


@app.get("/api/portal/sessions/{session_id}")
def get_exam_session(session_id: str, principal: Principal = Depends(require_candidate), db: Session = Depends(get_db)):
    session = _candidate_session(db, session_id, principal)
    exam = db.get(Examination, session.examination_id)
    return _session_state(db, session, exam)


@app.put("/api/portal/sessions/{session_id}/answers")
def save_answer(session_id: str, body: AnswerBody, principal: Principal = Depends(require_candidate),
                db: Session = Depends(get_db)):
    session = _candidate_session(db, session_id, principal)
    try:
        out = exams.save_answer(db, session, body.question_id, body.answer, body.marked_for_review)
    except ValueError:
        db.commit()
        raise
    db.commit()
    return out


@app.post("/api/portal/sessions/{session_id}/submit")
def submit_exam(session_id: str, principal: Principal = Depends(require_candidate), db: Session = Depends(get_db)):
    session = _candidate_session(db, session_id, principal)
    out = exams.submit_session(db, session, auto=False)
    db.commit()
    pending = session.id in _sessions_awaiting_review(db, [session.id])
    return {"submission_id": session.id, "status": session.status, "submitted_at": session.submitted_at,
            "already_submitted": out["already_submitted"], "score": None if pending else session.score,
            "max_score": session.max_score, "review_pending": pending,
            "receipt": {"session_id": session.id, "submitted_at": session.submitted_at}}


@app.post("/api/portal/sessions/{session_id}/integrity-events")
def integrity_event(session_id: str, body: IntegrityBody, principal: Principal = Depends(require_candidate),
                    db: Session = Depends(get_db)):
    """Log suspicious signals for human review. Never auto-disqualifies a candidate."""
    session = _candidate_session(db, session_id, principal)
    allowed = {"tab_hidden", "window_blur", "fullscreen_exit", "paste", "disconnect", "reconnect"}
    if body.event_type not in allowed:
        raise ValueError("Unknown integrity event type.")
    events = loads(session.integrity_events, []) or []
    events.append({"type": body.event_type, "at": now_iso(), "detail": truncate(json.dumps(body.detail or {}), 200)})
    session.integrity_events = dumps(events[-100:])
    db.commit()
    return {"logged": True, "count": len(events), "note": "Recorded for human review only. No automatic penalty."}


@app.post("/api/portal/sessions/{session_id}/code/run")
def run_candidate_code(session_id: str, body: CodeRunBody, principal: Principal = Depends(require_candidate),
                       db: Session = Depends(get_db)):
    session = _candidate_session(db, session_id, principal)
    question = db.get(Question, body.question_id)
    if not question or question.examination_id != session.examination_id or question.qtype != "coding":
        raise ValueError("Unknown coding question for this session.")
    if session.status != "in_progress":
        raise ValueError("The examination session is not active.")
    if exams.remaining_seconds(session) <= 0:
        exams.submit_session(db, session, auto=True)
        db.commit()
        raise ValueError("Time is up. The examination was submitted automatically.")
    result = sandbox.run_code(body.language, body.code, stdin=body.custom_input[:2000], timeout=3)
    db.add(models.SandboxAudit(
        id=new_id("sbx_"), org_id=principal.org_id or "", campaign_id=session.campaign_id,
        application_id=session.application_id, language=body.language, status=result.status,
        isolation=result.isolation, network_isolated=result.network_isolated,
        runtime_ms=result.runtime_ms, memory_kb=result.memory_kb, exit_code=result.exit_code,
        note=(result.error or "")[:500], created_at=now_iso(),
    ))
    db.commit()
    # Only the candidate's own custom input is executed here; hidden tests are never exposed.
    return {"status": result.status, "stdout": result.stdout[:4000], "stderr": result.stderr[:2000],
            "error": result.error, "runtime_ms": result.runtime_ms, "memory_kb": result.memory_kb,
            "network_isolated": result.network_isolated, "filesystem_isolated": result.filesystem_isolated,
            "isolation": result.isolation, "notes": result.notes}


@app.post("/api/portal/sessions/{session_id}/code/submit")
def submit_candidate_code(session_id: str, body: CodeSubmitBody, principal: Principal = Depends(require_candidate),
                          db: Session = Depends(get_db)):
    session = _candidate_session(db, session_id, principal)
    question = db.get(Question, body.question_id)
    if not question or question.examination_id != session.examination_id or question.qtype != "coding":
        raise ValueError("Unknown coding question for this session.")
    if body.language not in sandbox.LANGUAGE_SPECS:
        raise ValueError("Unsupported language. Use Python for this coding problem.")
    if body.language != (question.language or "python"):
        raise ValueError("This problem must be submitted in Python.")
    out = __import__("thenewhr.agents", fromlist=["CodingEvaluationAgent"]).CodingEvaluationAgent.evaluate(
        db, session=session, question=question, language=body.language, code=body.code,
    )
    audit(db, org_id=principal.org_id or "", campaign_id=session.campaign_id, actor_type="candidate",
          actor_id=principal.id, action="coding_submitted", entity_type="coding_submission",
          entity_id=out["submission_id"], detail={"tests_passed": out["tests_passed"], "tests_total": out["tests_total"]})
    db.commit()
    return out


# ---------------------------------------------------------------------------
# Candidate group discussion
# ---------------------------------------------------------------------------

def _candidate_group(db: Session, group_id: str, principal: Principal) -> DiscussionGroup:
    group = db.get(DiscussionGroup, group_id)
    if not group:
        raise HTTPException(status_code=404, detail="Discussion group not found.")
    member = db.scalar(
        select(DiscussionMember).where(DiscussionMember.group_id == group.id,
                                       DiscussionMember.candidate_id == principal.candidate_id)
    )
    campaign = db.get(Campaign, group.campaign_id)
    if not member or not campaign or campaign.org_id != principal.org_id:
        raise HTTPException(status_code=404, detail="Discussion group not found.")
    return group


@app.post("/api/portal/gd/{group_id}/join")
def join_gd(group_id: str, principal: Principal = Depends(require_candidate), db: Session = Depends(get_db)):
    group = _candidate_group(db, group_id, principal)
    session = gd.ensure_session(db, group)
    if session.status == "waiting":
        gd.start_session(db, group)
    db.commit()
    return gd.transcript_view(db, session.id) | {"me": {"id": principal.id, "name": principal.name, "candidate_id": principal.candidate_id}}


@app.get("/api/portal/gd/{group_id}")
def get_gd(group_id: str, principal: Principal = Depends(require_candidate), db: Session = Depends(get_db)):
    group = _candidate_group(db, group_id, principal)
    session = db.scalar(select(DiscussionSession).where(DiscussionSession.group_id == group.id).order_by(DiscussionSession.id))
    if not session:
        return {"group_id": group.id, "group_name": group.name, "topic": group.topic, "status": "not_started",
                "scheduled_at": group.scheduled_at, "transcript": [], "summary": {}, "duration_minutes": group.duration_minutes,
                "mode": "text", "limitations": "Text-only discussion room in this deployment."}
    return gd.transcript_view(db, session.id) | {
        "scheduled_at": group.scheduled_at,
        # The browser needs its own participant id to address WebRTC signals.
        "me": {"id": principal.id, "name": principal.name, "candidate_id": principal.candidate_id},
    }


@app.post("/api/portal/gd/{group_id}/messages")
def post_gd_message(group_id: str, body: GdMessageBody, principal: Principal = Depends(require_candidate),
                    db: Session = Depends(get_db)):
    group = _candidate_group(db, group_id, principal)
    session = db.scalar(select(DiscussionSession).where(DiscussionSession.group_id == group.id).order_by(DiscussionSession.id))
    if not session:
        session = gd.ensure_session(db, group)
        gd.start_session(db, group)
    text = (body.text or "").strip()
    if not text or len(text) > 2000:
        raise ValueError("Message must be between 1 and 2000 characters.")
    candidate = db.get(Candidate, principal.candidate_id)
    gd.post_message(db, session, candidate, text)
    db.commit()
    return gd.transcript_view(db, session.id)


@app.get("/api/portal/gd/{group_id}/webrtc/config")
def gd_webrtc_config(group_id: str, principal: Principal = Depends(require_candidate),
                     db: Session = Depends(get_db)):
    group = _candidate_group(db, group_id, principal)
    session = gd.ensure_session(db, group)
    db.commit()
    return gd.transcript_view(db, session.id) | {"webrtc_config": gd.webrtc_config()}


@app.post("/api/portal/gd/{group_id}/signals")
def post_gd_signal(group_id: str, body: GdSignalBody, principal: Principal = Depends(require_candidate),
                   db: Session = Depends(get_db)):
    group = _candidate_group(db, group_id, principal)
    session = gd.ensure_session(db, group)
    if session.status == "waiting":
        gd.start_session(db, group)
    signal_id = gd.send_signal(
        db, session, from_participant=principal.id, to_participant=body.to,
        kind=body.kind, payload=body.payload,
    )
    db.commit()
    return {"signal_id": signal_id}


@app.get("/api/portal/gd/{group_id}/signals")
def get_gd_signals(group_id: str, after: str = "", principal: Principal = Depends(require_candidate),
                   db: Session = Depends(get_db)):
    group = _candidate_group(db, group_id, principal)
    session = db.scalar(select(DiscussionSession).where(DiscussionSession.group_id == group.id).order_by(DiscussionSession.id))
    if not session:
        return {"signals": []}
    return {"signals": gd.signals_since(db, session.id, after)}


@app.post("/api/portal/gd/{group_id}/transcription-consent")
def gd_transcription_consent(group_id: str, body: GdConsentBody, principal: Principal = Depends(require_candidate),
                            db: Session = Depends(get_db)):
    group = _candidate_group(db, group_id, principal)
    session = gd.ensure_session(db, group)
    result = gd.set_transcription_consent(db, session, principal.candidate_id or principal.id, body.consented)
    db.commit()
    return result


@app.post("/api/portal/gd/{group_id}/speaking-turn")
def gd_speaking_turn(group_id: str, body: GdTurnBody, principal: Principal = Depends(require_candidate),
                     db: Session = Depends(get_db)):
    group = _candidate_group(db, group_id, principal)
    session = gd.ensure_session(db, group)
    if body.action == "raise":
        result = gd.raise_hand(db, session, principal.candidate_id or principal.id, True)
    elif body.action == "lower":
        result = gd.raise_hand(db, session, principal.candidate_id or principal.id, False)
    elif body.action == "grant" and body.candidate_id:
        result = gd.grant_speaking_turn(db, session, body.candidate_id)
    elif body.action == "release":
        result = gd.release_speaking_turn(db, session)
    else:
        raise ValueError("Unknown speaking-turn action.")
    db.commit()
    return result


@app.post("/api/portal/gd/{group_id}/followup")
def gd_followup(group_id: str, body: GdFollowupBody, principal: Principal = Depends(require_candidate),
                db: Session = Depends(get_db)):
    group = _candidate_group(db, group_id, principal)
    session = gd.ensure_session(db, group)
    question = gd.follow_up_question(db, session, use_llm=body.use_llm)
    db.commit()
    return {"question": question}


@app.post("/api/portal/gd/{group_id}/end")
def end_gd(group_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    group = db.get(DiscussionGroup, group_id)
    if not group:
        raise HTTPException(status_code=404, detail="Discussion group not found.")
    campaign = db.get(Campaign, group.campaign_id)
    if not campaign or campaign.org_id != principal.org_id:
        raise HTTPException(status_code=404, detail="Discussion group not found.")
    session = gd.ensure_session(db, group)
    gd.end_session(db, session)
    db.commit()
    return gd.transcript_view(db, session.id)


# ---------------------------------------------------------------------------
# Agentic planning, evaluation dashboard, LLM and integration status
# ---------------------------------------------------------------------------

@app.get("/api/llm/status")
def llm_status(principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    return {"status": llm.provider_status(), "usage": llm.usage_summary(db, principal.org_id)}


@app.post("/api/llm/test")
def llm_test(body: LLMTestBody, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    """Run one real inference call so operators can verify a provider before a demo."""
    try:
        response = llm.chat(
            [{"role": "system", "content": "You are a health probe. Answer briefly."},
             {"role": "user", "content": body.prompt[:2000]}],
            chain=body.provider_chain, max_tokens=200, db=db, org_id=principal.org_id,
            purpose="provider_test",
        )
    except llm.LLMUnavailable as exc:
        db.commit()
        raise ValueError(str(exc))
    db.commit()
    return {**response.as_dict(), "text": response.text[:1000]}


@app.post("/api/plan/preview")
def plan_preview(body: ObjectiveBody, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    if len(body.objective.strip()) < 8:
        raise ValueError("Describe the recruitment objective in at least one sentence.")
    result = planner.preview_plan(
        body.objective, config=body.config, stages=body.stages, use_llm=body.use_llm,
        db=db, org_id=principal.org_id,
    )
    db.commit()
    return result


@app.get("/api/campaigns/{campaign_id}/workspace")
def campaign_workspace(campaign_id: str, principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    meta = loads(campaign.plan, {}) or {}
    plan = meta.get("execution_plan")
    if not plan:
        objective = meta.get("objective") or campaign.description or campaign.job_title
        features = planner.objective_features(objective, loads(campaign.config, {}), meta.get("stages"))
        plan = planner.deterministic_plan(objective, features)
    runs = db.scalars(select(AgentRun).where(AgentRun.campaign_id == campaign.id,
                                            AgentRun.trigger.in_(["supervisor_plan", "workspace_plan"]))
                      .order_by(AgentRun.started_at.desc()).limit(5)).all()
    latest = None
    if runs:
        run = runs[0]
        tasks = db.scalars(select(AgentTask).where(AgentTask.run_id == run.id).order_by(AgentTask.created_at)).all()
        latest = {
            "run": {"id": run.id, "status": run.status, "trigger": run.trigger,
                    "started_at": run.started_at, "finished_at": run.finished_at,
                    "state": loads(run.state, {})},
            "tasks": [{"id": t.id, "agent": t.agent, "task_type": t.task_type, "status": t.status,
                       "attempt": t.attempt, "error": t.error, "depends_on": loads(t.depends_on, []),
                       "output": loads(t.output, {}), "llm": (loads(t.evidence, []) or [{}])[0],
                       "started_at": t.started_at, "finished_at": t.finished_at} for t in tasks],
        }
    return {
        "campaign_id": campaign.id, "objective": plan.get("objective"),
        "plan": plan, "plan_source": meta.get("plan_source", plan.get("planner", "deterministic")),
        "plan_validation": meta.get("plan_validation", {"valid": True, "errors": []}),
        "latest_run": latest, "memory": agent_memory.all_memory(db, principal.org_id, campaign.id),
        "llm_usage": llm.usage_summary(db, principal.org_id, campaign.id),
        "llm_status": llm.provider_status(),
    }


@app.post("/api/campaigns/{campaign_id}/workspace/run")
def run_campaign_workspace(campaign_id: str, body: WorkspaceRunBody, principal: Principal = Depends(require_hr),
                           db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    out = workflow.run_workspace_plan(db, campaign, use_llm=body.use_llm)
    audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
          action="supervisor_plan_executed", entity_type="agent_run", entity_id=out["run"]["id"],
          detail={"summary": out["summary"]})
    db.commit()
    return out


@app.get("/api/evaluations/dashboard")
def evaluations_dashboard(campaign_id: str = "", principal: Principal = Depends(require_hr),
                          db: Session = Depends(get_db)):
    if campaign_id:
        _campaign(db, campaign_id, principal)
    return evalsuite.dashboard(db, principal.org_id, campaign_id)


@app.post("/api/campaigns/{campaign_id}/evaluations/run")
def run_campaign_evaluations(campaign_id: str, principal: Principal = Depends(require_hr),
                             db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    summary = evalsuite.run_campaign_suite(db, campaign)
    db.commit()
    return summary


@app.get("/api/sandbox/status")
def sandbox_status(principal: Principal = Depends(require_hr)):
    return sandbox.isolation_summary()


@app.post("/api/integrations/github/test")
def github_test(body: GithubTestBody, principal: Principal = Depends(require_hr)):
    data = github_client.fetch_public_work(body.handle)
    return {k: v for k, v in data.items() if k != "repos"} | {
        "repo_count": len(data.get("repos", [])),
        "sample_repos": data.get("repos", [])[:5],
    }


# ---------------------------------------------------------------------------
# Real email providers, polling and webhooks
# ---------------------------------------------------------------------------

@app.get("/api/integrations/email/status")
def email_provider_status(principal: Principal = Depends(require_hr)):
    return {
        "configured_chain": email_providers.outbound_provider_names(),
        "inbound_provider": (
            "gmail" if settings.gmail_access_token else
            "graph" if settings.graph_access_token else
            "imap" if settings.imap_host else "simulated"
        ),
        "webhook_secret_configured": bool(settings.email_webhook_secret),
    }


@app.post("/api/campaigns/{campaign_id}/emails/poll")
def poll_campaign_emails(campaign_id: str, provider: str = "auto",
                         principal: Principal = Depends(require_hr), db: Session = Depends(get_db)):
    campaign = _campaign(db, campaign_id, principal)
    processed = []
    for raw in email_providers.fetch_inbound(provider, limit=25):
        from email.utils import parseaddr
        sender = parseaddr(raw.get("from_email", ""))[1] or raw.get("from_email", "")
        try:
            result = comms.process_inbound_reply(
                db,
                from_email=sender,
                subject=raw.get("subject", ""),
                body=raw.get("body", ""),
                in_reply_to=raw.get("in_reply_to", ""),
                references=raw.get("references", ""),
                provider_message_id=raw.get("provider_message_id", ""),
                received_for_campaign=campaign.id,
            )
            processed.append({"provider": raw.get("provider"), "result": result})
        except ValueError as exc:
            processed.append({"provider": raw.get("provider"), "error": str(exc)})
    db.commit()
    return {"campaign_id": campaign.id, "processed": processed, "count": len(processed)}


@app.post("/api/integrations/email/webhook")
def email_webhook(provider: str = "generic", x_email_webhook_secret: str = Header(default=""),
                  payload: dict = Body(default={}), db: Session = Depends(get_db)):
    # Fail closed: without a configured secret anyone could forge delivery events and candidate replies.
    secret = settings.email_webhook_secret
    if not secret or not hmac.compare_digest(x_email_webhook_secret.encode(), secret.encode()):
        raise HTTPException(status_code=403, detail="Invalid or unconfigured webhook secret.")
    # Delivery receipts and bounces.
    for event in email_providers.parse_webhook(provider, payload):
        message_id = event.get("provider_message_id") or event.get("message_id")
        if message_id:
            message = db.scalar(select(EmailMessage).where(EmailMessage.provider_message_id == message_id))
            if message:
                status = event.get("status") or event.get("event")
                if status in {"delivered", "delivery", "delivered_simulated"}:
                    message.status = "delivered"
                    message.sent_at = message.sent_at or now_iso()
                elif status in {"failed", "bounce", "bounced", "rejected"}:
                    message.status = "failed"
                    message.error = event.get("error", "Provider reported a delivery failure.")
        if event.get("from_email") or event.get("body"):
            try:
                from email.utils import parseaddr
                sender = parseaddr(event.get("from_email", ""))[1] or event.get("from_email", "")
                comms.process_inbound_reply(
                    db,
                    from_email=sender,
                    subject=event.get("subject", ""),
                    body=event.get("body", ""),
                    in_reply_to=event.get("in_reply_to", ""),
                    references=event.get("references", ""),
                    provider_message_id=event.get("provider_message_id", ""),
                )
            except ValueError:
                pass
    db.commit()
    return {"accepted": True, "events": len(email_providers.parse_webhook(provider, payload))}

# ---------------------------------------------------------------------------
# Static frontend
# ---------------------------------------------------------------------------

if settings.frontend_dist.exists() and (settings.frontend_dist / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(settings.frontend_dist / "assets")), name="assets")


@app.get("/", response_class=HTMLResponse)
@app.get("/portal", response_class=HTMLResponse)
@app.get("/portal/{rest:path}", response_class=HTMLResponse)
@app.get("/app", response_class=HTMLResponse)
@app.get("/app/{rest:path}", response_class=HTMLResponse)
def frontend(_request: Request, rest: str = ""):
    index = settings.frontend_dist / "index.html"
    if index.exists():
        return FileResponse(index)
    return HTMLResponse(
        "<body style='font-family:system-ui;padding:40px'><h1>TheNewHR API is running</h1>"
        "<p>Frontend build not found. Run <code>cd frontend &amp;&amp; npm install &amp;&amp; npm run build</code>, "
        "or use <a href='/api/docs'>/api/docs</a>.</p></body>"
    )
