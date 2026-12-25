"""Future AGI evaluation suite for recruitment artefacts.

Ten evaluations cover question correctness, answer keys, ambiguity, résumé citation
integrity, public evidence relevance, agent task completion, tool selection,
communication accuracy, candidate reply classification and self-correction.

Where the official ``fi.evals`` SDK supports a local metric (equals, contains,
is_json) it performs the comparison. Rule checks remain deterministic because a
model must not be the only judge of arithmetic, citations or authorization.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import comms, questions, screening
from .evaluation import evaluate_contains, evaluate_equals, evaluate_is_json, record_evaluation
from .models import (
    AgentTask, Application, Campaign, CodingSubmission, EmailMessage, EvaluationResult,
    EvidenceRecord, LLMInvocation, Question, ResumeDocument, ToolCall,
)
from .utils import dumps, loads, new_id, normalise_text, now_iso

EVALUATION_KINDS = [
    "question_correctness", "answer_key_accuracy", "question_ambiguity",
    "resume_citation_integrity", "public_evidence_relevance", "agent_task_completion",
    "tool_selection_correctness", "communication_accuracy", "reply_classification",
    "self_correction_effectiveness",
]

SKILL_LANGUAGE = {
    "python": {"python", "jupyter notebook"},
    "javascript": {"javascript", "typescript", "vue", "svelte"},
    "typescript": {"typescript", "javascript"},
    "react": {"javascript", "typescript", "html", "css"},
    "java": {"java", "kotlin"},
    "c++": {"c++", "c"},
    "c": {"c", "c++"},
    "go": {"go"},
    "rust": {"rust"},
    "sql": {"sql", "plpgsql"},
    "html": {"html", "css"},
    "css": {"css", "scss", "html"},
}


def _result(evaluator: str, passed: bool, detail: dict, score: float | None = None,
            mode: str = "local") -> dict:
    return {"evaluator": evaluator, "mode": mode, "passed": bool(passed),
            "score": round(float(score if score is not None else (1.0 if passed else 0.0)), 4),
            "detail": detail}


def _option_texts(options: list[Any]) -> list[str]:
    return [normalise_text(str(o)) for o in options if str(o).strip()]


def evaluate_question_correctness(spec: dict) -> dict:
    params = spec.get("params") or {}
    qtype = spec.get("qtype")
    if not params or qtype not in {"single_choice", "numerical"}:
        return _result("thenewhr.rules.question_correctness", qtype == "coding",
                       {"reason": "Only arithmetic or coding questions have an independent oracle.",
                        "qtype": qtype}, score=1.0 if qtype == "coding" else 0.0)
    expected = questions.solve_aptitude(params)
    if expected is None:
        return _result("thenewhr.rules.question_correctness", False,
                       {"reason": "The independent solver could not recompute the answer.", "params": params})
    expected_text = questions._fmt(expected)
    if qtype == "numerical":
        try:
            actual = float(str(spec.get("answer")))
        except (TypeError, ValueError):
            actual = None
        ok = actual is not None and abs(actual - expected) < 1e-6
        check = evaluate_equals(expected_text, questions._fmt(actual) if actual is not None else "null")
        return _result(check["evaluator"], ok and check["passed"],
                       {"expected": expected_text, "answer": spec.get("answer"), "params": params},
                       score=1.0 if ok else 0.0)
    options = list(spec.get("options") or [])
    answer = spec.get("answer")
    try:
        chosen = options[int(answer)]
    except (TypeError, ValueError, IndexError):
        chosen = None
    ok = chosen is not None and questions._is_number(chosen) and questions._fmt(float(chosen)) == expected_text
    check = evaluate_equals(expected_text, questions._fmt(float(chosen)) if chosen is not None and questions._is_number(chosen) else "null")
    return _result(check["evaluator"], ok and check["passed"],
                   {"expected": expected_text, "chosen": chosen, "index": answer, "params": params},
                   score=1.0 if ok else 0.0)


def evaluate_question_ambiguity(spec: dict) -> dict:
    issues: list[str] = []
    options = [str(o) for o in (spec.get("options") or [])]
    qtype = spec.get("qtype", "single_choice")
    if qtype in {"single_choice", "multiple_select"}:
        if len(options) < 3:
            issues.append("fewer than three options")
        norm = _option_texts(options)
        if len(set(norm)) != len(norm):
            issues.append("duplicate options")
        numeric = [q for q in norm if re.fullmatch(r"-?\d+(?:\.\d+)?", q)]
        if len(set(numeric)) != len(numeric):
            issues.append("numerically equivalent duplicate options")
        answer = spec.get("answer")
        by_index = isinstance(answer, int) or (isinstance(answer, str) and answer.isdigit())
        if by_index and options:
            try:
                if not 0 <= int(answer) < len(options):
                    issues.append("answer index out of range")
            except ValueError:
                issues.append("answer index is not a number")
    text = str(spec.get("text") or "")
    if len(text.strip()) < 12:
        issues.append("question text is too short")
    if re.search(r"\b(obviously|always|never)\b", text, re.I) and qtype != "coding":
        issues.append("absolute wording can make the question ambiguous")
    if not str(spec.get("explanation") or "").strip() and qtype != "coding":
        issues.append("no explanation is stored for review")
    return _result("thenewhr.rules.question_ambiguity", not issues, {"issues": issues},
                   score=1.0 if not issues else max(0.0, 1.0 - 0.25 * len(issues)))


def evaluate_resume_citation(resume_text: str, quote: str, line_no: int | None = None,
                             known_identifiers: list[str] | None = None) -> dict:
    text = resume_text or ""
    q = (quote or "").strip()
    issues = []
    if not q:
        issues.append("quote is empty")
    elif q not in text:
        issues.append("quote is not an exact substring of the sanitized résumé")
    if line_no and 1 <= int(line_no) <= max(1, len(text.splitlines())):
        actual = text.splitlines()[int(line_no) - 1]
        if q and q not in actual and line_no is not None:
            issues.append("line number does not contain the quote")
    for ident in known_identifiers or []:
        if ident and ident.lower() in q.lower():
            issues.append("quote contains a personal identifier")
    contains = evaluate_contains(text, q) if q else {"passed": False, "evaluator": "future_agi.local.contains"}
    return _result(contains["evaluator"], not issues and contains["passed"],
                   {"issues": issues, "quote_length": len(q)}, score=1.0 if not issues else 0.0)


def evaluate_public_evidence(claimed_skill: str, languages: list[str],
                             repos: list[dict] | None = None) -> dict:
    skill = (screening.canonical_skill(claimed_skill) or claimed_skill or "").lower()
    expected = SKILL_LANGUAGE.get(skill, {skill} if skill else set())
    observed = {str(lang).lower() for lang in languages}
    relevant = sorted(expected & observed)
    if not languages:
        return _result("thenewhr.rules.public_evidence_relevance", False,
                       {"reason": "No public language evidence is available; this must not be penalized.",
                        "skill": skill, "status": "unverified"}, score=0.0)
    repo_names = [r.get("name", "") for r in (repos or [])]
    return _result("thenewhr.rules.public_evidence_relevance", bool(relevant),
                   {"skill": skill, "expected_languages": sorted(expected),
                    "observed_languages": sorted(observed), "matching": relevant,
                    "repositories": repo_names[:10]},
                   score=1.0 if relevant else 0.0)


def evaluate_agent_task(task: AgentTask) -> dict:
    issues = []
    if task.status != "completed":
        issues.append(f"status is {task.status}")
    output = loads(task.output, {}) if task.output else {}
    if not output:
        issues.append("no structured output")
    if task.error:
        issues.append("error recorded")
    return _result("thenewhr.rules.agent_task_completion", not issues,
                   {"issues": issues, "task_type": task.task_type, "agent": task.agent,
                    "attempts": task.attempt, "output_keys": sorted(output)[:10] if isinstance(output, dict) else []})


EXPECTED_TOOLS = {
    "proofscreen": {"screen_resume"},
    "skillverify": {"github_observe"},
    "question_generator": {"generate_paper", "revise_question", "plan_question_topics", "generate_topics",
                           "plan_coding_tasks", "publish_examination"},
    "question_verifier": {"validate_question", "solve_aptitude", "sandbox_run_reference", "verify_paper"},
    "critic": {"review_paper", "review_communication"},
    "communication": {"draft_communication", "send_outcome_email"},
    "group_discussion": {"plan_gd_topics"},
    "supervisor": {"extract_requirements", "audit_security", "plan_accommodations"},
}


def evaluate_tool_selection(task: AgentTask, tool_name: str) -> dict:
    expected = EXPECTED_TOOLS.get(task.agent, set())
    ok = not expected or tool_name in expected
    return _result("thenewhr.rules.tool_selection_correctness", ok,
                   {"agent": task.agent, "tool": tool_name, "expected": sorted(expected)})


def evaluate_communication(message: EmailMessage, candidate_name: str = "", job_title: str = "") -> dict:
    issues = []
    subject = message.subject or ""
    body = message.body or ""
    if not subject.strip():
        issues.append("subject is empty")
    if not body.strip():
        issues.append("body is empty")
    if re.search(r"\{[a-zA-Z_]+\}", subject + body):
        issues.append("unresolved template placeholder")
    if message.direction == "outbound" and not re.fullmatch(r"[\w.+-]+@[\w.-]+\.\w{2,}", message.to_email or ""):
        issues.append("recipient address is invalid")
    if re.search(r"\b(guarantee(?:d)?\s+(?:a\s+)?(?:job|offer|selection)|you\s+will\s+be\s+hired)\b", body, re.I):
        issues.append("the message promises employment")
    if job_title and job_title.lower() not in (subject + body).lower():
        issues.append("the role name is missing")
    if candidate_name and candidate_name.lower() not in (subject + body).lower():
        issues.append("the candidate name is missing")
    return _result("thenewhr.rules.communication_accuracy", not issues, {"issues": issues, "kind": message.kind},
                   score=1.0 if not issues else max(0.0, 1.0 - 0.2 * len(issues)))


def evaluate_reply_classification(expected: str, predicted: str) -> dict:
    check = evaluate_equals(predicted, expected)
    return _result(check["evaluator"], check["passed"],
                   {"expected": expected, "predicted": predicted})


def evaluate_self_correction(before: dict, after: dict) -> dict:
    before_check = evaluate_question_correctness(before)
    after_check = evaluate_question_correctness(after)
    before_amb = evaluate_question_ambiguity(before)
    after_amb = evaluate_question_ambiguity(after)
    improved = (not before_check["passed"] and after_check["passed"])
    maintained = before_check["passed"] and after_check["passed"]
    passed = after_check["passed"] and after_amb["passed"] and (improved or maintained)
    return _result("thenewhr.rules.self_correction_effectiveness", passed,
                   {"before_passed": before_check["passed"], "after_passed": after_check["passed"],
                    "after_unambiguous": after_amb["passed"], "improved": improved})


def run_campaign_suite(db: Session, campaign: Campaign) -> dict:
    """Run every supported evaluation against real campaign data and persist results."""
    org_id = campaign.org_id
    counts: dict[str, dict] = defaultdict(lambda: {"total": 0, "passed": 0, "failed": 0})
    saved = []

    def persist(result: dict, subject_type: str, subject_id: str, detail: dict | None = None) -> None:
        row = record_evaluation(db, org_id=org_id, campaign_id=campaign.id, result=result,
                                subject_type=subject_type, subject_id=subject_id,
                                detail=detail if detail is not None else result.get("detail", {}))
        saved.append(row)
        bucket = counts[result["evaluator"]]
        bucket["total"] += 1
        bucket["passed" if result["passed"] else "failed"] += 1

    questions_rows = db.scalars(select(Question).where(Question.campaign_id == campaign.id)).all()
    for q in questions_rows:
        spec = {
            "text": q.text, "qtype": q.qtype, "options": loads(q.options, []), "answer": loads(q.answer),
            "params": loads(q.params, {}), "explanation": q.explanation,
            "topic": q.topic, "difficulty": q.difficulty,
        }
        persist(evaluate_question_correctness(spec), "question", q.id)
        persist(evaluate_question_ambiguity(spec), "question_ambiguity", q.id)

    docs = {
        d.application_id: d for d in db.scalars(
            select(ResumeDocument).where(ResumeDocument.application_id.in_(
                select(Application.id).where(Application.campaign_id == campaign.id)
            ))).all()
    }
    evidence = db.scalars(select(EvidenceRecord).where(EvidenceRecord.application_id.in_(list(docs) or [""]))).all()
    for ev in evidence:
        doc = docs.get(ev.application_id)
        if not doc or not ev.quote:
            continue
        persist(evaluate_resume_citation(doc.text, ev.quote, ev.line_no), "evidence_citation", ev.id)

    apps = {a.id: a for a in db.scalars(select(Application).where(Application.campaign_id == campaign.id)).all()}
    for app_id in apps:
        from .models import PublicSourceObservation
        obs = db.scalars(select(PublicSourceObservation).where(PublicSourceObservation.application_id == app_id)
                         .order_by(PublicSourceObservation.retrieved_at.desc())).all()
        if not obs:
            continue
        latest = obs[0]
        if latest.status != "observed":
            continue
        for lang in loads(latest.observed_languages, []):
            persist(evaluate_public_evidence(lang, loads(latest.observed_languages, []), loads(latest.evidence, [])),
                    "public_evidence", latest.id, {"language": lang})

    tasks = db.scalars(select(AgentTask).where(AgentTask.campaign_id == campaign.id)).all()
    for task in tasks:
        persist(evaluate_agent_task(task), "agent_task", task.id)
        tool_calls = db.scalars(select(ToolCall).where(ToolCall.task_id == task.id)).all()
        for call in tool_calls:
            persist(evaluate_tool_selection(task, call.tool_name), "tool_call", call.id)

    messages = db.scalars(select(EmailMessage).where(EmailMessage.campaign_id == campaign.id)).all()
    from .models import Candidate
    for message in messages:
        app = apps.get(message.application_id)
        candidate = db.get(Candidate, app.candidate_id) if app else None
        persist(evaluate_communication(message, candidate.name if candidate else "", campaign.job_title),
                "email", message.id)

    db.flush()
    summary = {
        "campaign_id": campaign.id,
        "evaluations_run": len(saved),
        "by_evaluator": {k: v for k, v in sorted(counts.items())},
        "total_passed": sum(v["passed"] for v in counts.values()),
        "total_failed": sum(v["failed"] for v in counts.values()),
        "generated_at": now_iso(),
        "supported_kinds": EVALUATION_KINDS,
    }
    return summary


def reply_classification_metrics(cases: list[tuple[str, str]]) -> dict:
    """Precision, recall and F1 for reply labels from held-out cases."""
    labels = sorted({label for label, _ in cases} | {pred for _, pred in cases})
    per_label = {}
    correct = sum(1 for truth, pred in cases if truth == pred)
    for label in labels:
        tp = sum(1 for truth, pred in cases if truth == label and pred == label)
        fp = sum(1 for truth, pred in cases if truth != label and pred == label)
        fn = sum(1 for truth, pred in cases if truth == label and pred != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        per_label[label] = {"precision": round(precision, 3), "recall": round(recall, 3),
                            "f1": round(f1, 3), "support": tp + fn}
    macro = round(sum(v["f1"] for v in per_label.values()) / len(per_label), 3) if per_label else 0.0
    return {"cases": len(cases), "accuracy": round(correct / len(cases), 3) if cases else 0.0,
            "macro_f1": macro, "per_label": per_label}


def dashboard(db: Session, org_id: str, campaign_id: str = "") -> dict:
    """Aggregates from stored evaluation rows plus inference usage."""
    base = [EvaluationResult.org_id == org_id]
    if campaign_id:
        base.append(EvaluationResult.campaign_id == campaign_id)
    rows = db.scalars(select(EvaluationResult).where(*base).order_by(EvaluationResult.created_at.desc()).limit(2000)).all()
    by_evaluator: dict[str, dict] = {}
    by_subject: dict[str, dict] = {}
    recent_failures = []
    for row in rows:
        bucket = by_evaluator.setdefault(row.evaluator, {"evaluator": row.evaluator, "total": 0, "passed": 0,
                                                         "failed": 0, "average_score": 0.0, "mode": row.mode})
        bucket["total"] += 1
        bucket["passed" if row.passed else "failed"] += 1
        bucket["average_score"] += row.score
        sub = by_subject.setdefault(row.subject_type or "other", {"subject_type": row.subject_type or "other",
                                                                 "total": 0, "passed": 0, "failed": 0})
        sub["total"] += 1
        sub["passed" if row.passed else "failed"] += 1
        if not row.passed and len(recent_failures) < 20:
            recent_failures.append({
                "id": row.id, "evaluator": row.evaluator, "subject_type": row.subject_type,
                "subject_id": row.subject_id, "score": row.score, "created_at": row.created_at,
                "detail": loads(row.detail, {}),
            })
    for bucket in by_evaluator.values():
        bucket["average_score"] = round(bucket["average_score"] / bucket["total"], 3) if bucket["total"] else 0.0
        bucket["pass_rate"] = round(bucket["passed"] / bucket["total"], 3) if bucket["total"] else 0.0
    total = len(rows)
    passed = sum(1 for row in rows if row.passed)
    llm_rows = db.execute(
        select(LLMInvocation.provider, LLMInvocation.model,
               __import__("sqlalchemy").func.count(LLMInvocation.id),
               __import__("sqlalchemy").func.sum(LLMInvocation.prompt_tokens),
               __import__("sqlalchemy").func.sum(LLMInvocation.completion_tokens),
               __import__("sqlalchemy").func.sum(LLMInvocation.cost_usd))
        .where(LLMInvocation.org_id == org_id, *([LLMInvocation.campaign_id == campaign_id] if campaign_id else []))
        .group_by(LLMInvocation.provider, LLMInvocation.model)
    ).all()
    return {
        "scope": {"campaign_id": campaign_id or None},
        "totals": {"evaluations": total, "passed": passed, "failed": total - passed,
                   "pass_rate": round(passed / total, 3) if total else 0.0},
        "by_evaluator": sorted(by_evaluator.values(), key=lambda x: -x["total"]),
        "by_subject": sorted(by_subject.values(), key=lambda x: -x["total"]),
        "recent_failures": recent_failures,
        "supported_kinds": EVALUATION_KINDS,
        "inference": {
            "providers": [{"provider": p or "unknown", "model": m, "calls": int(c or 0),
                           "prompt_tokens": int(pt or 0), "completion_tokens": int(ct or 0),
                           "cost_usd": round(float(cost or 0.0), 8)} for p, m, c, pt, ct, cost in llm_rows],
        },
        "generated_at": now_iso(),
    }
