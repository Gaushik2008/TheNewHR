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
import os
import re

from sqlalchemy.orm import Session

from . import llm
from .models import Campaign
from .utils import dumps, loads, now_iso

MANDATORY_HUMAN_GATES = {"human_shortlist", "human_final"}

# Tasks an LLM plan may not drop: privacy, evidence, verification, human gates and communications.
CORE_TASKS = ("requirements", "intake", "privacy", "proofscreen", "human_shortlist", "question_verify",
              "question_critic", "evaluation", "human_final", "communication", "response_monitoring")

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
        names = {"aptitude": r"aptitude", "group_discussion": r"(?:group\s+discussions?|gd)",
                 "technical": r"technical", "coding": r"coding"}
        only = [s for s, pat in names.items() if re.search(rf"\b{pat}(?:\s+\w+)?\s+only\b", text)]
        if only:
            chosen_stages = only
        for stage, pat in names.items():
            if stage in chosen_stages and len(chosen_stages) > 1 and re.search(
                    rf"\b(?:no|without|skip)\s+(?:an?\s+|the\s+)?{pat}\b", text):
                chosen_stages.remove(stage)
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
        "urgency": "urgent" if re.search(r"\b(urgent\w*|asap|fast[- ]track|immediate|this week)\b", text) else "standard",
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
                       depends_on=["question_critic"], kind="deterministic"))  # rounds reach it through the critic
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
    catalog = {t["id"]: t for t in _catalog(objective)["tasks"]}
    for item in raw.get("tasks", []):
        if isinstance(item, str):  # compact form: the model picked a task id from the catalog
            if item in catalog and item not in {t["id"] for t in tasks}:
                tasks.append(dict(catalog[item], depends_on=list(catalog[item]["depends_on"])))
            continue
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
    # The model chooses rounds and optional tasks; the core pipeline is not optional.
    restored = [tid for tid in CORE_TASKS if tid in catalog and tid not in {t["id"] for t in tasks}]
    tasks += [dict(catalog[tid], depends_on=list(catalog[tid]["depends_on"])) for tid in restored]
    order = {tid: i for i, tid in enumerate(catalog)}
    tasks.sort(key=lambda t: order.get(t["id"], len(order)))
    # Re-attach human gates if the model dropped them.
    ids = {t["id"] for t in tasks}
    for t in tasks:  # dependencies on tasks the model left out are dropped
        t["depends_on"] = [d for d in t["depends_on"] if d in ids or d in baseline["human_gates"]]
    stage_tasks = {"aptitude_plan": "aptitude", "gd_plan": "group_discussion",
                   "technical_plan": "technical", "coding_plan": "coding"}
    stages = [stage for tid, stage in stage_tasks.items() if tid in ids] or baseline["stages"]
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
        "model_selected": [i for i in raw.get("tasks", []) if isinstance(i, str)],
        "validator_restored": restored,
        "stages": stages,
        "features": {**baseline["features"], "stages": stages, "coding": "coding" in stages,
                     "group_discussion": "group_discussion" in stages},
        "tasks": tasks,
        "human_gates": baseline["human_gates"],
        "constraints": baseline["constraints"],
        "created_at": now_iso(),
    }
    plan["signature"] = plan_signature(plan)
    return plan


def _catalog(objective: str) -> dict:
    """Every task the Supervisor may choose from: the baseline plan with all optional parts enabled."""
    features = objective_features(objective, None, ["aptitude", "group_discussion", "technical", "coding"])
    features.update(public_portfolio=True, accessibility=True, regulated=True, multilingual=True)
    return deterministic_plan(objective, features)


_PLAN_SYSTEM = (
    "You are the Supervisor Agent of a recruitment platform. Choose which tasks from the catalog this "
    "objective needs, in execution order. Leave out assessment rounds the objective excludes or does not "
    "need, and optional tasks (accessibility, compliance, comms_language, skillverify) that do not apply. "
    "Never remove human_shortlist or human_final: people make every hiring decision. Return JSON only."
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
    baseline_errors = validate_plan(baseline)
    if baseline_errors:  # never report an unchecked plan as valid
        result["validation"] = {"valid": False, "errors": baseline_errors}
    if use_llm is None:
        use_llm = any(name not in {"deterministic", ""} for name in llm.settings.llm_chain)
    if not use_llm:
        return result
    catalog = _catalog(objective)["tasks"]
    prompt = (
        f"Recruitment objective:\n{objective}\n\nTask catalog (id: purpose):\n"
        + "\n".join(f"{t['id']}: {t['title']}" for t in catalog)
        + '\n\nReturn JSON: {"rationale": "one short sentence", "tasks": ["task ids in order"]}'
    )
    schema = None
    try:
        raw, response = llm.chat_json(
            [{"role": "system", "content": _PLAN_SYSTEM}, {"role": "user", "content": prompt}],
            required=["tasks"], schema_hint=schema, db=db, org_id=org_id, campaign_id=campaign_id,
            task_id=task_id, purpose="supervisor_plan", max_tokens=400,
            # CPU-only local models need longer than the default request timeout for a plan.
            timeout=max(llm.settings.llm_timeout_seconds, float(os.getenv("THENEWHR_PLAN_TIMEOUT", "180"))),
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
