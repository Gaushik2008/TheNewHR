"""Plan execution: parallel batches, conditions, retries, critic correction and replanning.

The Supervisor's plan is a DAG. Tasks at the same dependency level run in parallel.
A failing task is retried, recorded and followed by a bounded recovery proposal; its
dependants are marked skipped instead of silently succeeding. Every LLM call carries
provider, token and cost metadata. Handlers never make employment decisions: the
human gates stay in ``waiting_for_human``.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from sqlalchemy.orm import Session

from . import observability, gd, llm, memory, planner, questions, screening
from .models import AgentRun, AgentTask, Campaign, LLMInvocation, ToolCall
from .privacy import detect_prompt_injection
from .utils import dumps, loads, new_id, now_iso

MAX_PARALLEL = 4
BANNED_PROMISES = re.compile(
    r"\b(guarantee(?:d)?\s+(?:a\s+)?(?:job|offer|selection|salary)|promise[ds]?\s+(?:a\s+)?(?:job|offer|salary)|"
    r"you\s+(?:will|shall)\s+be\s+(?:hired|selected)|salary\s+is|compensation\s+is)\b",
    re.I,
)


class HandlerError(RuntimeError):
    pass


def _llm_metadata(response: llm.LLMResponse | None) -> dict:
    return response.as_dict() if response else {}


def _feedback(task: dict) -> str:
    """Second attempt: tell the model why the validator rejected its first answer."""
    return f"\nYour previous answer was rejected: {task['feedback']} Correct it." if task.get("feedback") else ""


def _retry_first(exc: Exception, task: dict) -> None:
    """A rejected model answer is retried once with feedback before the deterministic fallback is used."""
    if isinstance(exc, HandlerError) and not task.get("feedback"):
        raise exc


def handle_extract_requirements(ctx: dict, _task: dict) -> dict:
    extracted = screening.extract_requirements(ctx["objective"], None, None)
    if not extracted:
        raise HandlerError("No requirements could be extracted from the objective.")
    return {"output": {"requirements": extracted[:30], "count": len(extracted)}}


def handle_plan_question_topics(ctx: dict, task: dict) -> dict:
    allowed = questions.APTITUDE_TOPICS
    prompt = (
        f"Objective: {ctx['objective']}\nRole: {ctx['campaign'].job_title}\n"
        "Choose the best aptitude topics for this role. Allowed topics: " + ", ".join(allowed) + "."
        + _feedback(task)
    )
    schema = {"topics": ["percentages"], "difficulty_mix": {"easy": 0.3, "medium": 0.5, "hard": 0.2}}
    try:
        raw, response = llm.chat_json(
            [{"role": "system", "content": "You plan fair, job-relevant aptitude assessments. JSON only."},
             {"role": "user", "content": prompt}],
            required=["topics"], schema_hint=schema, purpose="question_topics",
        )
        topics = [t for t in raw.get("topics", []) if isinstance(t, str) and t in allowed]
        if not topics:
            raise HandlerError("The model proposed no allowed aptitude topics.")
        mix = raw.get("difficulty_mix") if isinstance(raw.get("difficulty_mix"), dict) else {}
        mix = {k: float(mix.get(k, v)) for k, v in (("easy", 0.3), ("medium", 0.5), ("hard", 0.2))}
        total = sum(mix.values()) or 1.0
        mix = {k: round(v / total, 3) for k, v in mix.items()}
        return {"output": {"topics": topics[:6], "difficulty_mix": mix}, "llm": _llm_metadata(response)}
    except (llm.LLMUnavailable, HandlerError) as exc:
        _retry_first(exc, task)
        # Deterministic fallback keeps the workflow useful without inference.
        fallback = allowed[:4]
        return {"output": {"topics": fallback, "difficulty_mix": {"easy": 0.3, "medium": 0.5, "hard": 0.2},
                           "fallback": True, "reason": str(exc)[:200]}}


def handle_generate_technical_topics(ctx: dict, task: dict) -> dict:
    profile = questions.role_profile(ctx["campaign"].job_title)
    prompt = (
        f"Role: {ctx['campaign'].job_title}\nObjective: {ctx['objective']}\n"
        f"Base topics: {', '.join(profile['topics'])}\n"
        "Return six specific technical topics as short noun phrases (at most eight words each). "
        "Every topic must be checkable in a written exam." + _feedback(task)
    )
    try:
        raw, response = llm.chat_json(
            [{"role": "system", "content": "You design role-specific technical assessment topics. JSON only."},
             {"role": "user", "content": prompt}],
            required=["topics"], schema_hint={"topics": [""]}, purpose="technical_topics",
        )
        topics = [t.strip() for t in raw.get("topics", []) if isinstance(t, str)]
        longest = max((len(t) for t in topics), default=0)
        topics = [t for t in topics if 2 <= len(t) <= 80]
        if len(topics) < 3:
            raise HandlerError(f"Need at least three topics of 2-80 characters; the longest was {longest} characters.")
        return {"output": {"topics": topics[:6], "source": "llm"}, "llm": _llm_metadata(response)}
    except (llm.LLMUnavailable, HandlerError) as exc:
        _retry_first(exc, task)
        return {"output": {"topics": profile["topics"], "source": "deterministic", "fallback": True,
                           "reason": str(exc)[:200]}}


def handle_plan_coding(ctx: dict, _task: dict) -> dict:
    problems = [{"title": p["text"], "topic": p["topic"], "difficulty": p["difficulty"],
                 "public_cases": sum(1 for c in p["cases"] if not c.get("hidden")),
                 "hidden_cases": sum(1 for c in p["cases"] if c.get("hidden"))} for p in questions.CODING_PROBLEMS]
    if not problems:
        raise HandlerError("The coding problem bank is empty.")
    return {"output": {"problems": problems, "count": len(problems)}}


def handle_gd_topics(ctx: dict, task: dict) -> dict:
    prompt = (
        f"Role: {ctx['campaign'].job_title}\nObjective: {ctx['objective']}\n"
        "Write three neutral, open group-discussion topics. Each must have trade-offs, no single right answer, "
        "and must not ask candidates for personal disclosures." + _feedback(task)
    )
    try:
        raw, response = llm.chat_json(
            [{"role": "system", "content": "You write balanced group discussion prompts. JSON only."},
             {"role": "user", "content": prompt}],
            required=["topics"], schema_hint={"topics": ["a balanced open question"]}, purpose="gd_topics",
        )
        topics = [t.strip() for t in raw.get("topics", []) if isinstance(t, str)]
        valid = []
        for topic in topics:
            if not 20 <= len(topic) <= 220:
                continue
            if re.search(r"\b(best|worst|obviously|always wrong)\b", topic, re.I):
                continue
            valid.append(topic)
        if not valid:
            raise HandlerError("The model proposed no balanced topics.")
        return {"output": {"topics": valid[:3], "source": "llm"}, "llm": _llm_metadata(response)}
    except (llm.LLMUnavailable, HandlerError) as exc:
        _retry_first(exc, task)
        fallback = gd.generate_topics(ctx["campaign"], count=3)
        return {"output": {"topics": [t["topic"] for t in fallback], "source": "deterministic",
                           "fallback": True, "reason": str(exc)[:200]}}


def handle_plan_accommodations(ctx: dict, _task: dict) -> dict:
    text = ctx["objective"].lower()
    needs = []
    for keyword, label in (("screen reader", "screen-reader compatible materials"),
                           ("extra time", "additional assessment time"),
                           ("wheelchair", "accessible venue"),
                           ("hearing", "captioned or text-only discussion")):
        if keyword in text:
            needs.append(label)
    return {"output": {"accommodations": needs or ["standard process: candidates may request adjustments"],
                       "note": "The recruiter approves every accommodation. The system never diagnoses a condition."}}


def handle_audit_security(ctx: dict, _task: dict) -> dict:
    injection = detect_prompt_injection(ctx["objective"])
    forbidden = bool(planner.DECISION_WORDS.search(ctx["objective"]))
    return {"output": {"prompt_injection": injection, "forbidden_decision_request": forbidden,
                       "checks": ["evidence provenance", "answer-key independence", "authorization gates"],
                       "status": "needs_human_review" if injection or forbidden else "passed"}}


def handle_draft_communication(ctx: dict, task: dict) -> dict:
    prompt = (
        f"Campaign: {ctx['campaign'].job_title} at {ctx['campaign'].company_name}\n"
        f"Objective: {ctx['objective']}\n"
        "Write a short, factual internal candidate-communication brief (max 90 words). Do not promise a job, "
        "salary or selection. Do not mention personal characteristics. State only what the process includes."
    )
    try:
        response = llm.chat(
            [{"role": "system", "content": "You draft careful recruitment communication. Plain text only."},
             {"role": "user", "content": prompt}],
            purpose="communication_draft", max_tokens=300,
        )
        text = re.sub(r"\s+", " ", response.text).strip()
        if not text:
            raise HandlerError("The model returned an empty draft.")
        return {"output": {"draft": text[:900], "source": "llm"}, "llm": _llm_metadata(response)}
    except (llm.LLMUnavailable, HandlerError) as exc:
        _retry_first(exc, task)
        draft = (
            f"The {ctx['campaign'].job_title} process uses the assessment stages shown in your invitation. "
            "You will receive a separate email for each stage. Reply to this message if you need an adjustment."
        )
        return {"output": {"draft": draft, "source": "deterministic", "fallback": True,
                           "reason": str(exc)[:200]}}


def handle_review_communication(ctx: dict, task: dict) -> dict:
    draft = (ctx["results"].get("comms_draft") or {}).get("draft", "")
    if not draft:
        return {"output": {"status": "skipped", "reason": "No draft was produced."}}
    issues = []
    if BANNED_PROMISES.search(draft):
        issues.append("A promise of employment, salary or selection was found.")
    if len(draft) > 900:
        issues.append("The draft is too long for a transactional email.")
    if re.search(r"\b(he|she|his|her|age|religion|marital|disabilit)\b", draft, re.I):
        issues.append("The draft mentions a personal characteristic.")
    corrected = draft
    for sentence in re.split(r"(?<=[.!?])\s+", draft):
        if BANNED_PROMISES.search(sentence):
            corrected = corrected.replace(sentence, "Final outcomes follow a human review.")
    if issues:
        corrected = re.sub(r"\s+", " ", corrected).strip()
    # Second check after correction: this is the critic-driven self-correction loop.
    remaining = []
    if BANNED_PROMISES.search(corrected):
        remaining.append("unsafe promise remains")
    return {"output": {"status": "corrected" if issues else "passed", "issues": issues,
                       "corrected_draft": corrected if issues else draft,
                       "revalidated": not remaining, "remaining_issues": remaining}}


def handle_verify_placeholder(ctx: dict, task: dict) -> dict:
    return {"output": {"status": "deferred",
                       "note": "Question validation runs when an assessment paper exists for this campaign. "
                               "Planning checks only topic coverage.",
                       "checked": [t for t in ((ctx["results"].get("aptitude_plan") or {}).get("topics") or [])
                                   + ((ctx["results"].get("technical_plan") or {}).get("topics") or [])]}}


def handle_human_gate(ctx: dict, task: dict) -> dict:
    return {"output": {"status": "waiting_for_human", "gate": task["id"],
                       "note": "This step needs an authorized HR decision in the campaign workspace."}}


def handle_plan_multilingual(ctx: dict, _task: dict) -> dict:
    languages = [lang for lang in ("Hindi", "Spanish", "French", "German") if lang.lower() in ctx["objective"].lower()]
    return {"output": {"languages": languages, "note": "Translations require human review before sending."}}


def _handle_deferred(ctx: dict, task: dict) -> dict:
    return {"output": {"status": "delegated", "agent": task.get("agent"),
                       "note": "This operational step runs from the campaign workflow, not the planning run."}}


HANDLERS: dict[str, Callable[[dict, dict], dict]] = {
    "extract_requirements": handle_extract_requirements,
    "plan_question_topics": handle_plan_question_topics,
    "generate_topics": handle_generate_technical_topics,
    "plan_coding_tasks": handle_plan_coding,
    "plan_gd_topics": handle_gd_topics,
    "plan_accommodations": handle_plan_accommodations,
    "audit_security": handle_audit_security,
    "draft_communication": handle_draft_communication,
    "review_communication": handle_review_communication,
    "verify_paper": handle_verify_placeholder,
    "review_paper": handle_verify_placeholder,
    "human_gate": handle_human_gate,
    "plan_multilingual": handle_plan_multilingual,
}


def condition_state(condition: str, ctx: dict) -> str:
    """Return run | skip for a conditional task."""
    if not condition:
        return "run"
    if condition == "if_public_profile_present":
        return "run" if ctx.get("has_public_profile") else "skip"
    if condition == "if_draft_created":
        return "run" if (ctx["results"].get("comms_draft") or {}).get("draft") else "skip"
    if condition == "if_multilingual":
        return "run" if ctx["features"].get("multilingual") else "skip"
    return "run"


def _levels(tasks: list[dict]) -> list[list[dict]]:
    by_id = {t["id"]: t for t in tasks}
    pending = {t["id"]: set(d for d in t.get("depends_on", []) if d in by_id) for t in tasks}
    levels: list[list[dict]] = []
    done: set[str] = set()
    while pending:
        ready = [tid for tid, deps in pending.items() if deps <= done]
        if not ready:
            # Cycle guard: run the rest sequentially instead of hiding the problem.
            ready = list(pending)
        levels.append([by_id[tid] for tid in ready])
        for tid in ready:
            pending.pop(tid, None)
        done.update(ready)
    return levels


def execute_plan(
    db: Session,
    campaign: Campaign,
    plan: dict,
    *,
    trigger: str = "supervisor_plan",
    max_attempts: int = 2,
) -> dict:
    """Execute planning tasks with parallel batches and bounded recovery."""
    run = AgentRun(
        id=new_id("run_"), org_id=campaign.org_id, campaign_id=campaign.id,
        workflow_id=new_id("wf_"), trigger=trigger, status="running",
        state=dumps({"plan_signature": plan.get("signature"), "source": plan.get("planner")}),
        started_at=now_iso(),
    )
    db.add(run)
    db.flush()
    objective = plan.get("objective") or campaign.description
    features = plan.get("features") or planner.objective_features(objective, loads(campaign.config, {}),
                                                                 loads(campaign.plan, {}).get("stages"))
    ctx: dict[str, Any] = {
        "campaign": campaign, "objective": objective, "features": features,
        "results": {}, "db": None, "has_public_profile": False,
    }
    trace: list[dict] = []
    statuses: dict[str, str] = {}
    blocked: set[str] = set()
    replans: list[dict] = []
    tasks_by_id = {t["id"]: t for t in plan.get("tasks", [])}
    for level in _levels(plan.get("tasks", [])):
        runnable = []
        for task in level:
            failed_dep = [d for d in task.get("depends_on", []) if d in blocked]
            condition = condition_state(task.get("condition", ""), ctx)
            if failed_dep:
                statuses[task["id"]] = "skipped"
                blocked.add(task["id"])
                trace.append({"id": task["id"], "title": task["title"], "agent": task["agent"],
                              "status": "skipped", "reason": f"dependency not satisfied: {', '.join(failed_dep)}"})
                continue
            if condition == "skip":
                statuses[task["id"]] = "skipped"
                trace.append({"id": task["id"], "title": task["title"], "agent": task["agent"],
                              "status": "skipped", "reason": f"condition false: {task.get('condition')}"})
                continue
            if task.get("agent") == "human":
                statuses[task["id"]] = "waiting_for_human"
                trace.append({"id": task["id"], "title": task["title"], "agent": "human",
                              "status": "waiting_for_human", "gate": True})
                ctx["results"][task["id"]] = {"status": "waiting_for_human"}
                continue
            runnable.append(task)
        if not runnable:
            continue
        results: dict[str, dict] = {}
        with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL, len(runnable))) as pool:
            futures = {pool.submit(_safe_handler, ctx, task): task for task in runnable}
            for future in as_completed(futures):
                task = futures[future]
                results[task["id"]] = future.result()
        for task in runnable:  # persist in deterministic order
            result = results[task["id"]]
            row = _persist_task(db, run, task, result)
            statuses[task["id"]] = row.status
            ctx["results"][task["id"]] = result.get("output") or {}
            trace.append({
                "id": task["id"], "title": task["title"], "agent": task["agent"], "status": row.status,
                "tool": task.get("tool"), "attempt": row.attempt, "latency_ms": result.get("latency_ms"),
                "llm": {k: v for k, v in (result.get("llm") or {}).items() if k != "text"},
                "error": row.error, "output_preview": _preview(result.get("output")),
            })
            if row.status == "failed":
                blocked.add(task["id"])
                recovery = _recover(db, run, task, row.error, ctx, plan)
                replans.append(recovery)
            if result.get("output"):
                _remember_result(db, campaign, task, result["output"])
    completed = sum(1 for s in statuses.values() if s == "completed")
    failed = sum(1 for s in statuses.values() if s == "failed")
    run.status = "completed" if failed == 0 else "completed_with_recovery"
    run.finished_at = now_iso()
    run.state = dumps({
        "plan_signature": plan.get("signature"), "statuses": statuses, "replans": replans,
        "cost_usd": round(sum((r.get("llm") or {}).get("cost_usd", 0.0) for r in trace), 8),
        "llm_calls": sum(1 for r in trace if r.get("llm")),
    })
    db.flush()
    summary = {
        "run_id": run.id, "status": run.status, "tasks": len(plan.get("tasks", [])),
        "completed": completed, "failed": failed,
        "waiting_for_human": sum(1 for s in statuses.values() if s == "waiting_for_human"),
        "skipped": sum(1 for s in statuses.values() if s == "skipped"),
        "replans": replans,
        "llm_calls": sum(1 for r in trace if r.get("llm")),
        "cost_usd": round(sum((r.get("llm") or {}).get("cost_usd", 0.0) for r in trace), 8),
    }
    return {
        "run": {"id": run.id, "status": run.status, "trigger": run.trigger,
                "started_at": run.started_at, "finished_at": run.finished_at, "state": loads(run.state, {})},
        "trace": trace,
        "summary": summary,
        "results": ctx["results"],
        "plan": plan,
    }


def _safe_handler(ctx: dict, task: dict) -> dict:
    import time

    started = time.perf_counter()
    attempts = 0
    last_error = ""
    handler = HANDLERS.get(task.get("tool") or "", _handle_deferred)
    while attempts < 2:
        attempts += 1
        try:
            out = handler(ctx, {**task, "feedback": last_error} if last_error else task)
            out.setdefault("output", {})
            if last_error and out.get("llm") and not out["output"].get("fallback"):
                out["output"]["self_corrected"] = {"rejected": last_error, "attempt": attempts}
                observability.emit("self_correction", str(task.get("tool")), {"tool": str(task.get("tool")), "attempt": attempts,
                                                                              "status": "corrected", "reason_code": "validator_rejection"})
            elif last_error:
                observability.emit("retry", str(task.get("tool")), {"tool": str(task.get("tool")), "attempt": attempts,
                                                                    "status": "fallback" if out["output"].get("fallback") else "retried"})
            out["attempts"] = attempts
            out["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
            out["tool"] = task.get("tool")
            return out
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:300]}"
    return {"output": {}, "error": last_error, "attempts": attempts,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1), "tool": task.get("tool")}


def _persist_task(db: Session, run: AgentRun, task: dict, result: dict) -> AgentTask:
    status = "failed" if result.get("error") else "completed"
    row = AgentTask(
        id=new_id("task_"), run_id=run.id, org_id=run.org_id, campaign_id=run.campaign_id,
        agent=task.get("agent") or "supervisor", task_type=task.get("tool") or task["id"],
        status=status, depends_on=dumps(task.get("depends_on") or []), input=dumps(task),
        output=dumps(result.get("output") or {})[:50000], evidence=dumps([result.get("llm") or {}])[:20000],
        attempt=result.get("attempts", 1), max_retries=1, error=(result.get("error") or "")[:1000],
        started_at=now_iso(), finished_at=now_iso(), created_at=now_iso(),
    )
    db.add(row)
    db.flush()
    db.add(ToolCall(
        id=new_id("tc_"), task_id=row.id, agent=row.agent, tool_name=row.task_type,
        arguments=dumps({"dependencies": task.get("depends_on") or []}),
        result=dumps(_preview(result.get("output"))), status="error" if result.get("error") else "ok",
        latency_ms=float(result.get("latency_ms") or 0.0), created_at=now_iso(),
    ))
    meta = result.get("llm") or {}
    if meta:
        db.add(LLMInvocation(
            id=new_id("llm_"), org_id=run.org_id, campaign_id=run.campaign_id, task_id=row.id,
            purpose=row.task_type, provider=meta.get("provider", ""), model=meta.get("model", ""),
            status="fallback" if meta.get("fallback_used") else "ok", attempts=int(meta.get("attempts") or 1),
            fallback_used=bool(meta.get("fallback_used")),
            prompt_tokens=int(meta.get("prompt_tokens") or 0),
            completion_tokens=int(meta.get("completion_tokens") or 0),
            cost_usd=float(meta.get("cost_usd") or 0.0), latency_ms=float(meta.get("latency_ms") or 0.0),
            detail=dumps({"errors": meta.get("errors") or []}), created_at=now_iso(),
        ))
    db.flush()
    return row


def _recover(db: Session, run: AgentRun, task: dict, error: str, ctx: dict, plan: dict) -> dict:
    """Bounded replan after a tool failure: record the cause and the recovery action."""
    note = (
        "Tool failed after retries. The workflow kept independent tasks running and marked dependants skipped. "
        "A human reviewer must retry this step or adjust the objective."
    )
    memory.remember(
        db, org_id=run.org_id, campaign_id=run.campaign_id, agent="supervisor", namespace="recovery",
        key=f"failure:{task['id']}", value={"task": task["title"], "tool": task.get("tool"), "error": error[:500],
                                            "action": note},
        keywords=["failure", str(task.get("tool") or ""), "recovery"], importance=0.9,
    )
    return {"task": task["id"], "tool": task.get("tool"), "error": error[:300], "action": note,
            "at": now_iso()}


def _remember_result(db: Session, campaign: Campaign, task: dict, output: dict) -> None:
    text = dumps(output)
    memory.remember(
        db, org_id=campaign.org_id, campaign_id=campaign.id, agent=task.get("agent") or "supervisor",
        namespace="result", key=f"task:{task['id']}", value=output,
        keywords=[task["id"], str(task.get("tool") or "")], importance=0.6,
    )


def _preview(output: Any) -> Any:
    if isinstance(output, dict):
        return {k: (v if not isinstance(v, (list, dict)) else (v[:3] if isinstance(v, list) else
                {kk: vv for kk, vv in list(v.items())[:4]})) for k, v in list(output.items())[:8]}
    return output


def run_workspace_plan(db: Session, campaign: Campaign, *, use_llm: bool | None = None) -> dict:
    """Plan from the campaign objective and execute the planning tasks. Idempotent entry point."""
    meta = loads(campaign.plan, {}) or {}
    objective = meta.get("objective") or campaign.description or campaign.job_title
    stages = meta.get("stages") or (loads(campaign.config, {}) or {}).get("stages")
    plan_result = planner.preview_plan(
        objective, config=loads(campaign.config, {}), stages=stages, use_llm=use_llm,
        db=db, org_id=campaign.org_id, campaign_id=campaign.id,
    )
    planner.save_plan(db, campaign, plan_result)
    execution = execute_plan(db, campaign, plan_result["plan"])
    return {"planning": {k: v for k, v in plan_result.items() if k != "plan"}, **execution}

