"""The 15 specialised agents of TheNewHR workforce.

Each agent has a single responsibility, explicit tool use, structured outputs and
audit logging. Agents never make final employment decisions.
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import observability
from . import comms, exams, gd, questions, sandbox, screening
from .config import settings
from .evaluation import record_evaluation
from .models import (
    Application,
    AssessmentResult,
    AuthorizedDecision,
    Campaign,
    CampaignRequirement,
    Candidate,
    CodingSubmission,
    EvidenceRecord,
    Examination,
    ExaminationSession,
    PublicSourceObservation,
    Question,
    ResumeDocument,
    ToolCall,
)
from .privacy import (
    extract_public_links,
    sanitize_resume,
)
from .security import audit, valid_email
from .utils import dumps, loads, new_id, normalise_text, now, now_iso, parse_iso, sha256_hex

MAX_CORRECTIONS = 2


@dataclass
class Recorder:
    """Collects tool calls and evaluations for the current agent task."""

    db: Session
    org_id: str
    campaign_id: str
    task_id: str = ""
    agent: str = ""
    evidence: list[dict] = field(default_factory=list)

    def tool(self, agent: str, name: str, fn: Callable[[], Any], args: dict | None = None,
             summarize: Callable[[Any], Any] | None = None) -> Any:
        started = time.perf_counter()
        status = "ok"
        result: Any = None
        try:
            result = fn()
            return result
        except Exception as exc:
            status = "error"
            result = {"error": str(exc)[:300]}
            raise
        finally:
            latency = round((time.perf_counter() - started) * 1000, 2)
            observability.emit("tool", name, {"agent": agent, "tool": name, "status": status, "latency_ms": latency,
                                              "campaign_id": self.campaign_id})
            payload = summarize(result) if callable(summarize) else result
            try:
                serialised = dumps(payload)
            except Exception:
                serialised = dumps({"unserialisable": True})
            self.db.add(
                ToolCall(
                    id=new_id("tc_"),
                    task_id=self.task_id or "",
                    agent=agent,
                    tool_name=name,
                    arguments=dumps(args or {}),
                    result=serialised[:20000],
                    status=status,
                    latency_ms=latency,
                    created_at=now_iso(),
                )
            )

    def evaluate(self, agent: str, result: dict, subject_type: str, subject_id: str,
                 detail: dict | None = None) -> dict:
        row = record_evaluation(
            self.db,
            org_id=self.org_id,
            campaign_id=self.campaign_id,
            task_id=self.task_id,
            result=result,
            subject_type=subject_type,
            subject_id=subject_id,
            detail=detail or {},
        )
        self.evidence.append({"type": "evaluation", "id": row.id, "evaluator": row.evaluator, "passed": row.passed})
        return result


# ---------------------------------------------------------------------------
# Agent 01 — Supervisor
# ---------------------------------------------------------------------------

DEFAULT_STAGES = ["aptitude", "group_discussion", "technical", "coding"]


def parse_campaign_request(text: str) -> dict:
    """Deterministically convert a natural-language recruitment objective into an editable plan."""
    raw = (text or "").strip()
    errors: list[str] = []
    if len(raw) < 8:
        errors.append("Describe the campaign objective in at least one sentence.")
    lower = raw.lower()
    openings = 1
    m = re.search(r"\b(?:for\s+)?(\d{1,3})\s+(?:openings?|positions?|roles?|vacanc(?:y|ies)|(?:software|frontend|backend|full[ -]?stack|data|devops|security|ai)?\s*(?:developers?|engineers?|analysts?|scientists?))", lower)
    if m:
        openings = int(m.group(1))
    elif (m := re.search(r"\bopenings?\s*[:=]?\s*(\d{1,3})\b", lower)):
        openings = int(m.group(1))
    openings = max(1, min(openings, 500))

    title = "Software Developer"
    role_patterns = [
        (r"full[ -]?stack", "Full Stack Developer"),
        (r"frontend|front[- ]end", "Frontend Developer"),
        (r"backend|back[- ]end", "Backend Developer"),
        (r"devops|platform engineer", "DevOps Engineer"),
        (r"cyber\s*security|security engineer", "Cybersecurity Engineer"),
        (r"data analyst|business analyst", "Data Analyst"),
        (r"data scientist", "Data Scientist"),
        (r"ai engineer|machine learning engineer|ml engineer", "AI Engineer"),
        (r"software developer|software engineer|developer|sde\b", "Software Developer"),
    ]
    for pattern, label in role_patterns:
        if re.search(pattern, lower):
            title = label
            break

    deadline = ""
    m = re.search(r"(?:until|by|before|deadline[:\s]+)\s*([A-Za-z]+\s+\d{1,2}(?:,?\s*\d{4})?)", raw, re.I)
    if m:
        from datetime import datetime as _dt

        candidate = m.group(1)
        for fmt in ("%B %d %Y", "%b %d %Y", "%B %d, %Y", "%b %d, %Y"):
            try:
                deadline = _dt.strptime(re.sub(r"\s+", " ", candidate.replace(",", " ,")).replace(" ,", ","), fmt).strftime("%Y-%m-%d")
                break
            except ValueError:
                continue
        if not deadline:
            for fmt in ("%B %d %Y", "%b %d %Y"):
                try:
                    deadline = _dt.strptime(candidate + " 2027", fmt).strftime("%Y-%m-%d")
                    break
                except ValueError:
                    continue
    if not deadline:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", raw)
        if m:
            deadline = m.group(1)
    if not deadline:
        deadline = (now() + timedelta(days=14)).strftime("%Y-%m-%d")

    def minutes(pattern: str, default: int) -> int:
        mm = re.search(pattern, lower)
        return int(mm.group(1)) if mm else default

    aptitude_minutes = minutes(r"(\d{1,3})[- ]?(?:minute|min)\s+(?:online\s+)?aptitude", 45)
    gd_minutes = minutes(r"(\d{1,3})[- ]?(?:minute|min)\s+(?:online\s+)?(?:group\s+discussion|gd)", 20)
    technical_minutes = minutes(r"(\d{1,3})[- ]?(?:minute|min)\s+(?:online\s+)?technical", 90)

    from .planner import round_constraints
    rounds = round_constraints(raw)  # one reading of the rounds for the form, the plan and the Supervisor
    stages = rounds["stages"]
    errors = list(errors) + ["Clarification needed: " + q for q in rounds["clarifications"]]

    plan = {
        "objective": raw,
        "job_title": title,
        "openings": openings,
        "application_deadline": deadline,
        "stages": stages,
        "config": {
            "aptitude": {"duration_minutes": aptitude_minutes, "question_count": 10, "marks_per_question": 1.0, "negative_marking": 0.0},
            "group_discussion": {"group_size": 4, "duration_minutes": gd_minutes},
            "technical": {"duration_minutes": technical_minutes, "question_count": 8, "coding_count": 2, "marks_per_question": 2.0, "marks_per_coding": 10.0, "negative_marking": 0.0},
            "weights": {"aptitude": 0.25, "technical": 0.25, "coding": 0.3, "discussion": 0.2},
            "communication": {"auto_acknowledgement": True, "auto_routine_reminders": True, "consequential_requires_approval": True},
            "recruiter": {"name": "Recruitment Team", "email": "recruiter@thenewhr.local"},
            "accommodations": "Reasonable time extensions are applied by the recruiter on request.",
        },
    }
    if settings.coding_disabled:
        plan["stages"] = [stage for stage in plan["stages"] if stage != "coding"]
        plan["config"]["technical"]["coding_count"] = 0
        plan["config"]["weights"].update(coding=0.0, technical=0.55)
        plan["deployment_notice"] = "Coding execution is disabled on this hosted instance. Use the isolated VM deployment for coding rounds."
        if not plan["stages"]:
            errors.append("Coding-only campaigns require the isolated judge worker.")
    if errors:
        plan["errors"] = errors
    return plan


def validate_campaign_config(config: dict) -> list[str]:
    errors: list[str] = []
    if not isinstance(config, dict):
        return ["Campaign configuration must be an object."]
    job_title = str(config.get("job_title") or "").strip()
    if not job_title:
        errors.append("Job title is required.")
    try:
        openings = int(config.get("openings", 0))
        if not 1 <= openings <= 500:
            errors.append("Openings must be between 1 and 500.")
    except (TypeError, ValueError):
        errors.append("Openings must be a number.")
    cfg = config.get("config") or {}
    if not isinstance(cfg, dict):
        errors.append("Config must be an object.")
        return errors
    stages = config.get("stages", DEFAULT_STAGES)
    if not isinstance(stages, list):
        errors.append("Stages must be a list.")
    if settings.coding_disabled:
        technical = cfg.get("technical") or {}
        try:
            includes_coding = int(technical.get("coding_count", 0)) > 0
        except (AttributeError, TypeError, ValueError):
            includes_coding = True
        if includes_coding or (isinstance(stages, list) and "coding" in stages):
            errors.append("Coding execution is disabled on this instance. Remove the coding round and set coding problems to zero.")
    for key, lo, hi in (("aptitude", 5, 180), ("group_discussion", 5, 90), ("technical", 10, 240)):
        section = cfg.get(key) or {}
        if isinstance(section, dict) and "duration_minutes" in section:
            try:
                d = int(section["duration_minutes"])
                if not lo <= d <= hi:
                    errors.append(f"{key.replace('_', ' ').title()} duration must be {lo}-{hi} minutes.")
            except (TypeError, ValueError):
                errors.append(f"{key.replace('_', ' ').title()} duration must be a number.")
    weights = cfg.get("weights") or {}
    if weights:
        if not isinstance(weights, dict):
            errors.append("Weights must be an object.")
        else:
            total = 0.0
            for name, value in weights.items():
                if name not in {"aptitude", "technical", "coding", "discussion"}:
                    errors.append(f"Unknown weight category: {name}.")
                try:
                    v = float(value)
                    if not 0 <= v <= 1:
                        errors.append(f"Weight for {name} must be between 0 and 1.")
                    if settings.coding_disabled and name == "coding" and v != 0:
                        errors.append("Coding weight must be zero when coding execution is disabled.")
                    total += v
                except (TypeError, ValueError):
                    errors.append(f"Weight for {name} must be a number.")
            if weights and abs(total - 1.0) > 0.001 and abs(total) > 0.0001:
                errors.append("Assessment weights must add up to 1.0.")
    deadline = str(config.get("application_deadline") or "")
    if deadline:
        parsed = parse_iso(deadline if "T" in deadline else deadline + "T23:59:59Z")
        if not parsed:
            errors.append("Application deadline must be a valid date (YYYY-MM-DD).")
    for skill in list(config.get("required_skills") or []) + list(config.get("preferred_skills") or []):
        if not isinstance(skill, str) or len(skill) > 80:
            errors.append("Skill names must be short strings.")
            break
    return errors


class SupervisorAgent:
    name = "supervisor"
    title = "Supervisor Agent"
    responsibilities = [
        "Understand recruitment objectives and build an execution plan",
        "Delegate tasks and track dependencies",
        "Pause for human decisions and resume",
        "Recover failed workflows and handle exceptions",
    ]
    tools = ["plan_campaign", "next_action", "checkpoint"]

    @staticmethod
    def parse_request(text: str) -> dict:
        return parse_campaign_request(text)

    @staticmethod
    def validate(config: dict) -> list[str]:
        return validate_campaign_config(config)

    @staticmethod
    def next_action(db: Session, campaign: Campaign) -> dict:
        apps = db.scalars(select(Application).where(Application.campaign_id == campaign.id)).all()
        state = campaign.state
        if state == "draft":
            return {"action": "activate", "label": "Validate plan and activate campaign", "pending": [], "waiting_for": "human"}
        if state == "accepting_applications":
            if not apps:
                return {"action": "wait", "label": "Waiting for applications", "pending": ["applications"], "waiting_for": "candidates"}
            return {"action": "evidence_review", "label": "Run ProofScreen and SkillVerify evidence review", "pending": [], "waiting_for": "human"}
        if state == "evidence_review":
            pending = [a.reference for a in apps if a.status not in {"shortlisted", "not_shortlisted", "on_hold"}]
            if pending:
                return {"action": "await_shortlist", "label": f"Shortlist review pending for {len(pending)} applications", "pending": pending, "waiting_for": "human"}
            shortlisted = [a for a in apps if a.status == "shortlisted"]
            if not shortlisted:
                return {"action": "no_shortlisted", "label": "No shortlisted candidates. Record shortlist decisions or close the campaign.", "pending": [], "waiting_for": "human"}
            has_exams = db.scalars(select(Examination).where(Examination.campaign_id == campaign.id, Examination.status == "published")).all()
            # Every configured round needs its paper: a run interrupted after the first paper resumes with the rest.
            stages = loads(campaign.plan, {}).get("stages") or []
            missing = [k for k in ("aptitude", "technical") if k in stages and k not in {e.kind for e in has_exams}]
            if not has_exams or missing:
                return {"action": "generate_assessments", "label": "Generate and validate assessment papers",
                        "pending": [], "waiting_for": "human", "missing": missing or ["aptitude"]}
            return {"action": "send_invitations", "label": "Authorize assessment invitations", "pending": [], "waiting_for": "human"}
        if state == "assessments_in_progress":
            sessions = db.scalars(select(ExaminationSession).where(ExaminationSession.campaign_id == campaign.id)).all()
            incomplete = [s.id for s in sessions if s.status not in {"submitted", "graded"}]
            pending_coding = []
            if incomplete:
                pending_coding.append(f"{len(incomplete)} assessment session(s) not submitted")
            return {"action": "compile_reports", "label": "Compile assessment reports for final review", "pending": pending_coding, "waiting_for": "human"}
        if state == "final_review":
            selected = db.scalars(
                select(AuthorizedDecision).where(AuthorizedDecision.campaign_id == campaign.id,
                                                 AuthorizedDecision.stage == "final",
                                                 AuthorizedDecision.decision == "selected")
            ).all()
            shortlisted = [a for a in apps if a.status in {"shortlisted", "assessed"}]
            pending = [a.reference for a in shortlisted if a.status != "selected" and a.status != "not_selected"]
            if pending:
                return {"action": "await_final_selection", "label": f"Final human decision pending for {len(pending)} candidates", "pending": pending, "waiting_for": "human"}
            return {"action": "finalize_selection", "label": f"Confirm {len(selected)} selection(s) against {campaign.openings} openings and send authorized communications", "pending": [], "waiting_for": "human"}
        if state == "communication":
            return {"action": "send_outcomes", "label": "Send authorized outcome communications", "pending": [], "waiting_for": "human"}
        if state == "awaiting_responses":
            return {"action": "monitor_responses", "label": "Monitor candidate responses and notify HR", "pending": [], "waiting_for": "candidates"}
        if state == "completed":
            return {"action": "complete", "label": "Campaign completed", "pending": [], "waiting_for": ""}
        if state in {"paused", "cancelled"}:
            return {"action": state, "label": f"Campaign is {state}", "pending": [], "waiting_for": "human"}
        return {"action": "unknown", "label": "Unknown state", "pending": [], "waiting_for": "human"}

    @staticmethod
    def execution_plan(campaign: Campaign) -> dict:
        return {
            "campaign_id": campaign.id,
            "objective": campaign.description or campaign.job_title,
            "tasks": [
                {"id": "intake", "agent": "application_intake", "depends_on": []},
                {"id": "privacy", "agent": "privacy", "depends_on": ["intake"]},
                {"id": "proofscreen", "agent": "proofscreen", "depends_on": ["privacy"]},
                {"id": "skillverify", "agent": "skillverify", "depends_on": ["privacy"]},
                {"id": "human_shortlist", "agent": "human", "depends_on": ["proofscreen", "skillverify"]},
                {"id": "question_generation", "agent": "question_generator", "depends_on": ["human_shortlist"]},
                {"id": "question_verification", "agent": "question_verifier", "depends_on": ["question_generation"]},
                {"id": "critic_review", "agent": "critic", "depends_on": ["question_verification"]},
                {"id": "assessments", "agent": "aptitude_examiner+technical_examiner+coding_evaluator", "depends_on": ["critic_review"]},
                {"id": "group_discussion", "agent": "group_discussion", "depends_on": ["human_shortlist"]},
                {"id": "evaluation", "agent": "evaluation", "depends_on": ["assessments", "group_discussion"]},
                {"id": "human_final", "agent": "human", "depends_on": ["evaluation"]},
                {"id": "communication", "agent": "communication", "depends_on": ["human_final"]},
                {"id": "response_monitoring", "agent": "response_monitoring", "depends_on": ["communication"]},
            ],
        }


# ---------------------------------------------------------------------------
# Agent 02 — Application Intake
# ---------------------------------------------------------------------------

class ApplicationIntakeAgent:
    name = "application_intake"
    title = "Application Intake Agent"
    responsibilities = ["Receive applications", "Process recruitment emails", "Parse résumés", "Detect duplicates", "Send acknowledgements"]
    tools = ["parse_document", "dedupe", "create_candidate", "enqueue_email"]

    @staticmethod
    def submit_application(
        db: Session,
        campaign: Campaign,
        *,
        name: str,
        email: str,
        phone: str = "",
        accommodations: str = "",
        resume_text: str = "",
        filename: str = "resume.txt",
        content_type: str = "text/plain",
        pages: list | None = None,
        sha256: str = "",
        size_bytes: int = 0,
        institution: str = "",
        source: str = "portal",
        github_handle: str = "",
        rec: Recorder | None = None,
    ) -> dict:
        clean_name = re.sub(r"\s+", " ", (name or "")).strip()[:150]
        clean_email = (email or "").strip().lower()
        if len(clean_name) < 2:
            raise ValueError("Enter the candidate's full name.")
        if not valid_email(clean_email):
            raise ValueError("Enter a valid email address.")
        raw_text = (resume_text or "").strip()
        if len(raw_text) < 20:
            raise ValueError("The résumé text is too short to review.")
        if campaign.state != "accepting_applications":
            raise ValueError("This campaign is not accepting applications.")
        deadline = parse_iso(campaign.application_deadline + "T23:59:59Z") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", campaign.application_deadline or "") else None
        if deadline and now() > deadline:
            raise ValueError("The application deadline has passed.")

        candidate = db.scalar(
            select(Candidate).where(Candidate.org_id == campaign.org_id, Candidate.email == clean_email)
        )
        if candidate is None:
            candidate = Candidate(
                id=new_id("cand_"),
                org_id=campaign.org_id,
                name=clean_name,
                email=clean_email,
                phone=(phone or "").strip()[:40],
                accommodations=(accommodations or "").strip()[:1000],
                created_at=now_iso(),
            )
            db.add(candidate)
            db.flush()
        existing = db.scalar(
            select(Application).where(Application.campaign_id == campaign.id, Application.candidate_id == candidate.id)
        )
        if existing:
            raise ValueError(f"Duplicate application detected for this campaign. Existing reference: {existing.reference}.")

        # Agent 03 Privacy: sanitize untrusted text before any analysis.
        sanitized = PrivacyAgent.sanitize(raw_text, full_name=clean_name, institution=institution)
        application = Application(
            id=new_id("app_"),
            org_id=campaign.org_id,
            campaign_id=campaign.id,
            candidate_id=candidate.id,
            reference="NH-" + secrets_token(6),
            status="received",
            source=source,
            created_at=now_iso(),
            updated_at=now_iso(),
        )
        db.add(application)
        db.flush()
        document = ResumeDocument(
            id=new_id("doc_"),
            application_id=application.id,
            filename=filename[:200],
            content_type=content_type[:80],
            sha256=sha256 or sha256_hex(raw_text.encode()),
            size_bytes=size_bytes or len(raw_text.encode()),
            raw_text=raw_text,
            text=sanitized["text"],
            pages=dumps(pages or [{"page": 1, "lines": len(raw_text.splitlines())}]),
            created_at=now_iso(),
        )
        db.add(document)
        if github_handle:
            public = db.scalar(select(PublicSourceObservation).where(PublicSourceObservation.application_id == application.id))
            if public is None:
                db.add(
                    PublicSourceObservation(
                        id=new_id("pub_"),
                        application_id=application.id,
                        provider="github",
                        handle_hash=hashlib.sha256(github_handle.lower().encode()).hexdigest(),
                        status="requested",
                        limitations="Public profile supplied by the candidate.",
                        retrieved_at=now_iso(),
                    )
                )
        if sanitized["injection_detected"]:
            audit(
                db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="agent",
                actor_id="privacy", action="prompt_injection_blocked", entity_type="application",
                entity_id=application.id, detail={"blocked_lines": sanitized["blocked_lines"]},
            )
        audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="system",
              actor_id="application_intake", action="application_received", entity_type="application",
              entity_id=application.id, detail={"reference": application.reference, "source": source})
        ack = None
        ack_ctx = comms.build_context(campaign, candidate, application)
        subject, body = comms.render_template("acknowledgement", ack_ctx)
        ack, created = comms.enqueue_email(
            db, org_id=campaign.org_id, campaign=campaign, application=application, candidate=candidate,
            kind="acknowledgement", subject=subject, body=body,
            idempotency_key=f"ack:{application.id}",
        )
        return {
            "application_id": application.id,
            "candidate_id": candidate.id,
            "reference": application.reference,
            "injection_detected": sanitized["injection_detected"],
            "redactions": sanitized["redactions"],
            "acknowledgement": {"id": ack.id, "status": ack.status, "provider": ack.provider},
        }


def secrets_token(n: int) -> str:
    import secrets

    return secrets.token_hex((n + 1) // 2)[:n].upper()


class PrivacyAgent:
    name = "privacy"
    title = "Privacy Agent"
    responsibilities = [
        "Remove personal identifiers from analysis inputs",
        "Detect sensitive data leakage",
        "Sanitize external AI requests",
        "Enforce retention policies",
    ]
    tools = ["sanitize_resume", "detect_prompt_injection", "purge_expired"]

    @staticmethod
    def sanitize(text: str, *, full_name: str = "", institution: str = "") -> dict:
        result = sanitize_resume(text, full_name=full_name, institution=institution)
        return {
            "text": result.text,
            "redactions": result.redactions,
            "redaction_total": result.redaction_total,
            "blocked_lines": result.blocked_lines,
            "injection_detected": result.injection_detected,
        }

    @staticmethod
    def purge_expired(db: Session, retention_days: int) -> int:
        cutoff = now() - timedelta(days=retention_days)
        docs = db.scalars(select(ResumeDocument)).all()
        removed = 0
        for doc in docs:
            created = parse_iso(doc.created_at)
            if created and created < cutoff:
                db.delete(doc)
                removed += 1
        return removed


# ---------------------------------------------------------------------------
# Agent 04 — ProofScreen
# ---------------------------------------------------------------------------

class ProofScreenAgent:
    name = "proofscreen"
    title = "ProofScreen Agent"
    responsibilities = [
        "Extract job requirements",
        "Investigate résumé evidence with exact citations",
        "Identify ambiguous or missing evidence",
        "Prepare clarification questions",
        "Produce evidence-backed eligibility reports",
    ]
    tools = ["extract_requirements", "screen_resume", "future_agi_local_evaluate"]

    @staticmethod
    def investigate(db: Session, application: Application, campaign: Campaign, rec: Recorder | None = None) -> dict:
        reqs = db.scalars(select(CampaignRequirement).where(CampaignRequirement.campaign_id == campaign.id)).all()
        if not reqs:
            campaign_cfg = loads(campaign.config, {}) or {}
            extracted = screening.extract_requirements(
                campaign.description,
                loads(campaign.required_skills, []) or None,
                loads(campaign.preferred_skills, []) or None,
            )
            for item in extracted:
                db.add(
                    CampaignRequirement(
                        id=new_id("req_"),
                        campaign_id=campaign.id,
                        text=item["text"],
                        skill=item["skill"],
                        kind=item["kind"],
                    )
                )
            db.flush()
            reqs = db.scalars(select(CampaignRequirement).where(CampaignRequirement.campaign_id == campaign.id)).all()
        candidate = db.get(Candidate, application.candidate_id)
        doc = db.scalar(
            select(ResumeDocument).where(ResumeDocument.application_id == application.id).order_by(ResumeDocument.created_at.desc())
        )
        if not doc:
            raise ValueError("No résumé document found for this application.")
        requirements = [
            {"id": r.id, "skill": r.skill, "text": r.text, "kind": r.kind} for r in reqs
        ]
        existing = db.scalars(select(EvidenceRecord).where(EvidenceRecord.application_id == application.id)).all()
        if existing:
            rows = [
                {
                    "skill": r.skill, "requirement_text": r.requirement_text, "status": r.status,
                    "quote": r.quote, "line_no": r.line_no, "clarification": r.clarification,
                }
                for r in existing
            ]
            return {"application_id": application.id, "rows": rows, "coverage": screening.coverage(rows), "cached": True}
        if rec is not None:
            rows = rec.tool(
                "proofscreen", "screen_resume",
                lambda: screening.screen_resume(
                    doc.text,
                    requirements,
                    known_identifiers=[candidate.name] if candidate else [],
                ),
                args={"requirements": [r["skill"] for r in requirements], "chars": len(doc.text)},
                summarize=lambda r: {"requirements": len(r), "quoted": sum(1 for x in r if x["quote"])},
            )
        else:
            rows = screening.screen_resume(doc.text, requirements, known_identifiers=[candidate.name] if candidate else [])
        pages = loads(doc.pages, []) or []
        total_lines = len((doc.raw_text or "").splitlines()) or 1
        for row, req in zip(rows, requirements if len(rows) == len(requirements) else [{}] * len(rows)):
            page_no = None
            if row["line_no"] and pages:
                pages_by_lines = _page_for_line(pages, row["line_no"], total_lines)
                page_no = pages_by_lines
            db.add(
                EvidenceRecord(
                    id=new_id("ev_"),
                    application_id=application.id,
                    requirement_id=row.get("requirement_id") or "",
                    requirement_text=row["requirement_text"],
                    skill=row["skill"],
                    status=row["status"],
                    quote=row["quote"],
                    line_no=row["line_no"],
                    page_no=page_no,
                    confidence=float(row.get("confidence", 0.0)),
                    clarification=row.get("clarification", ""),
                    validation=dumps(row.get("validation", {})),
                    created_at=now_iso(),
                )
            )
        audit(
            db, org_id=application.org_id, campaign_id=campaign.id, actor_type="agent",
            actor_id="proofscreen", action="evidence_investigated", entity_type="application",
            entity_id=application.id, detail={"coverage": screening.coverage(rows)},
        )
        if rec is not None:
            # Record Future AGI citation validations explicitly.
            for row in rows:
                fa = (row.get("validation") or {}).get("future_agi")
                if fa:
                    rec.evaluate("proofscreen", fa, "evidence_citation", application.id, {"quote": row["quote"][:120], "skill": row["skill"]})
        return {"application_id": application.id, "rows": rows, "coverage": screening.coverage(rows), "cached": False}


def _page_for_line(pages: list[dict], line_no: int, total_lines: int) -> int | None:
    if len(pages) <= 1:
        return int(pages[0].get("page", 1)) if pages else None
    sum_lines = sum(int(p.get("lines", 0)) for p in pages) or 1
    ratio = line_no / total_lines
    cursor = 0.0
    for page in pages:
        cursor += int(page.get("lines", 0)) / sum_lines
        if ratio <= cursor + 1e-9:
            return int(page.get("page", 1))
    return int(pages[-1].get("page", len(pages)))


# ---------------------------------------------------------------------------
# Agent 05 — SkillVerify
# ---------------------------------------------------------------------------

class SkillVerifyAgent:
    name = "skillverify"
    title = "SkillVerify Agent"
    responsibilities = [
        "Investigate public GitHub repositories",
        "Record provenance and retrieval timestamps",
        "Handle unavailable information",
        "Distinguish observed evidence from unsupported claims",
    ]
    tools = ["github_observe", "extract_public_links"]

    @staticmethod
    def investigate(db: Session, application: Application, rec: Recorder | None = None,
                    handle_override: str = "") -> dict:
        doc = db.scalar(
            select(ResumeDocument).where(ResumeDocument.application_id == application.id).order_by(ResumeDocument.created_at.desc())
        )
        if not doc:
            raise ValueError("No résumé document found for this application.")
        links = extract_public_links(doc.raw_text)
        handle = (handle_override or (links["github"][0] if links["github"] else "")).strip()
        existing = db.scalar(
            select(PublicSourceObservation).where(PublicSourceObservation.application_id == application.id)
            .order_by(PublicSourceObservation.retrieved_at.desc())
        )
        if not handle:
            if existing and existing.status in {"observed", "no_repositories", "unavailable"}:
                return {"application_id": application.id, "status": existing.status,
                        "languages": loads(existing.observed_languages, []), "cached": True}
            if existing is None:
                obs_row = PublicSourceObservation(
                    id=new_id("pub_"), application_id=application.id, provider="github",
                    handle_hash="", status="not_provided",
                    limitations="No public GitHub profile was provided. Public evidence stays unverified and does not change résumé coverage.",
                    retrieved_at=now_iso(),
                )
                db.add(obs_row)
            else:
                existing.status = "not_provided"
            audit(db, org_id=application.org_id, campaign_id=application.campaign_id, actor_type="agent",
                  actor_id="skillverify", action="public_evidence_unavailable", entity_type="application",
                  entity_id=application.id, detail={"reason": "no_public_profile"})
            return {"application_id": application.id, "status": "not_provided", "languages": [], "cached": False}
        observe = (lambda: screening.github_observe(handle))
        obs = rec.tool("skillverify", "github_observe", observe, args={"handle": handle},
                       summarize=lambda o: {"status": o.status, "repos": len(o.repos), "languages": o.languages}) if rec else screening.github_observe(handle)
        row = PublicSourceObservation(
            id=new_id("pub_"),
            application_id=application.id,
            provider="github",
            handle_hash=obs.handle_hash,
            repo_url=obs.repo_url if obs.status == "observed" else f"https://github.com/{handle}",
            repo_owner=handle,
            observed_languages=dumps(obs.languages),
            evidence=dumps(obs.repos[:100]),
            status=obs.status,
            limitations=obs.limitations,
            retrieved_at=now_iso(),
        )
        db.add(row)
        audit(db, org_id=application.org_id, campaign_id=application.campaign_id, actor_type="agent",
              actor_id="skillverify", action="public_evidence_investigated", entity_type="application",
              entity_id=application.id, detail={"status": obs.status, "repositories": len(obs.repos)})
        return {
            "application_id": application.id,
            "status": obs.status,
            "languages": obs.languages,
            "repos": obs.repos,
            "limitations": obs.limitations,
            "cached": False,
        }


# ---------------------------------------------------------------------------
# Agents 06 & 07 — Question Generator and Question Verifier
# ---------------------------------------------------------------------------

class QuestionGeneratorAgent:
    name = "question_generator"
    title = "Question Generator Agent"
    responsibilities = [
        "Generate aptitude, technical and coding questions from a blueprint",
        "Produce answer keys and explanations",
        "Adapt content to the job role",
        "Correct rejected questions",
    ]
    tools = ["generate_paper", "revise_question"]

    @staticmethod
    def generate(blueprint: dict, seed: str, inject_fault: bool = False) -> dict:
        paper = questions.generate_paper(blueprint, seed, inject_fault=inject_fault)
        return {"questions": paper.questions, "seed": seed}

    @staticmethod
    def revise(spec: dict, seed: str, avoid_texts: list[str] | None = None) -> dict:
        """Correct a question after verification or critic rejection."""
        avoid = set(avoid_texts or [])
        fixed = dict(spec)
        fixed["options"] = list(spec.get("options") or [])
        fixed["params"] = dict(spec.get("params") or {})
        # Duplicate coding problems are replaced by a different problem from the bank.
        if spec.get("qtype") == "coding":
            import random as _random

            pool = [p for p in questions.CODING_PROBLEMS if p["prompt"] not in avoid and p["prompt"] != spec.get("text")]
            if pool:
                problem = _random.Random(seed).choice(pool)
                fixed.update({
                    "topic": problem["topic"], "difficulty": problem["difficulty"], "qtype": "coding",
                    "text": problem["prompt"], "title": problem["text"], "options": [], "answer": None,
                    "explanation": "Graded by executing public and hidden test cases in an isolated sandbox.",
                    "starter_code": problem["starter_code"], "reference_code": problem["reference_code"],
                    "language": "python", "cases": problem["cases"], "params": {},
                })
                fixed["generation"] = {**(spec.get("generation") or {}), "revised": True, "revised_at": now_iso()}
                fixed["version"] = int(spec.get("version", 1)) + 1
                return fixed
        # Duplicate static technical questions are replaced by another bank item on the same topic.
        if not spec.get("params") and spec.get("qtype") == "single_choice":
            import random as _random

            pool = [q for q in questions.TECHNICAL_BANK if q["text"] not in avoid and q["text"] != spec.get("text")
                    and q.get("topic") == spec.get("topic")]
            if not pool:
                pool = [q for q in questions.TECHNICAL_BANK if q["text"] not in avoid and q["text"] != spec.get("text")]
            if pool:
                item = dict(_random.Random(seed).choice(pool))
                item.update({
                    "qtype": "single_choice", "marks": spec.get("marks", 2.0),
                    "negative_marks": spec.get("negative_marks", 0.0), "options": list(item["options"]),
                    "params": {}, "version": int(spec.get("version", 1)) + 1,
                    "generation": {**(spec.get("generation") or {}), "revised": True, "revised_at": now_iso()},
                })
                return item
        params = fixed["params"]
        if params and fixed.get("qtype") in {"single_choice", "numerical"}:
            expected = questions.solve_aptitude(params)
            if expected is not None:
                expected_text = questions._fmt(expected)
                if fixed["qtype"] == "single_choice":
                    options = fixed["options"]
                    correct = [i for i, o in enumerate(options) if questions._is_number(o) and questions._fmt(float(o)) == expected_text]
                    fixed["answer"] = correct[0] if correct else 0
                else:
                    fixed["answer"] = expected
            # If the question collides with another one, regenerate a different variant of the topic.
            if avoid and _collides(fixed, avoid):
                rng = __import__("random").Random(seed)
                for attempt in range(25):
                    rebuilt = questions.generate_aptitude_question(
                        rng, spec.get("topic", "percentages"), spec.get("difficulty", "medium")
                    )
                    rebuilt["marks"] = spec.get("marks", 1.0)
                    rebuilt["negative_marks"] = spec.get("negative_marks", 0.0)
                    rebuilt["version"] = int(spec.get("version", 1)) + 1
                    rebuilt["generation"] = {**(spec.get("generation") or {}), "revised": True, "revised_at": now_iso()}
                    if not _collides(rebuilt, avoid):
                        return rebuilt
        fixed.pop("validation_fault", None)
        fixed["generation"] = {**(spec.get("generation") or {}), "revised": True, "revised_at": now_iso()}
        fixed["version"] = int(spec.get("version", 1)) + 1
        return fixed




def _collides(spec: dict, avoid_texts: list[str]) -> bool:
    """True when a question repeats an existing question's text or parameters."""
    norm = normalise_text(spec.get("text", ""))
    params = {k: v for k, v in (spec.get("params") or {}).items() if k != "expected_value"}
    from .questions import _jaccard

    for other in avoid_texts:
        if normalise_text(other) == norm:
            return True
        if _jaccard(spec.get("text", ""), other) >= 0.85 and not params:
            return True
    return False

class QuestionVerifierAgent:
    name = "question_verifier"
    title = "Question Verification Agent"
    responsibilities = [
        "Independently solve and validate generated questions",
        "Recalculate mathematical answers and check answer keys",
        "Detect duplicates, ambiguity and coverage gaps",
        "Execute coding reference solutions",
        "Reject defective papers",
    ]
    tools = ["validate_question", "solve_aptitude", "sandbox_run_reference"]

    @staticmethod
    def verify(paper: list[dict], blueprint: dict) -> dict:
        results = []
        invalid = []
        for idx, spec in enumerate(paper):
            others = [q for j, q in enumerate(paper) if j != idx]
            outcome = questions.validate_question(spec, others)
            results.append(outcome)
            if not outcome["valid"]:
                invalid.append({"index": idx, "issues": outcome["issues"]})
        topics = {q.get("topic") for q in paper}
        expected_topics = set(blueprint.get("topics") or [])
        coverage = {
            "covered": len(topics & expected_topics),
            "expected": len(expected_topics),
            "ratio": round(len(topics & expected_topics) / len(expected_topics), 2) if expected_topics else 1.0,
        }
        return {
            "valid": not invalid,
            "valid_count": len(paper) - len(invalid),
            "total": len(paper),
            "invalid": invalid,
            "results": results,
            "coverage": coverage,
        }


class CriticAgent:
    name = "critic"
    title = "Critic Agent"
    responsibilities = [
        "Evaluate outputs with Future AGI",
        "Detect unsupported claims, incorrect answers and malformed outputs",
        "Request bounded corrections and revalidate",
        "Escalate unresolved errors",
    ]
    tools = ["future_agi_local_evaluate", "json_schema_check"]

    @staticmethod
    def review(paper: list[dict], verification: dict) -> dict:
        failures = []
        checks = []
        for idx, spec in enumerate(paper):
            fa = questions.make_future_agi_check(spec)
            if fa is not None:
                checks.append({"index": idx, "result": fa})
                if not fa["passed"] and idx not in {f["index"] for f in failures}:
                    failures.append({"index": idx, "reason": "Future AGI equals evaluation failed for the answer key."})
        for item in verification.get("invalid", []):
            if item["index"] not in {f["index"] for f in failures}:
                failures.append({"index": item["index"], "reason": "; ".join(item["issues"])})
        return {"ok": not failures, "failures": failures, "future_agi_checks": checks}


# ---------------------------------------------------------------------------
# Agents 08–12 — Examiners and Evaluation
# ---------------------------------------------------------------------------

class AptitudeExaminerAgent:
    name = "aptitude_examiner"
    title = "Aptitude Examiner Agent"
    responsibilities = ["Publish validated aptitude examinations", "Manage sessions and time limits", "Recover interrupted sessions", "Grade objective answers"]
    tools = ["publish_examination", "start_session", "save_answer", "grade_objective"]

    @staticmethod
    def grade_answer(question: Question, answer: Any) -> tuple[bool | None, float]:
        return exams.grade_answer(question, answer)


class GroupDiscussionAgent:
    name = "group_discussion"
    title = "Group Discussion Agent"
    responsibilities = ["Generate and validate topics", "Create neutral groups and schedules", "Moderate the text discussion", "Produce factual summaries"]
    tools = ["generate_topics", "create_groups", "moderate", "summarize"]

    @staticmethod
    def moderate_message(db: Session, session, speaker, text: str) -> list:
        return gd.post_message(db, session, speaker, text)

    @staticmethod
    def close(db: Session, session) -> list:
        return gd.end_session(db, session)


class TechnicalExaminerAgent:
    name = "technical_examiner"
    title = "Technical Examiner Agent"
    responsibilities = ["Generate role-specific technical assessments", "Manage question distribution", "Grade objective technical answers", "Compile technical evidence"]
    tools = ["role_profile", "publish_examination", "grade_objective"]

    @staticmethod
    def profile(role: str) -> dict:
        return questions.role_profile(role)


class CodingEvaluationAgent:
    name = "coding_evaluation"
    title = "Coding Evaluation Agent"
    responsibilities = ["Execute candidate code in isolated sandboxes", "Run public and hidden test cases", "Measure runtime and memory", "Enforce execution limits"]
    tools = ["sandbox_run"]

    @staticmethod
    def evaluate(db: Session, *, session: ExaminationSession, question: Question, language: str, code: str,
                 rec: Recorder | None = None) -> dict:
        if question.qtype != "coding":
            raise ValueError("This question is not a coding problem.")
        if session.status != "in_progress":
            raise ValueError("The examination session is not active.")
        if exams.remaining_seconds(session) <= 0:
            exams.submit_session(db, session, auto=True)
            raise ValueError("Time is up. The examination was submitted automatically.")
        cases = exams.coding_cases(db, question.id, include_hidden=True)
        if not cases:
            raise ValueError("This coding question has no test cases.")
        results = []
        passed = 0
        runtime_total = 0.0
        max_memory = 0
        overall_status = "ok"
        first_error = ""
        first_output = ""
        first_stderr = ""
        for case in cases:
            run = (rec.tool(
                "coding_evaluation", "sandbox_run",
                lambda c=case: sandbox.run_code(language, code, stdin=c.input_data, timeout=3),
                args={"language": language, "hidden": case.hidden, "chars": len(code)},
                summarize=lambda r: {"status": r.status, "runtime_ms": r.runtime_ms, "memory_kb": r.memory_kb},
            ) if rec else sandbox.run_code(language, code, stdin=case.input_data, timeout=3))
            expected = case.expected_output.strip()
            actual = run.stdout.strip()
            ok = run.status == "ok" and actual == expected
            if ok:
                passed += 1
            else:
                overall_status = run.status if run.status != "ok" else "wrong_answer"
                if not first_error:
                    first_error = run.error or ("Wrong answer." if run.status == "ok" else run.error)
                if run.status != "ok" and not first_stderr:
                    first_stderr = run.stderr[:500]
            if not first_output and not case.hidden:
                first_output = run.stdout[:1000]
            runtime_total += run.runtime_ms
            max_memory = max(max_memory, run.memory_kb)
            results.append(
                {
                    "case": case.ordinal,
                    "hidden": case.hidden,
                    "status": run.status,
                    "passed": ok,
                    "runtime_ms": run.runtime_ms,
                    "memory_kb": run.memory_kb,
                    "stdout": "" if case.hidden else run.stdout[:400],
                    "stderr": "" if case.hidden else run.stderr[:400],
                    "error": run.error,
                }
            )
            if run.status in {"timeout", "memory_exceeded", "rejected"}:
                break
        remaining = cases[len(results):]
        for case in remaining:
            results.append({"case": case.ordinal, "hidden": case.hidden, "status": "skipped", "passed": False})
        submission = CodingSubmission(
            id=new_id("sub_"),
            session_id=session.id,
            question_id=question.id,
            application_id=session.application_id,
            language=language,
            code=code[:100000],
            status=overall_status if passed < len(cases) else "ok",
            output=first_output,
            error=(first_error + ("\n" + first_stderr if first_stderr else ""))[:1000],
            tests_passed=passed,
            tests_total=len(cases),
            runtime_ms=round(runtime_total, 2),
            memory_kb=max_memory,
            results=dumps(results),
            created_at=now_iso(),
        )
        db.add(submission)
        db.flush()
        _update_coding_result(db, session, question, passed, len(cases), submission.id)
        # Restore submission status to reflect all cases only for the stored row status semantics.
        if submission.status == "ok" and passed < len(cases):
            submission.status = "wrong_answer"
        return {
            "submission_id": submission.id,
            "status": "passed" if passed == len(cases) else "failed" if overall_status != "ok" else "partial",
            "tests_passed": passed,
            "tests_total": len(cases),
            "runtime_ms": submission.runtime_ms,
            "memory_kb": max_memory,
            "error": submission.error,
            "public_output": first_output,
            "stderr": first_stderr,
            "results": [r for r in results if not r["hidden"]],
            "hidden_summary": {
                "passed": sum(1 for r in results if r["hidden"] and r["passed"]),
                "total": sum(1 for r in results if r["hidden"]),
            },
        }


def _update_coding_result(db: Session, session: ExaminationSession, question: Question, passed: int,
                          total: int, submission_id: str) -> None:
    """Update the coding component score using the best submission per question."""
    exam = db.get(Examination, session.examination_id)
    questions_all = db.scalars(
        select(Question).where(Question.examination_id == session.examination_id, Question.qtype == "coding")
    ).all()
    total_marks = 0.0
    earned = 0.0
    items = []
    for q in questions_all:
        total_marks += q.marks
        best = exams.best_coding_result(db, session.id, q.id)
        p = best.tests_passed if best else 0
        t = best.tests_total if best else 0
        q_score = round(q.marks * (p / t), 4) if t else 0.0
        earned += q_score
        items.append({"question_id": q.id, "tests_passed": p, "tests_total": t, "marks": q.marks, "awarded": q_score,
                      "submission_id": best.id if best else ""})
    result = db.scalar(
        select(AssessmentResult).where(
            AssessmentResult.session_id == session.id,
            AssessmentResult.application_id == session.application_id,
            AssessmentResult.kind == "coding",
        )
    )
    if result is None:
        result = AssessmentResult(
            id=new_id("res_"), org_id=exam.org_id, campaign_id=session.campaign_id,
            application_id=session.application_id, kind="coding", session_id=session.id,
            score=round(earned, 4), max_score=round(total_marks, 4),
            breakdown=dumps({"items": items, "latest_submission": submission_id}),
            status="final", regrade_history="[]", graded_at=now_iso(),
        )
        db.add(result)
    else:
        result.score = round(earned, 4)
        result.max_score = round(total_marks, 4)
        result.breakdown = dumps({"items": items, "latest_submission": submission_id})
        result.graded_at = now_iso()


class EvaluationAgent:
    name = "evaluation"
    title = "Evaluation Agent"
    responsibilities = [
        "Compile assessment marks and validate arithmetic",
        "Detect missing or inconsistent results",
        "Produce structured assessment reports for human review",
        "Never rank, reject or select candidates",
    ]
    tools = ["compile_report", "validate_marks", "openings_summary"]

    @staticmethod
    def compile_report(db: Session, application: Application, campaign: Campaign) -> dict:
        candidate = db.get(Candidate, application.candidate_id)
        evidence_rows = db.scalars(select(EvidenceRecord).where(EvidenceRecord.application_id == application.id)).all()
        ev = [
            {"skill": r.skill, "requirement_text": r.requirement_text, "status": r.status, "quote": r.quote,
             "line_no": r.line_no, "page_no": r.page_no, "confidence": r.confidence, "clarification": r.clarification}
            for r in evidence_rows
        ]
        coverage = screening.coverage(ev)
        observations = db.scalars(
            select(PublicSourceObservation).where(PublicSourceObservation.application_id == application.id)
        ).all()
        public_obs = [
            {"status": o.status, "provider": o.provider, "repo_url": o.repo_url,
             "observed_languages": loads(o.observed_languages, []), "limitations": o.limitations,
             "retrieved_at": o.retrieved_at}
            for o in observations
        ]
        results = db.scalars(select(AssessmentResult).where(AssessmentResult.application_id == application.id)).all()
        components = {}
        for r in results:
            components[r.kind] = {
                "result_id": r.id,
                "score": r.score,
                "max_score": r.max_score,
                "breakdown": loads(r.breakdown, {}),
                "graded_at": r.graded_at,
                "regrade_history": loads(r.regrade_history, []),
                "status": r.status,
            }
        # Discussion component comes from the factual summary (no subjective marks inferred).
        gd_rows = db.execute(
            select(gd.DiscussionMember, gd.DiscussionGroup, gd.DiscussionSession)
            .join(gd.DiscussionGroup, gd.DiscussionGroup.id == gd.DiscussionMember.group_id)
            .outerjoin(gd.DiscussionSession, gd.DiscussionSession.group_id == gd.DiscussionGroup.id)
            .where(gd.DiscussionMember.application_id == application.id)
        ).all()
        discussion = []
        for member, group, session in gd_rows:
            discussion.append(
                {
                    "group_id": group.id, "group_name": group.name, "topic": group.topic,
                    "scheduled_at": group.scheduled_at, "status": group.status,
                    "session_id": session.id if session else "",
                    "summary": loads(session.summary, {}) if session else {},
                    "mode": "text",
                }
            )
        cfg = loads(campaign.config, {}) or {}
        weights = cfg.get("weights") or {"aptitude": 0.25, "technical": 0.25, "coding": 0.3, "discussion": 0.2}
        weight_sum = sum(float(weights.get(k, 0)) for k in ("aptitude", "technical", "coding", "discussion"))
        arithmetic_errors = []
        if abs(weight_sum - 1.0) > 0.001:
            arithmetic_errors.append("Assessment weights do not sum to 1.0.")
        weighted_available = 0.0
        weight_available_sum = 0.0
        component_rows = []
        for kind in ("aptitude", "technical", "coding"):
            if kind == "coding" and settings.coding_disabled:
                component_rows.append({"kind": kind, "score": None, "max_score": None, "weight": 0.0,
                                       "weighted_points": None, "status": "not_enabled"})
                continue
            comp = components.get(kind)
            weight = float(weights.get(kind, 0.0))
            if comp and comp["max_score"] > 0 and kind in {s for s in cfg.get("stages", [])} | {"coding"}:
                pct = comp["score"] / comp["max_score"]
                if pct < -0.0001 or pct > 1.0001:
                    arithmetic_errors.append(f"{kind} score is outside 0..max.")
                written = [
                    {"question_id": i["question_id"], "awarded": i["awarded"], "marks": i["marks"],
                     "confirmed": i.get("confirmed"), "flags": i["evaluation"]["flags"], "method": i["evaluation"]["method"],
                     "criteria": [{"id": c["id"], "description": c["description"], "max_points": c["max_points"],
                                   "points": (i.get("confirmed") or {}).get("criteria", {}).get(c["id"], c["points"]),
                                   "evidence": [kp["evidence"] for kp in c["key_points"] if kp["covered"]]}
                                  for c in i["evaluation"]["criteria"]]}
                    for i in comp["breakdown"].get("items", []) if i.get("evaluation")]
                pending = comp["status"] == "needs_review"
                if pending:
                    arithmetic_errors.append(f"{kind}: written-answer marks are suggestions until a person confirms them.")
                weighted_available += pct * weight
                weight_available_sum += weight
                component_rows.append({"kind": kind, "score": comp["score"], "max_score": comp["max_score"],
                                       "weight": weight, "weighted_points": round(pct * weight, 4),
                                       "status": "awaiting_review" if pending else "available", "written_answers": written})
            else:
                component_rows.append({"kind": kind, "score": None, "max_score": None, "weight": weight,
                                       "weighted_points": None, "status": "missing"})
        # Discussion is subjective: present transcript evidence only, never auto-scored.
        component_rows.append({"kind": "discussion", "score": None, "max_score": None, "weight": float(weights.get("discussion", 0.0)),
                               "weighted_points": None, "status": "human_review_required"})
        missing = [k for k in ("aptitude", "technical", "coding") if k not in components and not (k == "coding" and settings.coding_disabled)]
        objective_total = round(weighted_available / weight_available_sum, 4) if weight_available_sum > 0 else None
        docs = db.scalars(select(ResumeDocument).where(ResumeDocument.application_id == application.id)).all()
        return {
            "application_id": application.id,
            "candidate": {"id": candidate.id, "name": candidate.name, "email": candidate.email,
                          "accommodations": candidate.accommodations} if candidate else None,
            "reference": application.reference,
            "campaign_id": campaign.id,
            "job_title": campaign.job_title,
            "status": application.status,
            "evidence": {"coverage": coverage, "rows": ev},
            "public_evidence": public_obs,
            "components": component_rows,
            "discussion": discussion,
            "missing_assessments": missing,
            "assessment_exceptions": arithmetic_errors,
            "objective_total": objective_total,
            "objective_total_note": "Weighted objective total over available components only. Discussion and any subjectivity require human review. This is not a hiring decision or ranking.",
            "resume": [{"filename": d.filename, "sha256": d.sha256, "size_bytes": d.size_bytes} for d in docs],
            "weights": weights,
        }

    @staticmethod
    def openings_summary(db: Session, campaign: Campaign) -> dict:
        decisions = db.scalars(
            select(AuthorizedDecision).where(AuthorizedDecision.campaign_id == campaign.id, AuthorizedDecision.stage == "final")
        ).all()
        latest: dict[str, AuthorizedDecision] = {}
        for d in sorted(decisions, key=lambda x: x.created_at):
            latest[d.application_id] = d
        selected = [d for d in latest.values() if d.decision == "selected"]
        not_selected = [d for d in latest.values() if d.decision == "not_selected"]
        accepted = declined = pending = 0
        for d in selected:
            status = (loads(d.meta, {}) or {}).get("offer_status", "pending")
            if status == "accepted":
                accepted += 1
            elif status == "declined":
                declined += 1
            else:
                pending += 1
        confirmed = len(selected)
        remaining = max(0, campaign.openings - confirmed)
        return {
            "openings": campaign.openings,
            "confirmed_selections": confirmed,
            "pending_offers": pending,
            "accepted_offers": accepted,
            "declined_offers": declined,
            "remaining_vacancies": remaining,
            "not_selected": len(not_selected),
        }

    @staticmethod
    def validate_application_identity(db: Session, application: Application) -> bool:
        candidate = db.get(Candidate, application.candidate_id)
        return bool(candidate and candidate.email and application.org_id == candidate.org_id)


# ---------------------------------------------------------------------------
# Agent 14 — Communication
# ---------------------------------------------------------------------------

class CommunicationAgent:
    name = "communication"
    title = "Communication Agent"
    responsibilities = [
        "Send acknowledgements and authorized assessment invitations",
        "Send examination reminders, GD links and authorized outcomes",
        "Manage delivery status and prevent duplicate messages",
    ]
    tools = ["render_template", "enqueue_email", "process_outbox", "simulate_inbound"]

    @staticmethod
    def render(kind: str, ctx: dict) -> tuple[str, str]:
        return comms.render_template(kind, ctx)


# ---------------------------------------------------------------------------
# Agent 15 — Response Monitoring
# ---------------------------------------------------------------------------

class ResponseMonitoringAgent:
    name = "response_monitoring"
    title = "Response Monitoring Agent"
    responsibilities = [
        "Monitor recruitment email replies",
        "Associate replies with candidate records",
        "Classify intent with confidence thresholds",
        "Summarize messages and notify human HR once",
    ]
    tools = ["classify_reply", "associate_thread", "notify_hr"]

    @staticmethod
    def classify(subject: str, body: str) -> dict:
        return comms.classify_reply(subject, body)

    @staticmethod
    def handle_inbound(db: Session, **kwargs) -> dict:
        return comms.process_inbound_reply(db, **kwargs)


AGENT_CLASSES = [
    SupervisorAgent, ApplicationIntakeAgent, PrivacyAgent, ProofScreenAgent, SkillVerifyAgent,
    QuestionGeneratorAgent, QuestionVerifierAgent, AptitudeExaminerAgent, GroupDiscussionAgent,
    TechnicalExaminerAgent, CodingEvaluationAgent, EvaluationAgent, CriticAgent, CommunicationAgent,
    ResponseMonitoringAgent,
]

AGENT_REGISTRY = {
    cls.name: {
        "id": index + 1,
        "name": cls.name,
        "title": cls.title,
        "responsibilities": cls.responsibilities,
        "tools": cls.tools,
    }
    for index, cls in enumerate(AGENT_CLASSES)
}
