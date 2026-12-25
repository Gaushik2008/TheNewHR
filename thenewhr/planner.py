"""Dynamic Supervisor planning.

The Supervisor turns a natural-language recruitment objective into an execution
plan (a task DAG with agents, tools, dependencies, conditions and human gates).
A deterministic planner always produces a valid baseline. When an LLM provider is
configured, the model proposes a plan as structured JSON; the result is validated
(dependency graph, allowed agents and tools, mandatory human gates, no automated
ranking or rejection) and repaired or replaced when it fails validation.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from sqlalchemy.orm import Session

from . import llm
from .models import Campaign
from .utils import dumps, loads, now_iso

MANDATORY_HUMAN_GATES = {"human_shortlist", "human_final"}

DECISION_WORDS = re.compile(
    r"\b(auto[- ]?(?:reject|rank|hire|select)|reject\s+candidate|rank\s+candidates?|"
    r"final\s+(?:decision|selection)\s+by\s+(?:ai|agent|model)|score\s+candidates?\s+for\s+rejection)\b",
    re.I,
)


def objective_features(objective: str, config: dict | None = None, stages: list[str] | None = None) -> dict:
    """Deterministic reading of the objective that shapes the plan."""
    text = (objective or "").lower()
    cfg = config or {}
    chosen_stages = list(stages or cfg.get("stages") or [])
    if not chosen_stages:
        chosen_stages = ["aptitude", "group_discussion", "technical", "coding"]
        if re.search(r"\bno\s+group\s+discussion|skip\s+(the\s+)?gd|without\s+(a\s+)?group\s+discussion", text):
            chosen_stages.remove("group_discussion")
    features = {
        "stages": chosen_stages,
        "coding": "coding" in chosen_stages,
        "group_discussion": "group_discussion" in chosen_stages,
        "role_family": "general",
        "seniority": "mid",
        "volume": "single",
        "regulated": bool(re.search(r"\b(finance|bank|healthcare|medical|insurance|government|public sector|regulated)\b", text)),
        "security_sensitive": bool(re.search(r"\b(security|cyber|penetration|infrastructure|devops|platform)\b", text)),
        "public_portfolio": bool(re.search(r"\b(github|portfolio|open[- ]source|public repositor)\b", text)),
        "accessibility": bool(re.search(r"\b(accessib\w*|accommodations?|disabilit\w*|screen reader|assistive)\b", text)),
        "urgency": "urgent" if re.search(r"\b(urgent|asap|fast[- ]track|immediate|this week)\b", text) else "standard",
        "seniority_lead": bool(re.search(r"\b(senior|lead|principal|staff|architect|manager)\b", text)),
        "intern": bool(re.search(r"\b(intern|graduate|entry[- ]level|fresher|junior)\b", text)),
        "multilingual": bool(re.search(r"\b(bilingual|multilingual|hindi|spanish|french|german|regional language)\b", text)),
    }
    if re.search(r"\b(frontend|front[- ]end|react|ui|ux)\b", text):
        features["role_family"] = "frontend"
    elif re.search(r"\b(backend|back[- ]end|api|server)\b", text):
        features["role_family"] = "backend"
    elif re.search(r"\b(data|analytics|science|ml|machine learning|ai)\b", text):
        features["role_family"] = "data_ai"
    elif re.search(r"\b(devops|platform|infrastructure|cloud)\b", text):
        features["role_family"] = "platform"
    elif re.search(r"\b(security|cyber)\b", text):
        features["role_family"] = "security"
    if features["seniority_lead"]:
        features["seniority"] = "senior"
    elif features["intern"]:
        features["seniority"] = "entry"
    m = re.search(r"\b(\d{1,3})\s+(?:openings?|positions?|vacanc|roles?|hires?)\b", text)
    if m:
        features["volume"] = "bulk" if int(m.group(1)) >= 5 else "single"
    if re.search(r"\b(hackathon|assessment day|campus|walk[- ]in)\b", text):
        features["volume"] = "bulk"
    return features


def _task(task_id: str, title: str, agent: str, tool: str, *, depends_on: list[str] | None = None,
          kind: str = "deterministic", condition: str = "", parallel_group: int = 0,
          description: str = "") -> dict:
    return {
        "id": task_id, "title": title, "agent": agent, "tool": tool,
        "depends_on": list(depends_on or []), "kind": kind, "condition": condition,
        "parallel_group": parallel_group, "description": description,
    }


def deterministic_plan(objective: str, features: dict) -> dict:
    """Baseline plan that varies with the objective while keeping human gates fixed."""
    stages = features["stages"]
    tasks: list[dict] = [
        _task("requirements", "Extract hiring requirements from the objective", "supervisor", "extract_requirements",
              kind="deterministic", description="Deterministic requirement extraction with role and skill parsing."),
        _task("intake", "Receive applications and check duplicates", "application_intake", "parse_document",
              depends_on=["requirements"]),
        _task("privacy", "Sanitize résumé text and block prompt injection", "privacy", "sanitize_resume",
              depends_on=["intake"]),
        _task("proofscreen", "Investigate résumé evidence with exact citations", "proofscreen", "screen_resume",
              depends_on=["privacy"]),
    ]
    evidence_dep = ["privacy"]
    if features["public_portfolio"]:
        tasks.append(_task(
            "skillverify", "Verify public repository ownership and languages", "skillverify", "github_observe",
            depends_on=["privacy"], parallel_group=1,
            description="Public work is checked only when the objective asks for it. Missing work is never penalized.",
        ))
        evidence_dep = ["proofscreen", "skillverify"]
    else:
        tasks.append(_task(
            "skillverify", "Record public evidence status when a profile is supplied", "skillverify", "github_observe",
            depends_on=["privacy"], parallel_group=1, condition="if_public_profile_present",
        ))
        evidence_dep = ["proofscreen", "skillverify"]
    if features["accessibility"]:
        tasks.append(_task(
            "accessibility", "Plan assessment accommodations and accessible formats", "supervisor", "plan_accommodations",
            depends_on=["requirements"], kind="deterministic",
        ))
    if features["regulated"] or features["security_sensitive"]:
        tasks.append(_task(
            "compliance", "Record audit and evidence-integrity checks for the objective", "supervisor", "audit_security",
            depends_on=["requirements"], kind="deterministic",
            description="Adds explicit audit checkpoints; does not change candidate evaluation.",
        ))
    tasks.append(_task(
        "human_shortlist", "Human shortlist review after evidence investigation", "human", "human_gate",
        depends_on=evidence_dep, kind="human", description="Consequential step. No agent can shortlist or reject.",
    ))
    stage_deps = ["human_shortlist"]
    if "aptitude" in stages:
        tasks.append(_task("aptitude_plan", "Plan aptitude topics and difficulty mix", "question_generator", "plan_question_topics",
                           depends_on=["human_shortlist"], kind="llm"))
    if "technical" in stages:
        tasks.append(_task("technical_plan", "Generate role-specific technical topics", "question_generator", "generate_topics",
                           depends_on=["human_shortlist"], kind="llm", parallel_group=2))
    if "coding" in stages:
        tasks.append(_task("coding_plan", "Select coding problems with public and hidden cases", "question_generator", "plan_coding_tasks",
                           depends_on=["human_shortlist"], kind="deterministic"))
    if features["group_discussion"]:
        tasks.append(_task("gd_plan", "Generate neutral group discussion topics", "group_discussion", "plan_gd_topics",
                           depends_on=["human_shortlist"], kind="llm"))
    question_deps = [t["id"] for t in tasks if t["id"].endswith("_plan")]
    tasks.append(_task("question_verify", "Independently validate questions and answer keys", "question_verifier", "verify_paper",
                       depends_on=question_deps, kind="deterministic"))
    tasks.append(_task("question_critic", "Critic review and correction loop", "critic", "review_paper",
                       depends_on=["question_verify"], kind="deterministic"))
    tasks.append(_task("comms_draft", "Draft candidate communication from approved template facts", "communication", "draft_communication",
                       depends_on=["human_shortlist"], kind="llm", parallel_group=3))
    tasks.append(_task("comms_review", "Check drafted communication for accurate facts and safe claims", "critic", "review_communication",
                       depends_on=["comms_draft"], kind="deterministic", condition="if_draft_created"))
    if features["multilingual"]:
        tasks.append(_task("comms_language", "Record bilingual communication requirement for human review", "communication", "plan_multilingual",
                           depends_on=["comms_draft"], kind="deterministic", condition="if_multilingual"))
    tasks.append(_task("evaluation", "Compile objective assessment evidence", "evaluation", "compile_reports",
                       depends_on=["aptitude_plan", "question_critic"], kind="deterministic"))
    tasks.append(_task("human_final", "Human-authorized final selection", "human", "human_gate",
                       depends_on=["evaluation"], kind="human",
                       description="Consequential step. Requires explicit confirmation and a review note."))
    tasks.append(_task("communication", "Send authorized outcome communications", "communication", "send_outcome_email",
                       depends_on=["human_final"], kind="deterministic"))
    tasks.append(_task("response_monitoring", "Monitor replies, classify and notify HR", "response_monitoring", "process_reply",
                       depends_on=["communication"], kind="deterministic"))
    plan = {
        "objective": objective,
        "version": 1,
        "planner": "deterministic",
        "stages": stages,
        "features": features,
        "tasks": tasks,
        "human_gates": ["human_shortlist", "human_final"],
        "constraints": [
            "No autonomous candidate rejection, ranking or final employment decision.",
            "Deterministic validation of arithmetic, objective grading, evidence integrity and authorization.",
             "Public evidence is never used as a penalty when missing.",
        ],
        "created_at": now_iso(),
    }
    plan["signature"] = plan_signature(plan)
    return plan


def plan_signature(plan: dict) -> str:
    material = "|".join(sorted(f"{t['id']}:{t['agent']}:{','.join(t.get('depends_on') or [])}" for t in plan.get("tasks", [])))
    return hashlib.sha256((material + "|" + ",".join(plan.get("stages", []))).encode()).hexdigest()[:16]


def validate_plan(plan: dict) -> list[str]:
    """Deterministic validation of a proposed plan."""
    errors: list[str] = []
    if not isinstance(plan, dict):
        return ["Plan must be an object."]
    tasks = plan.get("tasks")
    if not isinstance(tasks, list) or len(tasks) < 4:
        return ["A plan needs at least four tasks."]
    if len(tasks) > 40:
        errors.append("A plan cannot have more than 40 tasks.")
    ids: list[str] = []
    for task in tasks:
        if not isinstance(task, dict):
            errors.append("Every task must be an object.")
            continue
        tid = str(task.get("id") or "").strip()
        if not tid or not re.fullmatch(r"[a-z0-9_]{2,40}", tid):
            errors.append(f"Invalid task id: {tid!r}.")
            continue
        if tid in ids:
            errors.append(f"Duplicate task id: {tid}.")
        ids.append(tid)
        if not str(task.get("title") or "").strip():
            errors.append(f"Task {tid} has no title.")
        if len(str(task.get("title"))) > 160:
            errors.append(f"Task {tid} title is too long.")
        if not isinstance(task.get("depends_on", []), list):
            errors.append(f"Task {tid} dependencies must be a list.")
        text = f"{task.get('title', '')} {task.get('description', '')} {task.get('tool', '')}"
        if DECISION_WORDS.search(text):
            errors.append(f"Task {tid} asks an agent to make an employment decision.")
    allowed_agents = {
        "supervisor", "application_intake", "privacy", "proofscreen", "skillverify",
        "question_generator", "question_verifier", "aptitude_examiner", "technical_examiner",
        "coding_evaluator", "group_discussion", "evaluation", "communication", "response_monitoring",
        "critic", "human",
    }
    for task in tasks:
        if isinstance(task, dict) and task.get("agent") not in allowed_agents:
            errors.append(f"Task {task.get('id')} uses an unknown agent: {task.get('agent')!r}.")
    id_set = set(ids)
    graph: dict[str, list[str]] = {}
    for task in tasks:
        if not isinstance(task, dict) or task.get("id") not in id_set:
            continue
        deps = [d for d in (task.get("depends_on") or []) if isinstance(d, str)]
        for dep in deps:
            if dep not in id_set:
                errors.append(f"Task {task['id']} depends on unknown task {dep}.")
        graph[task["id"]] = deps
    # Cycle check (depth-first).
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> bool:
        if node in visiting:
            return True
        if node in visited:
            return False
        visiting.add(node)
        for dep in graph.get(node, []):
            if dep in graph and visit(dep):
                return True
        visiting.discard(node)
        visited.add(node)
        return False

    if any(visit(node) for node in list(graph)):
        errors.append("The task dependencies contain a cycle.")
    human_tasks = {t.get("id") for t in tasks if isinstance(t, dict) and t.get("agent") == "human"}
    for gate in MANDATORY_HUMAN_GATES:
        if gate not in human_tasks:
            errors.append(f"Mandatory human gate missing: {gate}.")
    return errors


def _normalise_llm_plan(raw: dict, objective: str, baseline: dict) -> dict:
    """Keep validated LLM tasks, repair structure and restore mandatory gates."""
    tasks = []
    for item in raw.get("tasks", []):
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "llm").lower()
        if kind not in {"llm", "deterministic", "human", "conditional"}:
            kind = "llm"
        if item.get("agent") == "human":
            kind = "human"
        tasks.append(_task(
            str(item.get("id")), str(item.get("title"))[:160], str(item.get("agent")),
            str(item.get("tool") or "reason")[:80],
            depends_on=[str(d) for d in (item.get("depends_on") or [])],
            kind=kind, condition=str(item.get("condition") or "")[:80],
            parallel_group=int(item.get("parallel_group") or 0),
            description=str(item.get("description") or "")[:300],
        ))
    # Re-attach human gates if the model dropped them.
    ids = {t["id"] for t in tasks}
    for gate in baseline["human_gates"]:
        source = next((t for t in baseline["tasks"] if t["id"] == gate), None)
        if source and gate not in ids:
            tasks.append(source)
    # Every non-human, non-gate task must depend on something unless it is first.
    roots = [t for t in tasks if not t["depends_on"] and t["agent"] != "human"]
    if len(roots) > 2:
        # Connect extra roots to the requirements task when it exists.
        anchor = "requirements" if "requirements" in ids else None
        if anchor:
            for t in roots:
                if t["id"] != anchor:
                    t["depends_on"] = [anchor]
    plan = {
        "objective": objective,
        "version": 1,
        "planner": "llm",
        "model_rationale": str(raw.get("rationale") or "")[:600],
        "stages": baseline["stages"],
        "features": baseline["features"],
        "tasks": tasks,
        "human_gates": baseline["human_gates"],
        "constraints": baseline["constraints"],
        "created_at": now_iso(),
    }
    plan["signature"] = plan_signature(plan)
    return plan


_PLAN_SYSTEM = (
    "You are the Supervisor Agent of a recruitment platform. Build a task plan as strict JSON. "
    "Rules: never plan autonomous rejection, ranking, hiring or final selection; keep tasks human_review "
    "gates at ids human_shortlist and human_final; agents must be one of: supervisor, application_intake, "
    "privacy, proofscreen, skillverify, question_generator, question_verifier, evaluation, group_discussion, "
    "communication, response_monitoring, critic, human. Dependencies must form a DAG. 8 to 16 tasks. "
    "Only plan tasks that match the objective. Return JSON only."
)


def preview_plan(objective: str, *, config: dict | None = None, stages: list[str] | None = None,
                 use_llm: bool | None = None, db: Session | None = None,
                 org_id: str = "", campaign_id: str = "", task_id: str = "") -> dict:
    """Build a validated plan, with optional LLM drafting and fallback."""
    objective = (objective or "").strip()
    features = objective_features(objective, config, stages)
    baseline = deterministic_plan(objective, features)
    result = {
        "plan": baseline,
        "source": "deterministic",
        "provider": "",
        "model": "",
        "cost_usd": 0.0,
        "latency_ms": 0.0,
        "errors": [],
        "validation": {"valid": True, "errors": []},
        "features": features,
    }
    if use_llm is None:
        use_llm = any(name not in {"deterministic", ""} for name in llm.settings.llm_chain)
    if not use_llm:
        return result
    prompt = (
        f"Recruitment objective:\n{objective}\n\n"
        f"Detected stages: {', '.join(features['stages']) or 'none'}\n"
        f"Detected features: {dumps(features)}\n"
        f"Baseline required human gates: {', '.join(baseline['human_gates'])}\n\n"
        "Return JSON with keys: rationale (one short sentence) and tasks (array of {id, title, agent, "
        "tool, kind, depends_on, condition, parallel_group}). kind is one of llm, deterministic, human, "
        "conditional. Use 8 to 14 tasks. Keep titles under 12 words. No prose outside the JSON."
    )
    schema = {"rationale": "why this plan fits the objective", "tasks": [
        {"id": "plan_requirements", "title": "", "agent": "", "tool": "", "kind": "llm",
         "depends_on": [], "condition": "", "parallel_group": 0}
    ]}
    try:
        raw, response = llm.chat_json(
            [{"role": "system", "content": _PLAN_SYSTEM}, {"role": "user", "content": prompt}],
            required=["tasks"], schema_hint=schema, db=db, org_id=org_id, campaign_id=campaign_id,
            task_id=task_id, purpose="supervisor_plan", max_tokens=1800,
        )
        candidate = _normalise_llm_plan(raw, objective, baseline)
        errors = validate_plan(candidate)
        if errors:
            result["errors"] = ["LLM plan rejected by deterministic validation: " + "; ".join(errors[:6])]
            result["validation"] = {"valid": False, "errors": errors}
        else:
            result.update({
                "plan": candidate, "source": "llm", "provider": response.provider, "model": response.model,
                "cost_usd": response.cost_usd, "latency_ms": response.latency_ms,
                "validation": {"valid": True, "errors": []},
            })
    except Exception as exc:
        result["errors"] = [f"LLM planning unavailable, deterministic plan kept: {str(exc)[:240]}"]
    return result


def save_plan(db: Session, campaign: Campaign, plan_result: dict) -> None:
    meta = loads(campaign.plan, {}) or {}
    meta["execution_plan"] = plan_result["plan"]
    meta["plan_source"] = plan_result["source"]
    meta["plan_validation"] = plan_result["validation"]
    meta["stages"] = plan_result["plan"].get("stages", meta.get("stages") or [])
    campaign.plan = dumps(meta)
    campaign.updated_at = now_iso()
    db.flush()
