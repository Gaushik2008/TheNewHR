"""LangGraph orchestration, persistent checkpoints and recruitment lifecycle services."""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import comms, exams, gd, observability, questions, screening
from .agents import (
    MAX_CORRECTIONS,
    AGENT_REGISTRY,
    ApplicationIntakeAgent,
    CriticAgent,
    EvaluationAgent,
    ProofScreenAgent,
    QuestionGeneratorAgent,
    QuestionVerifierAgent,
    Recorder,
    SkillVerifyAgent,
    SupervisorAgent,
    validate_campaign_config,
)
from .config import settings
from .evaluation import observe_span, record_evaluation
from .models import (
    AgentRun,
    AgentTask,
    Application,
    AssessmentBlueprint,
    AssessmentResult,
    AuthorizedDecision,
    Candidate,
    Campaign,
    CampaignRequirement,
    DiscussionGroup,
    EmailMessage,
    EvaluationResult,
    Examination,
    ExaminationSession,
    HumanReview,
    Notification,
    Question,
    QuestionVersion,
    ToolCall,
    WorkflowCheckpoint,
)
from .security import audit
from .utils import dumps, loads, new_id, now_iso, parse_iso


# ---------------------------------------------------------------------------
# Run / task recording with bounded retries and checkpoints
# ---------------------------------------------------------------------------

def start_run(db: Session, campaign: Campaign, trigger: str) -> AgentRun:
    run = AgentRun(
        id=new_id("run_"),
        org_id=campaign.org_id,
        campaign_id=campaign.id,
        workflow_id=new_id("wf_"),
        trigger=trigger,
        status="running",
        state=dumps({"campaign_id": campaign.id, "stage": campaign.state}),
        started_at=now_iso(),
    )
    db.add(run)
    db.flush()
    return run


def finish_run(db: Session, run: AgentRun, status: str = "completed", error: str = "") -> None:
    run.status = status
    run.error = error[:1000]
    run.finished_at = now_iso()


def checkpoint(db: Session, run: AgentRun, node: str, state: dict) -> WorkflowCheckpoint:
    previous = db.scalar(
        select(WorkflowCheckpoint).where(WorkflowCheckpoint.run_id == run.id, WorkflowCheckpoint.node == node)
        .order_by(WorkflowCheckpoint.version.desc())
    )
    row = WorkflowCheckpoint(
        id=new_id("ckpt_"),
        run_id=run.id,
        campaign_id=run.campaign_id,
        node=node,
        state=dumps(state),
        version=(previous.version + 1) if previous else 1,
        created_at=now_iso(),
    )
    db.add(row)
    db.flush()
    return row


def run_task(
    db: Session,
    run: AgentRun,
    agent: str,
    task_type: str,
    fn,
    *,
    input_data: dict | None = None,
    max_retries: int = 1,
) -> tuple[dict, AgentTask]:
    """Execute one agent task with retry limits, error capture and audit history."""
    task = AgentTask(
        id=new_id("task_"),
        run_id=run.id,
        org_id=run.org_id,
        campaign_id=run.campaign_id,
        agent=agent,
        task_type=task_type,
        status="running",
        input=dumps(input_data or {}),
        max_retries=max_retries,
        started_at=now_iso(),
        created_at=now_iso(),
    )
    db.add(task)
    db.flush()
    last_error = ""
    output: dict = {}
    for attempt in range(1, max_retries + 2):
        task.attempt = attempt
        recorder = Recorder(db=db, org_id=run.org_id, campaign_id=run.campaign_id, task_id=task.id, agent=agent)
        try:
            if attempt > 1:
                observability.emit("retry", task_type, {"agent": agent, "task_type": task_type, "attempt": attempt,
                                                        "campaign_id": run.campaign_id, "run_id": run.id})
            with observe_span(f"TheNewHR.{agent}.{task_type}", {"attempt": attempt, "campaign_id": run.campaign_id}):
                output = fn(recorder) or {}
            observability.emit("agent", f"{agent}.{task_type}", {"agent": agent, "task_type": task_type, "attempt": attempt,
                                                                 "status": "completed", "campaign_id": run.campaign_id,
                                                                 "run_id": run.id, "workflow_id": run.workflow_id})
            task.status = "completed"
            task.output = dumps(output)[:100000]
            task.evidence = dumps(recorder.evidence)[:20000]
            task.finished_at = now_iso()
            task.error = ""
            db.flush()
            return output, task
        except Exception as exc:
            last_error = str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"
            task.error = last_error[:1000]
            if isinstance(exc, ValueError):
                break
            task.status = "retrying"
            audit(db, org_id=run.org_id, campaign_id=run.campaign_id, actor_type="agent", actor_id=agent,
                  action="task_failed", entity_type="agent_task", entity_id=task.id,
                  detail={"attempt": attempt, "error": last_error[:300]})
            db.flush()
    task.status = "failed"
    task.finished_at = now_iso()
    task.error = last_error[:1000]
    db.flush()
    raise AgentTaskError(last_error, task)


class AgentTaskError(ValueError):
    def __init__(self, message: str, task: AgentTask | None = None):
        super().__init__(message)
        self.task = task


# ---------------------------------------------------------------------------
# Campaign configuration
# ---------------------------------------------------------------------------

def parse_campaign_text(text: str) -> dict:
    plan = SupervisorAgent.parse_request(text)
    errors = plan.pop("errors", []) + validate_campaign_config({**plan, "config": plan.get("config", {})})
    return {"plan": plan, "valid": not errors, "errors": errors}


def _default_config(plan: dict) -> dict:
    cfg = plan.get("config") or {}
    return {
        "aptitude": cfg.get("aptitude") or {"duration_minutes": 45, "question_count": 10, "marks_per_question": 1.0, "negative_marking": 0.0},
        "group_discussion": cfg.get("group_discussion") or {"group_size": 4, "duration_minutes": 20},
        "technical": cfg.get("technical") or {"duration_minutes": 90, "question_count": 8, "coding_count": 0 if settings.coding_disabled else 2, "marks_per_question": 2.0, "marks_per_coding": 10.0, "negative_marking": 0.0},
        "weights": cfg.get("weights") or {"aptitude": 0.25, "technical": 0.55 if settings.coding_disabled else 0.25, "coding": 0.0 if settings.coding_disabled else 0.3, "discussion": 0.2},
        "communication": cfg.get("communication") or {"auto_acknowledgement": True, "auto_routine_reminders": True, "consequential_requires_approval": True},
        "recruiter": cfg.get("recruiter") or {"name": "Recruitment Team", "email": "recruiter@thenewhr.local"},
        "accommodations": cfg.get("accommodations", "Reasonable time extensions are applied by the recruiter on request."),
    }


def create_campaign(db: Session, *, org_id: str, user_id: str, payload: dict) -> Campaign:
    source_text = str(payload.get("source_text") or "").strip()
    parsed = parse_campaign_text(source_text)["plan"] if source_text and not payload.get("job_title") else {}
    base_cfg = parsed.get("config", {}) if parsed else {}
    config = _default_config({"config": payload.get("config") or base_cfg})
    stages = payload.get("stages") or parsed.get("stages") or (["aptitude", "group_discussion", "technical"] if settings.coding_disabled else ["aptitude", "group_discussion", "technical", "coding"])
    candidate_payload = {
        "job_title": payload.get("job_title") or parsed.get("job_title") or "",
        "openings": payload["openings"] if payload.get("openings") is not None else (parsed.get("openings") or 1),
        "stages": stages,
        "application_deadline": payload.get("application_deadline") or parsed.get("application_deadline") or "",
        "required_skills": payload.get("required_skills") or [],
        "preferred_skills": payload.get("preferred_skills") or [],
        "config": config,
    }
    errors = validate_campaign_config(candidate_payload)
    if errors:
        raise ValueError(" ".join(errors))
    campaign = Campaign(
        id=new_id("camp_"),
        org_id=org_id,
        name=str(payload.get("name") or f"{candidate_payload['job_title']} hiring campaign")[:180],
        company_name=str(payload.get("company_name") or "TheNewHR Demo Company")[:180],
        job_title=str(candidate_payload["job_title"])[:180],
        description=str(payload.get("description") or source_text or candidate_payload["job_title"]),
        openings=int(candidate_payload["openings"]),
        required_skills=dumps([str(s)[:80] for s in candidate_payload["required_skills"]]),
        preferred_skills=dumps([str(s)[:80] for s in candidate_payload["preferred_skills"]]),
        qualifications=dumps([str(s)[:120] for s in (payload.get("qualifications") or [])]),
        application_deadline=str(candidate_payload["application_deadline"]),
        config=dumps({**config, "stages": stages}),
        plan=dumps({
            "objective": source_text or payload.get("description") or candidate_payload["job_title"],
            "stages": stages,
            "parsed_by": "supervisor",
            "natural_language": bool(source_text),
        }),
        state="draft",
        created_by=user_id,
        created_at=now_iso(),
        updated_at=now_iso(),
    )
    db.add(campaign)
    db.flush()
    required = [str(s).strip() for s in (candidate_payload["required_skills"] or []) if str(s).strip()]
    preferred = [str(s).strip() for s in (candidate_payload["preferred_skills"] or []) if str(s).strip()]
    if not required:
        extracted = screening.extract_requirements(
            campaign.description, None, preferred or None
        )
        for item in extracted:
            db.add(CampaignRequirement(id=new_id("req_"), campaign_id=campaign.id, text=item["text"],
                                       skill=item["skill"], kind=item["kind"]))
    else:
        for skill in required:
            canonical = screening.canonical_skill(skill) or skill
            db.add(CampaignRequirement(id=new_id("req_"), campaign_id=campaign.id, text=f"{canonical} experience",
                                       skill=canonical, kind="required"))
        for skill in preferred:
            canonical = screening.canonical_skill(skill) or skill
            db.add(CampaignRequirement(id=new_id("req_"), campaign_id=campaign.id, text=f"{canonical} experience",
                                       skill=canonical, kind="preferred"))
    for qual in payload.get("qualifications") or []:
        text = str(qual).strip()[:200]
        if text:
            db.add(CampaignRequirement(id=new_id("req_"), campaign_id=campaign.id, text=text, skill="", kind="qualification"))
    audit(db, org_id=org_id, campaign_id=campaign.id, actor_type="user", actor_id=user_id,
          action="campaign_created", entity_type="campaign", entity_id=campaign.id,
          detail={"job_title": campaign.job_title, "openings": campaign.openings})
    db.flush()
    return campaign


def update_campaign(db: Session, campaign: Campaign, payload: dict, user_id: str) -> Campaign:
    if campaign.state not in {"draft", "paused"}:
        raise ValueError("Only draft or paused campaigns can be edited.")
    config = loads(campaign.config, {}) or {}
    if "config" in payload and isinstance(payload["config"], dict):
        config.update(payload["config"])
    stages = payload.get("stages") or loads(campaign.plan, {}).get("stages") or ["aptitude", "group_discussion", "technical", "coding"]
    new_values = {
        "name": payload.get("name", campaign.name),
        "company_name": payload.get("company_name", campaign.company_name),
        "job_title": payload.get("job_title", campaign.job_title),
        "description": payload.get("description", campaign.description),
        "openings": payload.get("openings", campaign.openings),
        "application_deadline": payload.get("application_deadline", campaign.application_deadline),
        "required_skills": payload.get("required_skills", loads(campaign.required_skills, [])),
        "preferred_skills": payload.get("preferred_skills", loads(campaign.preferred_skills, [])),
        "stages": stages,
        "config": config,
    }
    errors = validate_campaign_config(new_values)
    if errors:
        raise ValueError(" ".join(errors))
    campaign.name = str(new_values["name"])[:180]
    campaign.company_name = str(new_values["company_name"])[:180]
    campaign.job_title = str(new_values["job_title"])[:180]
    campaign.description = str(new_values["description"])
    campaign.openings = int(new_values["openings"])
    campaign.application_deadline = str(new_values["application_deadline"])
    campaign.required_skills = dumps([str(s)[:80] for s in new_values["required_skills"]])
    campaign.preferred_skills = dumps([str(s)[:80] for s in new_values["preferred_skills"]])
    campaign.config = dumps({**config, "stages": stages})
    plan = loads(campaign.plan, {}) or {}
    plan["stages"] = stages
    campaign.plan = dumps(plan)
    campaign.updated_at = now_iso()
    audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=user_id,
          action="campaign_updated", entity_type="campaign", entity_id=campaign.id)
    db.flush()
    return campaign


def activate_campaign(db: Session, campaign: Campaign, user_id: str) -> dict:
    if campaign.state != "draft":
        raise ValueError("Only draft campaigns can be activated.")
    cfg = loads(campaign.config, {}) or {}
    errors = validate_campaign_config({
        "job_title": campaign.job_title,
        "openings": campaign.openings,
        "stages": loads(campaign.plan, {}).get("stages"),
        "config": cfg,
        "required_skills": loads(campaign.required_skills, []),
        "preferred_skills": loads(campaign.preferred_skills, []),
        "application_deadline": campaign.application_deadline,
    })
    req_count = db.scalar(select(func.count()).select_from(CampaignRequirement).where(CampaignRequirement.campaign_id == campaign.id))
    if not cfg and not req_count:
        errors.append("Campaign requirements are missing.")
    if errors:
        raise ValueError(" ".join(errors))
    run = start_run(db, campaign, "activate")
    campaign.state = "accepting_applications"
    # Keep the objective, stages and any Supervisor-generated plan; activation only adds the default tasks.
    campaign.plan = dumps({**SupervisorAgent.execution_plan(campaign), **(loads(campaign.plan, {}) or {})})
    campaign.updated_at = now_iso()
    out, _ = run_task(db, run, "supervisor", "activate_campaign",
                      lambda rec: {"state": campaign.state, "tasks": len(SupervisorAgent.execution_plan(campaign)["tasks"])},
                      input_data={"campaign_id": campaign.id})
    checkpoint(db, run, "activate", {"state": campaign.state, "plan": loads(campaign.plan, {})})
    finish_run(db, run)
    audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=user_id,
          action="campaign_activated", entity_type="campaign", entity_id=campaign.id)
    return out


def set_campaign_state(db: Session, campaign: Campaign, state: str, user_id: str, action: str) -> Campaign:
    campaign.state = state
    campaign.updated_at = now_iso()
    audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=user_id,
          action=action, entity_type="campaign", entity_id=campaign.id, detail={"state": state})
    db.flush()
    return campaign


# ---------------------------------------------------------------------------
# Applications and evidence
# ---------------------------------------------------------------------------

def submit_application(db: Session, campaign: Campaign, **kwargs) -> dict:
    run = start_run(db, campaign, "application_submitted")
    try:
        out, task = run_task(
            db, run, "application_intake", "submit_application",
            lambda rec: ApplicationIntakeAgent.submit_application(db, campaign, rec=rec, **kwargs),
            input_data={"source": kwargs.get("source", "portal")},
        )
        checkpoint(db, run, "intake", {"application_id": out.get("application_id"), "reference": out.get("reference")})
        finish_run(db, run)
        return out
    except Exception as exc:
        finish_run(db, run, "failed", str(exc))
        raise


def run_evidence_review(db: Session, campaign: Campaign, user_id: str) -> dict:
    if campaign.state not in {"accepting_applications", "evidence_review"}:
        raise ValueError("Evidence review is available after applications are accepted.")
    campaign.state = "evidence_review"
    campaign.updated_at = now_iso()
    run = start_run(db, campaign, "evidence_review")
    apps = db.scalars(select(Application).where(Application.campaign_id == campaign.id).order_by(Application.created_at)).all()
    if not apps:
        finish_run(db, run, "failed", "No applications to review.")
        raise ValueError("No applications have been received.")
    processed = 0
    covered_total = 0
    req_total = 0
    details = []
    try:
        for app in apps:
            proof, _ = run_task(
                db, run, "proofscreen", "investigate_resume",
                lambda rec, app=app: ProofScreenAgent.investigate(db, app, campaign, rec),
                input_data={"application_id": app.id}, max_retries=1,
            )
            public, _ = run_task(
                db, run, "skillverify", "investigate_public_work",
                lambda rec, app=app: SkillVerifyAgent.investigate(db, app, rec),
                input_data={"application_id": app.id}, max_retries=1,
            )
            app.status = "evidence_ready"
            app.updated_at = now_iso()
            cov = proof.get("coverage", {})
            processed += 1
            covered_total += int(cov.get("covered", 0))
            req_total += int(cov.get("total", 0))
            details.append({"application_id": app.id, "reference": app.reference,
                            "coverage": cov, "public_status": public.get("status")})
            checkpoint(db, run, f"evidence:{app.id}", {"coverage": cov, "public_status": public.get("status")})
        audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=user_id,
              action="evidence_review_completed", entity_type="campaign", entity_id=campaign.id,
              detail={"applications": processed})
        finish_run(db, run)
    except Exception as exc:
        finish_run(db, run, "failed", str(exc))
        raise
    return {"run_id": run.id, "processed": processed, "coverage": {"covered": covered_total, "total": req_total},
            "applications": details}


def record_review_decision(
    db: Session,
    *,
    principal,
    application: Application,
    stage: str,
    decision: str,
    note: str = "",
    confirm: bool = False,
) -> dict:
    campaign = db.get(Campaign, application.campaign_id)
    if not campaign or campaign.org_id != principal.org_id:
        raise ValueError("Application not found.")
    if stage == "evidence":
        allowed = {"shortlist", "not_shortlisted", "hold"}
        if decision not in allowed:
            raise ValueError("Decision must be shortlist, not_shortlisted or hold.")
        if campaign.state != "evidence_review":
            raise ValueError("Shortlist decisions are only available during evidence review.")
        app_status = {"shortlist": "shortlisted", "not_shortlisted": "not_shortlisted", "hold": "on_hold"}[decision]
        application.status = app_status
    elif stage == "final":
        if decision not in {"selected", "not_selected"}:
            raise ValueError("Final decision must be selected or not_selected.")
        if campaign.state not in {"final_review"}:
            raise ValueError("Final decisions are available only during final review.")
        if not confirm:
            raise ValueError("Final selection requires explicit human confirmation.")
        if len((note or "").strip()) < 8:
            raise ValueError("Add a short human review note for the final decision.")
        previous = db.scalar(
            select(AuthorizedDecision).where(
                AuthorizedDecision.application_id == application.id,
                AuthorizedDecision.stage == "final",
            ).order_by(AuthorizedDecision.created_at.desc())
        )
        if application.status not in {"shortlisted", "assessed", "selected", "not_selected"}:
            raise ValueError("Only shortlisted, assessed candidates can receive a final decision.")
        if decision == "selected":
            selected_ids = {
                d.application_id
                for d in db.scalars(
                    select(AuthorizedDecision).where(
                        AuthorizedDecision.campaign_id == campaign.id,
                        AuthorizedDecision.stage == "final",
                        AuthorizedDecision.decision == "selected",
                    )
                ).all()
            }
            selected_ids.discard(application.id)
            if len(selected_ids) >= campaign.openings:
                raise ValueError("All authorized openings are already assigned. Update a decision first.")
        application.status = "selected" if decision == "selected" else "not_selected"
    else:
        raise ValueError("Unknown review stage.")
    application.updated_at = now_iso()
    common_note = (note or "").strip()[:1000]
    db.add(HumanReview(
        id=new_id("rev_"), org_id=application.org_id, application_id=application.id, campaign_id=campaign.id,
        reviewer_id=principal.id, stage=stage, decision=decision, notes=common_note, created_at=now_iso(),
    ))
    meta = {"offer_status": "pending"} if stage == "final" and decision == "selected" else {}
    db.add(AuthorizedDecision(
        id=new_id("dec_"), org_id=application.org_id, campaign_id=campaign.id, application_id=application.id,
        stage=stage, decision=decision, authorized_by=principal.id, note=common_note, meta=dumps(meta),
        created_at=now_iso(),
    ))
    audit(db, org_id=application.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
          action=f"{stage}_decision_recorded", entity_type="application", entity_id=application.id,
          detail={"decision": decision, "note": common_note[:200]})
    # A human approval checkpoint in the trace: that a person decided at this stage, never who or what was decided.
    observability.emit("human_gate", f"{stage}_decision", {"agent": "human", "task_type": f"{stage}_decision",
                                                         "status": "recorded_by_hr", "campaign_id": campaign.id})
    db.flush()
    return {"application_id": application.id, "status": application.status, "stage": stage, "decision": decision}


# ---------------------------------------------------------------------------
# Assessment generation with LangGraph correction loop
# ---------------------------------------------------------------------------

class GenState(TypedDict, total=False):
    campaign_id: str
    kind: str
    blueprint: dict
    seed: str
    inject_fault: bool
    specs: list
    verification: dict
    critic: dict
    corrections: int
    correction_log: list
    published: bool
    exam_id: str
    error: str


def _assessment_graph(db: Session, campaign: Campaign, run: AgentRun, blueprint_id: str, blueprint: dict,
                      title: str, duration: int, negative: float, node_log: list):
    def generate_node(state: GenState) -> GenState:
        out, _ = run_task(
            db, run, "question_generator", f"generate_{state['kind']}_paper",
            lambda rec: QuestionGeneratorAgent.generate(blueprint, state["seed"], state.get("inject_fault", False)),
            input_data={"blueprint": blueprint, "fault_fixture": state.get("inject_fault", False)},
        )
        specs = out["questions"]
        for spec in specs:
            spec.setdefault("version", 1)
        checkpoint(db, run, "generate_questions", {"count": len(specs), "fault_fixture": state.get("inject_fault", False)})
        node_log.append({"node": "generate_questions", "count": len(specs), "fault_fixture": bool(state.get("inject_fault"))})
        return {**state, "specs": specs, "correction_log": state.get("correction_log", []), "corrections": state.get("corrections", 0)}

    def verify_node(state: GenState) -> GenState:
        out, _ = run_task(
            db, run, "question_verifier", "verify_paper",
            lambda rec: QuestionVerifierAgent.verify(state["specs"], blueprint),
            input_data={"questions": len(state["specs"])},
        )
        # Record deterministic rechecks as Future AGI local evaluations where possible.
        for idx, spec in enumerate(state["specs"]):
            fa = questions.make_future_agi_check(spec)
            if fa:
                record_evaluation(
                    db, org_id=campaign.org_id, campaign_id=campaign.id, task_id=run.id,
                    result=fa, subject_type="question_answer_key", subject_id=f"{state['seed']}:{idx}",
                    detail={"topic": spec.get("topic"), "version": spec.get("version", 1)},
                )
        checkpoint(db, run, "verify_questions", {"valid": out["valid"], "valid_count": out["valid_count"],
                                                "invalid": out["invalid"], "coverage": out["coverage"]})
        node_log.append({"node": "verify_questions", "valid": out["valid"], "valid_count": out["valid_count"],
                         "invalid": out["invalid"], "coverage": out["coverage"]})
        return {**state, "verification": out}

    def route_after_verify(state: GenState) -> str:
        return "critic" if state["verification"]["valid"] else ("revise" if state.get("corrections", 0) < MAX_CORRECTIONS else "reject")

    def critic_node(state: GenState) -> GenState:
        out, _ = run_task(
            db, run, "critic", "review_paper",
            lambda rec: CriticAgent.review(state["specs"], state["verification"]),
            input_data={"questions": len(state["specs"])},
        )
        for check in out.get("future_agi_checks", []):
            record_evaluation(
                db, org_id=campaign.org_id, campaign_id=campaign.id, task_id=run.id,
                result=check["result"], subject_type="question_critic", subject_id=f"{state['seed']}:{check['index']}",
            )
        checkpoint(db, run, "critic_review", {"ok": out["ok"], "failures": out["failures"]})
        node_log.append({"node": "critic_review", "ok": out["ok"], "failures": out["failures"]})
        return {**state, "critic": out}

    def route_after_critic(state: GenState) -> str:
        return "publish" if state["critic"]["ok"] else ("revise" if state.get("corrections", 0) < MAX_CORRECTIONS else "reject")

    def revise_node(state: GenState) -> GenState:
        bad_indexes = {f["index"] for f in state.get("critic", {}).get("failures", [])} | {
            item["index"] for item in state.get("verification", {}).get("invalid", [])
        }
        if not bad_indexes:
            bad_indexes = set(range(len(state["specs"])))
        specs = list(state["specs"])
        log = list(state.get("correction_log", []))
        new_entries = []
        for idx in sorted(bad_indexes):
            original = specs[idx]
            avoid = [
                s.get("text", "") + (" " + dumps({k: v for k, v in (s.get("params") or {}).items() if k != "expected_value"})
                                     if s.get("params") else "")
                for j, s in enumerate(specs) if j != idx
            ]
            fixed = QuestionGeneratorAgent.revise(
                original, f"{state['seed']}:fix:{state.get('corrections', 0) + 1}:{idx}", avoid_texts=avoid
            )
            specs[idx] = fixed
            entry = {
                "attempt": state.get("corrections", 0) + 1,
                "index": idx,
                "topic": original.get("topic"),
                "original_answer_key": original.get("answer"),
                "original_options": original.get("options"),
                "detected_issue": (
                    "Future AGI equals evaluation failed: answer key differs from independently recalculated answer."
                    if original.get("validation_fault")
                    else "; ".join(
                        i for item in state.get("verification", {}).get("invalid", []) if item["index"] == idx for i in item["issues"]
                    ) or "Critic requested a correction."
                ),
                "corrected_answer_key": fixed.get("answer"),
                "corrected_options": fixed.get("options"),
                "fixture": bool(original.get("validation_fault")),
                "at": now_iso(),
            }
            log.append(entry)
            new_entries.append(entry)
        observability.emit("self_correction", "question_paper", {"tool": "revise_questions", "attempt": state.get("corrections", 0) + 1,
                                                               "status": "corrected", "campaign_id": run.campaign_id, "run_id": run.id})
        checkpoint(db, run, "revise_questions", {"attempt": state.get("corrections", 0) + 1, "entries": new_entries})
        node_log.append({"node": "revise_questions", "attempt": state.get("corrections", 0) + 1, "entries": new_entries})
        return {**state, "specs": specs, "corrections": state.get("corrections", 0) + 1, "correction_log": log,
                "inject_fault": False}

    def publish_node(state: GenState) -> GenState:
        exam, _ = run_task(
            db, run, "question_generator", "publish_examination",
            lambda rec: _publish(campaign, blueprint_id, state, title, duration, negative),
            input_data={"questions": len(state["specs"])},
        )
        checkpoint(db, run, "publish_examination", {"exam_id": exam["exam_id"], "version": exam["version"],
                                                   "total_marks": exam["total_marks"]})
        node_log.append({"node": "publish_examination", "exam_id": exam["exam_id"], "version": exam["version"]})
        audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="agent", actor_id="question_verifier",
              action="examination_published", entity_type="examination", entity_id=exam["exam_id"],
              detail={"kind": state["kind"], "version": exam["version"], "corrections": state.get("corrections", 0)})
        return {**state, "published": True, "exam_id": exam["exam_id"]}

    def reject_node(state: GenState) -> GenState:
        checkpoint(db, run, "reject_examination", {"reason": "Unresolved verification or critic failures after bounded corrections."})
        node_log.append({"node": "reject_examination", "reason": "unresolved_failures", "corrections": state.get("corrections", 0)})
        audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="agent", actor_id="critic",
              action="examination_rejected", entity_type="campaign", entity_id=campaign.id,
              detail={"kind": state["kind"], "corrections": state.get("corrections", 0)})
        return {**state, "published": False, "error": "The paper did not pass validation after the allowed corrections."}

    graph = StateGraph(GenState)
    graph.add_node("generate", generate_node)
    graph.add_node("verify", verify_node)
    graph.add_node("critic", critic_node)
    graph.add_node("revise", revise_node)
    graph.add_node("publish", publish_node)
    graph.add_node("reject", reject_node)
    graph.add_edge(START, "generate")
    graph.add_edge("generate", "verify")
    graph.add_conditional_edges("verify", route_after_verify, {"critic": "critic", "revise": "revise", "reject": "reject"})
    graph.add_conditional_edges("critic", route_after_critic, {"publish": "publish", "revise": "revise", "reject": "reject"})
    graph.add_edge("revise", "verify")
    graph.add_edge("publish", END)
    graph.add_edge("reject", END)

    def _publish(campaign: Campaign, blueprint_id: str, state: GenState, title: str, duration: int, negative: float) -> dict:
        # Written-answer questions that HR added for this paper kind; the rubric was validated when it was saved.
        drafts = db.scalars(select(Question).where(
            Question.campaign_id == campaign.id, Question.kind == state["kind"], Question.examination_id.is_(None),
            Question.qtype == exams.FREE_TEXT, Question.status == "draft").order_by(Question.created_at)).all()
        state = {**state, "specs": state["specs"] + [
            exams.free_text_spec(q.text, exams.free_text_rubric(q), q.topic) for q in drafts]}
        exam = exams.publish_examination(
            db,
            org_id=campaign.org_id,
            campaign_id=campaign.id,
            blueprint_id=blueprint_id,
            kind=state["kind"],
            title=title,
            duration_minutes=duration,
            negative_marking=negative,
            question_specs=state["specs"],
            config={"seed": state["seed"], "corrections": state.get("corrections", 0),
                    "correction_log": state.get("correction_log", [])},
        )
        published_questions = db.scalars(select(Question).where(Question.examination_id == exam.id)).all()
        by_text = {s["text"]: s for s in state["specs"]}
        for q in published_questions:
            spec = by_text.get(q.text, {})
            db.add(QuestionVersion(id=new_id("qv_"), question_id=q.id, version=q.version,
                                   snapshot=dumps(spec), validation=dumps(q.validation), created_at=now_iso()))
        return {"exam_id": exam.id, "version": exam.version, "total_marks": exam.total_marks, "questions": len(published_questions)}

    return graph.compile()


def generate_assessment(db: Session, campaign: Campaign, kind: str, *, user_id: str = "", inject_fault: bool = False) -> dict:
    if kind not in {"aptitude", "technical"}:
        raise ValueError("Assessment kind must be aptitude or technical.")
    if campaign.state not in {"evidence_review", "shortlisted", "assessments_in_progress"}:
        raise ValueError("Assessments can be generated after evidence review starts and before grading is complete.")
    existing = db.scalars(
        select(Examination).where(Examination.campaign_id == campaign.id, Examination.kind == kind, Examination.status == "published")
    ).all()
    if existing and not inject_fault:
        # Re-generation creates a new immutable version; keep it explicit.
        pass
    blueprint = questions.build_blueprint(campaign, kind)
    previous_bp = db.scalars(
        select(AssessmentBlueprint).where(AssessmentBlueprint.campaign_id == campaign.id, AssessmentBlueprint.kind == kind)
    ).all()
    bp = AssessmentBlueprint(
        id=new_id("bp_"), campaign_id=campaign.id, kind=kind, config=dumps(blueprint),
        version=max((b.version for b in previous_bp), default=0) + 1, created_at=now_iso(),
    )
    db.add(bp)
    db.flush()
    run = start_run(db, campaign, f"generate_{kind}_assessment")
    seed = f"{campaign.id}:{kind}:v{bp.version}" + (":fault-fixture" if inject_fault else "")
    title = f"{campaign.job_title} · {'Aptitude' if kind == 'aptitude' else 'Technical'} Assessment v{bp.version}"
    cfg = loads(campaign.config, {}) or {}
    node_log: list[dict] = []
    try:
        graph = _assessment_graph(
            db, campaign, run, bp.id, blueprint, title,
            int(blueprint.get("duration_minutes", 30)), float(blueprint.get("negative_marking", 0.0)), node_log,
        )
        final_state = graph.invoke({
            "campaign_id": campaign.id, "kind": kind, "blueprint": blueprint, "seed": seed,
            "inject_fault": inject_fault, "specs": [], "corrections": 0, "correction_log": [],
        })
        run.state = dumps({
            "kind": kind, "bootstrapped_version": bp.version, "blueprint": blueprint,
            "nodes": node_log, "correction_log": final_state.get("correction_log", []),
            "published": final_state.get("published", False), "exam_id": final_state.get("exam_id", ""),
            "fault_fixture": inject_fault,
        })
        finish_run(db, run, "completed" if final_state.get("published") else "failed",
                   final_state.get("error", ""))
        db.flush()
        if not final_state.get("published"):
            raise ValueError(final_state.get("error") or "The paper was rejected by verification.")
        db.commit()
        return {
            "exam_id": final_state["exam_id"],
            "kind": kind,
            "blueprint_id": bp.id,
            "run_id": run.id,
            "corrections": final_state.get("corrections", 0),
            "correction_log": final_state.get("correction_log", []),
            "nodes": node_log,
            "fault_fixture": inject_fault,
        }
    except Exception as exc:
        if run.status == "running":
            finish_run(db, run, "failed", str(exc))
        raise


# ---------------------------------------------------------------------------
# Invitations, group discussion and outcomes
# ---------------------------------------------------------------------------

def _require_hr(campaign: Campaign, principal) -> None:
    if campaign.org_id != principal.org_id or principal.kind != "user":
        raise ValueError("You do not have access to this campaign.")


def invite_assessments(db: Session, campaign: Campaign, principal) -> dict:
    _require_hr(campaign, principal)
    if campaign.state not in {"evidence_review", "shortlisted", "assessments_in_progress"}:
        raise ValueError("Invitations can be authorized after the shortlist review.")
    apps = db.scalars(
        select(Application).where(Application.campaign_id == campaign.id, Application.status == "shortlisted")
    ).all()
    if not apps:
        raise ValueError("No shortlisted candidates. Record shortlist decisions first.")
    exam_rows = db.scalars(
        select(Examination).where(Examination.campaign_id == campaign.id, Examination.status == "published")
    ).all()
    if not exam_rows:
        raise ValueError("Generate and validate at least one assessment paper first.")
    stages = loads(campaign.plan, {}).get("stages") or []
    exam_by_kind: dict[str, Examination] = {}
    for exam in sorted(exam_rows, key=lambda e: e.version):
        exam_by_kind[exam.kind] = exam
    for stage in ("aptitude", "technical"):
        if stage in stages and stage not in exam_by_kind:
            raise ValueError(f"Generate the {stage} assessment paper before sending invitations.")
    run = start_run(db, campaign, "invite_assessments")
    sent = 0
    skipped = 0

    def _work(rec: Recorder) -> dict:
        nonlocal sent, skipped
        summaries = []
        for app in apps:
            candidate = db.get(Candidate, app.candidate_id)
            if not candidate:
                continue
            lines = []
            for kind, exam in exam_by_kind.items():
                session, _token = exams.create_session(
                    db, examination=exam, application_id=app.id, candidate_id=candidate.id,
                    accommodation_minutes=0,
                )
                lines.append(
                    f"{kind.title()} assessment: {exam.duration_minutes} minutes, {exam.total_marks:g} marks. "
                    f"Open the candidate portal to begin. Session {session.id[-8:]}."
                )
            ctx = comms.build_context(campaign, candidate, app, {"session_summary": "\n".join(lines)})
            subject, body = comms.render_template("assessment_invitation", ctx)
            invite_key = f"invite:{app.id}:{', '.join(sorted(e.id for e in exam_by_kind.values()))}"
            if db.scalar(select(EmailMessage).where(EmailMessage.idempotency_key == invite_key)):
                skipped += 1
            message, created = comms.enqueue_email(
                db, org_id=campaign.org_id, campaign=campaign, application=app, candidate=candidate,
                kind="assessment_invitation", subject=subject, body=body,
                idempotency_key=invite_key,
            )
            if created:
                sent += 1
            summaries.append({"application_id": app.id, "message_id": message.id, "status": message.status})
        return {"sent": sent, "skipped": skipped, "messages": summaries}

    try:
        out, _ = run_task(db, run, "communication", "send_authorized_invitations", _work,
                          input_data={"applications": len(apps)})
        campaign.state = "assessments_in_progress"
        campaign.updated_at = now_iso()
        checkpoint(db, run, "invitations", {"sent": sent, "skipped": skipped})
        finish_run(db, run)
        audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
              action="assessment_invitations_authorized", entity_type="campaign", entity_id=campaign.id,
              detail={"sent": sent, "skipped": skipped})
        return out
    except Exception as exc:
        finish_run(db, run, "failed", str(exc))
        raise


def create_gd_groups(db: Session, campaign: Campaign, principal, scheduled_at: str | None = None) -> dict:
    _require_hr(campaign, principal)
    apps = db.scalars(
        select(Application).where(Application.campaign_id == campaign.id, Application.status.in_(["shortlisted", "assessed"]))
    ).all()
    if not apps:
        raise ValueError("No shortlisted candidates for group discussion.")
    cfg = loads(campaign.config, {}) or {}
    section = cfg.get("group_discussion", {})
    run = start_run(db, campaign, "create_gd_groups")

    def _work(rec: Recorder) -> dict:
        groups = gd.create_groups(
            db, campaign=campaign, applications=list(apps),
            group_size=int(section.get("group_size", 4)),
            scheduled_at=scheduled_at, duration_minutes=int(section.get("duration_minutes", 20)),
        )
        invites = 0
        for group in groups:
            session = gd.ensure_session(db, group)
            for member, candidate in gd.group_members(db, group.id):
                app = db.get(Application, member.application_id)
                if not app:
                    continue
                ctx = comms.build_context(campaign, candidate, app, {
                    "gd_time": group.scheduled_at.replace("T", " ")[:16],
                    "gd_group": group.name,
                    "gd_duration": group.duration_minutes,
                })
                subject, body = comms.render_template("gd_invitation", ctx)
                message, created = comms.enqueue_email(
                    db, org_id=campaign.org_id, campaign=campaign, application=app, candidate=candidate,
                    kind="gd_invitation", subject=subject, body=body,
                    idempotency_key=f"gd_invite:{app.id}:{group.id}",
                )
                if created:
                    invites += 1
        return {"groups": [{"id": g.id, "name": g.name, "scheduled_at": g.scheduled_at, "topic": g.topic,
                            "members": len(gd.group_members(db, g.id))} for g in groups],
                "invitations_sent": invites}

    try:
        out, _ = run_task(db, run, "group_discussion", "create_groups_and_invitations", _work,
                          input_data={"candidates": len(apps)})
        checkpoint(db, run, "gd_groups", out)
        finish_run(db, run)
        audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
              action="gd_groups_created", entity_type="campaign", entity_id=campaign.id,
              detail={"groups": len(out.get("groups", []))})
        return out
    except Exception as exc:
        finish_run(db, run, "failed", str(exc))
        raise


def compile_and_open_final_review(db: Session, campaign: Campaign, principal) -> dict:
    _require_hr(campaign, principal)
    if campaign.state not in {"assessments_in_progress", "final_review"}:
        raise ValueError("Final review opens after assessment invitations are sent.")
    run = start_run(db, campaign, "compile_reports")
    apps = db.scalars(
        select(Application).where(Application.campaign_id == campaign.id,
                                  Application.status.in_(["shortlisted", "assessed", "selected", "not_selected"]))
    ).all()
    if not apps:
        raise ValueError("No candidates in the assessment stage.")
    def _work(rec: Recorder) -> dict:
        reports = []  # per attempt: a retried attempt must not list a candidate twice
        for app in apps:
            report = EvaluationAgent.compile_report(db, app, campaign)
            reports.append({
                "application_id": app.id, "reference": app.reference,
                "candidate_name": (report.get("candidate") or {}).get("name", ""),
                "coverage": report["evidence"]["coverage"], "components": report["components"],
                "missing_assessments": report["missing_assessments"],
                "objective_total": report["objective_total"],
                "assessment_exceptions": report["assessment_exceptions"],
            })
            # Validate totals deterministically through Future AGI equals (sanity check).
            total = report["objective_total"]
            if total is not None and not 0.0 <= total <= 1.0:
                raise ValueError("Compiled objective total is outside the expected range.")
        return {"reports": reports, "openings": EvaluationAgent.openings_summary(db, campaign)}

    try:
        out, _ = run_task(db, run, "evaluation", "compile_assessment_reports", _work,
                          input_data={"applications": len(apps)})
        for app in apps:  # only once every report compiled: a failed attempt leaves no candidate half-moved
            if app.status == "shortlisted":
                app.status = "assessed"
        campaign.state = "final_review"
        campaign.updated_at = now_iso()
        checkpoint(db, run, "compile_reports", {"applications": len(apps)})
        finish_run(db, run)
        audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
              action="final_review_opened", entity_type="campaign", entity_id=campaign.id,
              detail={"applications": len(apps)})
        return out
    except Exception as exc:
        finish_run(db, run, "failed", str(exc))
        raise


def finalize_selection(db: Session, campaign: Campaign, principal) -> dict:
    _require_hr(campaign, principal)
    if campaign.state != "final_review":
        raise ValueError("Final outcomes can be sent only from final review.")
    evidence_shortlisted = db.scalars(
        select(AuthorizedDecision.application_id).where(
            AuthorizedDecision.campaign_id == campaign.id,
            AuthorizedDecision.stage == "evidence",
            AuthorizedDecision.decision == "shortlist",
        )
    ).all()
    pool = set(evidence_shortlisted)
    if not pool:
        raise ValueError("No shortlisted candidates.")
    decisions: dict[str, AuthorizedDecision] = {}
    for d in sorted(
        db.scalars(
            select(AuthorizedDecision).where(
                AuthorizedDecision.campaign_id == campaign.id, AuthorizedDecision.stage == "final"
            )
        ).all(),
        key=lambda x: x.created_at,
    ):
        decisions[d.application_id] = d
    pending = pool - set(decisions)
    if pending:
        raise ValueError(f"Final decision pending for {len(pending)} candidate(s).")
    selected = [app_id for app_id in pool if decisions[app_id].decision == "selected"]
    if len(selected) > campaign.openings:
        raise ValueError("Selected candidates exceed the authorized openings.")
    # Validate compiled reports contain no arithmetic exceptions for selected candidates.
    for app_id in selected:
        app = db.get(Application, app_id)
        report = EvaluationAgent.compile_report(db, app, campaign)
        if report["assessment_exceptions"]:
            raise ValueError("Assessment arithmetic exceptions must be resolved before final communication.")
    run = start_run(db, campaign, "finalize_selection")
    sent = 0
    skipped = 0

    def _work(rec: Recorder) -> dict:
        nonlocal sent, skipped
        items = []
        for app_id in sorted(pool):
            app = db.get(Application, app_id)
            candidate = db.get(Candidate, app.candidate_id)
            decision = decisions[app_id]
            kind = "selection" if decision.decision == "selected" else "application_closed"
            ctx = comms.build_context(campaign, candidate, app)
            subject, body = comms.render_template(kind, ctx)
            message, created = comms.enqueue_email(
                db, org_id=campaign.org_id, campaign=campaign, application=app, candidate=candidate,
                kind=kind, subject=subject, body=body, idempotency_key=f"outcome:{app.id}:{decision.decision}",
            )
            if created:
                sent += 1
            else:
                skipped += 1
            app.status = "offer_pending" if decision.decision == "selected" else "closed"
            app.updated_at = now_iso()
            items.append({"application_id": app.id, "decision": decision.decision, "message_id": message.id,
                          "delivery": message.status, "kind": kind})
        return {"sent": sent, "skipped": skipped, "items": items,
                "openings": EvaluationAgent.openings_summary(db, campaign)}

    try:
        out, _ = run_task(db, run, "communication", "send_authorized_outcomes", _work,
                          input_data={"selected": len(selected), "openings": campaign.openings})
        campaign.state = "awaiting_responses"
        campaign.updated_at = now_iso()
        checkpoint(db, run, "finalize_selection", {"sent": sent, "skipped": skipped})
        finish_run(db, run)
        audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
              action="authorized_outcomes_sent", entity_type="campaign", entity_id=campaign.id,
              detail={"selected": len(selected), "sent": sent, "skipped": skipped})
        return out
    except Exception as exc:
        finish_run(db, run, "failed", str(exc))
        raise


AUTOPILOT_BUDGET_SECONDS = float(os.getenv("THENEWHR_AUTOPILOT_BUDGET_SECONDS", "300"))
STALE_RUN_SECONDS = 900


def recover_interrupted_runs(db: Session) -> int:
    """After a restart no run can still be executing: close the ones the old process left open.

    Work is resumed from campaign state, not from the dead run, so nothing is replayed blindly.
    """
    rows = db.scalars(select(AgentRun).where(AgentRun.status == "running")).all()
    for run in rows:
        run.status = "interrupted"
        run.error = "The process stopped while this run was executing. Resume from the campaign; completed steps are not repeated."
        run.finished_at = now_iso()
    db.flush()
    return len(rows)


def enforce_retention(db: Session, retention_days: int) -> int:
    """Blank resume text older than the retention period. Rows stay so references and audit history hold."""
    from .models import ResumeDocument
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    purged = 0
    for doc in db.scalars(select(ResumeDocument).where(ResumeDocument.raw_text != "")).all():
        created = parse_iso(doc.created_at)
        if created and created < cutoff:
            doc.raw_text, doc.text, doc.pages, doc.filename = "", "", "[]", "expired"
            purged += 1
    db.flush()
    return purged


def _stop(action: str, label: str) -> dict:
    return {"action": action, "label": label, "pending": [], "waiting_for": "human"}


def advance_campaign(db: Session, campaign: Campaign, principal, max_steps: int = 8) -> dict:
    """Supervisor autopilot: run routine stages until a human decision or candidate input is needed.

    Runs under the authority of the HR user who started it. It never shortlists, selects or rejects:
    those states make ``next_action`` return a human gate, which stops the loop. Each step is
    idempotent (papers per missing round, invitations and discussion groups by idempotency key), so a
    run interrupted anywhere can simply be started again.
    """
    _require_hr(campaign, principal)
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=STALE_RUN_SECONDS)
    for other in db.scalars(select(AgentRun).where(AgentRun.campaign_id == campaign.id, AgentRun.status == "running",
                                                   AgentRun.trigger == "supervisor_autopilot")).all():
        started = parse_iso(other.started_at)
        if started and started > cutoff:  # one autopilot per campaign: two would race on the same stage
            raise ValueError("The Supervisor is already working on this campaign.")
        other.status, other.error, other.finished_at = "interrupted", "Superseded by a newer run.", now_iso()
    run = start_run(db, campaign, "supervisor_autopilot")
    db.commit()  # the lock above must be visible to other requests before work starts
    stages = loads(campaign.plan, {}).get("stages") or []
    steps: list[dict] = []
    started_at = time.monotonic()
    stopped = SupervisorAgent.next_action(db, campaign)
    for _ in range(max_steps):  # bounded: no infinite agent loop
        db.refresh(campaign)  # a pause or cancel issued meanwhile takes effect at the next step boundary
        stopped = SupervisorAgent.next_action(db, campaign)
        action = stopped["action"]
        if time.monotonic() - started_at > AUTOPILOT_BUDGET_SECONDS:
            stopped = _stop("time_budget", "The run reached its time budget. Start it again to continue.")
            break
        if steps and steps[-1]["action"] == action:
            # The same step is due again without the campaign moving: stop instead of spinning.
            stopped = _stop("no_progress", f"'{action}' did not change the campaign. A person must look at it.")
            break
        try:
            if action == "evidence_review":
                out = run_evidence_review(db, campaign, principal.id)
                note = f"Evidence investigated for {out.get('processed', 0)} application(s)."
            elif action == "generate_assessments":
                kinds = [k for k in stopped.get("missing", []) if k in {"aptitude", "technical"}] or ["aptitude"]
                papers = [generate_assessment(db, campaign, k, user_id=principal.id) for k in kinds]
                note = "Papers generated and independently verified: " + ", ".join(
                    f"{p['kind']} ({p['corrections']} correction(s))" for p in papers) + "."
            elif action == "send_invitations":
                out = invite_assessments(db, campaign, principal)
                note = f"{out.get('sent', 0)} assessment invitation(s) sent to shortlisted candidates."
                has_groups = db.scalar(select(DiscussionGroup.id).where(DiscussionGroup.campaign_id == campaign.id))
                if "group_discussion" in stages and not has_groups:
                    groups = create_gd_groups(db, campaign, principal)
                    note += f" {len(groups.get('groups', []))} discussion group(s) scheduled."
            elif action == "compile_reports" and not stopped["pending"]:
                out = compile_and_open_final_review(db, campaign, principal)
                note = f"Assessment reports compiled for {len(out.get('reports', []))} candidate(s)."
            else:
                break  # human gate, paused or cancelled, waiting for candidates, or nothing left to do
        except ValueError as exc:  # a stage refused to run: escalate instead of retrying blindly
            stopped = {"action": "exception", "label": str(exc)[:300], "pending": [], "waiting_for": "human"}
            steps.append({"action": action, "status": "failed", "note": stopped["label"]})
            break
        steps.append({"action": action, "status": "completed", "note": note})
        checkpoint(db, run, f"autopilot:{action}", {"steps": steps, "state": campaign.state})
        db.commit()  # durable step boundary: a crash after this point never repeats the step
        stopped = SupervisorAgent.next_action(db, campaign)
    run.state = dumps({"steps": steps, "stopped_at": stopped, "stage": campaign.state})
    finish_run(db, run, "completed" if stopped["action"] not in {"exception", "no_progress"} else "escalated")
    audit(db, org_id=campaign.org_id, actor_type="user", actor_id=principal.id, action="supervisor_autopilot",
          entity_type="campaign", entity_id=campaign.id,
          detail={"steps": [s["action"] for s in steps], "stopped_at": stopped["action"]})
    return {"run_id": run.id, "steps": steps, "stopped_at": stopped, "state": campaign.state}


def handle_inbound_reply(db: Session, **kwargs) -> dict:
    """Response Monitoring: associate, classify, notify once. The reading of a reply never changes the offer status:
    however sure the rules and models are, that is recorded only when HR confirms it (``confirm_offer_response``)."""

    out = comms.process_inbound_reply(db, **kwargs)
    if not out.get("duplicate") and out["category"] in {"offer_acceptance", "offer_decline"}:
        out["offer_status_suggested"] = "accepted" if out["category"] == "offer_acceptance" else "declined"
    return out


def confirm_offer_response(db: Session, notification: Notification, status: str, principal, message_read: bool = False) -> dict:
    """HR records, after reading the candidate's reply, that a selected candidate accepted or declined the offer."""
    if status not in {"accepted", "declined"}:
        raise ValueError("The offer response must be accepted or declined.")
    if message_read is not True:
        # The suggested label is not the record: the person recording it states that they read the message itself.
        raise ValueError("Read the candidate's original message and confirm that you have before recording the response.")
    app = db.get(Application, notification.application_id) if notification.kind == "reply" else None
    campaign = db.get(Campaign, app.campaign_id) if app else None
    if not app or not campaign:
        raise ValueError("This notification is not a candidate reply.")
    _require_hr(campaign, principal)
    decision = db.scalar(
        select(AuthorizedDecision).where(
            AuthorizedDecision.application_id == app.id, AuthorizedDecision.stage == "final"
        ).order_by(AuthorizedDecision.created_at.desc())
    )
    if not decision or decision.decision != "selected":
        raise ValueError("Only a candidate with an authorised selection has an offer to answer.")
    meta = loads(decision.meta, {}) or {}
    meta.update(offer_status=status, offer_status_at=now_iso(), offer_status_confirmed_by=principal.id)
    decision.meta = dumps(meta)
    app.status = "offer_accepted" if status == "accepted" else "offer_declined"
    app.updated_at = now_iso()
    audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
          action="offer_response_confirmed", entity_type="application", entity_id=app.id,
          detail={"status": status, "notification_id": notification.id, "original_message_read": True})
    observability.emit("human_gate", "offer_response", {"agent": "human", "task_type": "offer_response",
                                                      "status": "recorded_by_hr", "campaign_id": campaign.id})
    notification.read = True
    db.flush()
    return {"application_id": app.id, "offer_status": status, "confirmed_by": principal.id}


def complete_campaign(db: Session, campaign: Campaign, principal) -> dict:
    _require_hr(campaign, principal)
    if campaign.state not in {"awaiting_responses", "final_review", "assessments_in_progress", "evidence_review", "accepting_applications"}:
        raise ValueError("The campaign cannot be completed from this state.")
    campaign.state = "completed"
    campaign.updated_at = now_iso()
    audit(db, org_id=campaign.org_id, campaign_id=campaign.id, actor_type="user", actor_id=principal.id,
          action="campaign_completed", entity_type="campaign", entity_id=campaign.id)
    db.flush()
    return {"campaign_id": campaign.id, "state": campaign.state}


# ---------------------------------------------------------------------------
# Read models: overview, agent operations
# ---------------------------------------------------------------------------

def org_overview(db: Session, org_id: str) -> dict:
    campaigns = db.scalars(select(Campaign).where(Campaign.org_id == org_id)).all()
    campaign_ids = [c.id for c in campaigns]
    apps = db.scalars(select(Application).where(Application.org_id == org_id)).all()
    results = db.scalars(select(AssessmentResult).where(AssessmentResult.org_id == org_id)).all()
    sessions = db.scalars(select(ExaminationSession).where(ExaminationSession.campaign_id.in_(campaign_ids))).all() if campaign_ids else []
    upcoming = [s for s in sessions if s.status in {"scheduled", "in_progress"}]
    notifications = db.scalars(
        select(Notification).where(Notification.org_id == org_id, Notification.kind == "reply")
    ).all()
    pending_decisions = 0
    remaining_openings = 0
    evidence_pending = 0
    for c in campaigns:
        if c.state == "draft":
            pending_decisions += 1
        if c.state in {"evidence_review", "final_review"}:
            pending_decisions += 1
        if c.state not in {"completed", "cancelled"}:
            remaining_openings += EvaluationAgent.openings_summary(db, c)["remaining_vacancies"]
        evidence_pending += len([a for a in apps if a.campaign_id == c.id and a.status in {"received", "evidence_ready"}])
    runs = db.scalars(
        select(AgentRun).where(AgentRun.org_id == org_id).order_by(AgentRun.started_at.desc()).limit(10)
    ).all()
    return {
        "active_campaigns": [
            {"id": c.id, "name": c.name, "job_title": c.job_title, "state": c.state, "openings": c.openings,
             "applications": len([a for a in apps if a.campaign_id == c.id]),
             "candidate_replies": len([n for n in notifications if n.campaign_id == c.id])}
            for c in campaigns if c.state not in {"completed", "cancelled"}
        ],
        "campaigns_total": len(campaigns),
        "applications_received": len(apps),
        "assessments_completed": len([r for r in results if r.kind in {"aptitude", "technical"}]),
        "upcoming_sessions": len(upcoming),
        "pending_human_decisions": pending_decisions,
        "candidate_replies": len(notifications),
        "remaining_openings": remaining_openings,
        "recent_runs": [{"id": r.id, "campaign_id": r.campaign_id, "trigger": r.trigger, "status": r.status,
                         "started_at": r.started_at, "finished_at": r.finished_at} for r in runs],
        "agents": list(AGENT_REGISTRY.values()),
        "frontend": {"future_agi_observe": bool(__import__("thenewhr.config", fromlist=["settings"]).settings.future_agi_observe),
                     "smtp_live": bool(__import__("thenewhr.config", fromlist=["settings"]).settings.smtp_enabled)},
    }


def campaign_overview(db: Session, campaign: Campaign) -> dict:
    apps = db.scalars(select(Application).where(Application.campaign_id == campaign.id)).all()
    runs = db.scalars(
        select(AgentRun).where(AgentRun.campaign_id == campaign.id).order_by(AgentRun.started_at.desc()).limit(20)
    ).all()
    exams_rows = db.scalars(select(Examination).where(Examination.campaign_id == campaign.id)).all()
    sessions = db.scalars(select(ExaminationSession).where(ExaminationSession.campaign_id == campaign.id)).all()
    syllabus = loads(campaign.config, {}) or {}
    return {
        "campaign": {
            "id": campaign.id, "name": campaign.name, "company_name": campaign.company_name,
            "job_title": campaign.job_title, "description": campaign.description, "openings": campaign.openings,
            "required_skills": loads(campaign.required_skills, []), "preferred_skills": loads(campaign.preferred_skills, []),
            "qualifications": loads(campaign.qualifications, []), "application_deadline": campaign.application_deadline,
            "state": campaign.state, "config": syllabus, "plan": loads(campaign.plan, {}),
            "created_at": campaign.created_at, "updated_at": campaign.updated_at,
        },
        "counts": {
            "applications": len(apps),
            "shortlisted": len([a for a in apps if a.status == "shortlisted"]),
            "selected": len([a for a in apps if a.status == "selected"]),
            "exams_published": len([e for e in exams_rows if e.status == "published"]),
            "sessions": len(sessions),
            "sessions_completed": len([s for s in sessions if s.status in {"submitted", "graded"}]),
            "notifications": len(db.scalars(select(Notification).where(Notification.campaign_id == campaign.id)).all()),
        },
        "next": SupervisorAgent.next_action(db, campaign),
        "openings": EvaluationAgent.openings_summary(db, campaign),
        "runs": [{"id": r.id, "trigger": r.trigger, "status": r.status, "started_at": r.started_at,
                  "finished_at": r.finished_at, "error": r.error} for r in runs],
        "assessments": [{"id": e.id, "kind": e.kind, "title": e.title, "version": e.version,
                         "status": e.status, "duration_minutes": e.duration_minutes, "total_marks": e.total_marks,
                         "published_at": e.published_at} for e in exams_rows],
    }


def agent_operations(db: Session, campaign_id: str, org_id: str) -> dict:
    runs = db.scalars(select(AgentRun).where(AgentRun.campaign_id == campaign_id, AgentRun.org_id == org_id)
                      .order_by(AgentRun.started_at.desc()).limit(20)).all()
    out = []
    for run in runs:
        tasks = db.scalars(select(AgentTask).where(AgentTask.run_id == run.id).order_by(AgentTask.created_at)).all()
        tasks_out = []
        for t in tasks:
            calls = db.scalars(select(ToolCall).where(ToolCall.task_id == t.id).order_by(ToolCall.created_at)).all()
            tasks_out.append({
                "id": t.id, "agent": t.agent, "task_type": t.task_type, "status": t.status, "attempt": t.attempt,
                "max_retries": t.max_retries, "error": t.error, "started_at": t.started_at,
                "finished_at": t.finished_at, "evidence": loads(t.evidence, []), "output": loads(t.output, {}),
                "tool_calls": [{"id": c.id, "tool": c.tool_name, "status": c.status, "latency_ms": c.latency_ms,
                                "arguments": loads(c.arguments, {}), "result": loads(c.result, {}),
                                "created_at": c.created_at} for c in calls],
            })
        checkpoints = db.scalars(select(WorkflowCheckpoint).where(WorkflowCheckpoint.run_id == run.id)
                                 .order_by(WorkflowCheckpoint.created_at)).all()
        out.append({
            "id": run.id, "workflow_id": run.workflow_id, "trigger": run.trigger, "status": run.status,
            "started_at": run.started_at, "finished_at": run.finished_at, "error": run.error,
            "state": loads(run.state, {}), "tasks": tasks_out,
            "checkpoints": [{"id": c.id, "node": c.node, "version": c.version, "at": c.created_at,
                             "state": loads(c.state, {})} for c in checkpoints],
        })
    evaluations = db.scalars(
        select(EvaluationResult).where(EvaluationResult.campaign_id == campaign_id, EvaluationResult.org_id == org_id)
        .order_by(EvaluationResult.created_at.desc()).limit(200)
    ).all()
    return {
        "runs": out,
        "evaluations": [{"id": e.id, "evaluator": e.evaluator, "mode": e.mode, "subject_type": e.subject_type,
                         "subject_id": e.subject_id, "score": e.score, "passed": e.passed,
                         "created_at": e.created_at, "detail": loads(e.detail, {})} for e in evaluations],
        "agents": list(AGENT_REGISTRY.values()),
        "checks": {
            "local_evaluation_sdk": __import__("thenewhr.evaluation", fromlist=["FI_EVALS_AVAILABLE"]).FI_EVALS_AVAILABLE,
            "observe_configured": bool(__import__("thenewhr.config", fromlist=["settings"]).settings.future_agi_observe),
        },
    }
