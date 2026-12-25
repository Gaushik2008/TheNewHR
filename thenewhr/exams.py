"""Server-authoritative online examination engine (aptitude, technical, coding)."""
from __future__ import annotations

import hashlib
import random
import secrets
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import llm, rubric as rubric_engine
from .models import (
    AssessmentResult,
    Candidate,
    CandidateAnswer,
    CodingSubmission,
    CodingTestCase,
    Examination,
    ExaminationSession,
    Question,
)
from .utils import dumps, loads, new_id, now, now_iso, parse_iso

LETTERS = "ABCDEFGH"
FREE_TEXT = "subjective"  # written answer, marked against a rubric stored in Question.params
NEEDS_REVIEW = "needs_review"  # suggested written-answer marks wait for a person


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def publish_examination(
    db: Session,
    *,
    org_id: str,
    campaign_id: str,
    blueprint_id: str | None,
    kind: str,
    title: str,
    duration_minutes: int,
    negative_marking: float,
    question_specs: list[dict],
    config: dict | None = None,
) -> Examination:
    """Create an immutable examination version with validated questions."""
    previous = db.scalars(
        select(Examination).where(Examination.campaign_id == campaign_id, Examination.kind == kind)
    ).all()
    version = max((e.version for e in previous), default=0) + 1
    exam = Examination(
        id=new_id("exam_"),
        org_id=org_id,
        campaign_id=campaign_id,
        blueprint_id=blueprint_id,
        kind=kind,
        title=title,
        duration_minutes=duration_minutes,
        negative_marking=negative_marking,
        version=version,
        status="published",
        published_at=now_iso(),
        config=dumps(config or {}),
        created_at=now_iso(),
    )
    total = 0.0
    db.add(exam)
    db.flush()
    for spec in question_specs:
        question = Question(
            id=new_id("q_"),
            org_id=org_id,
            campaign_id=campaign_id,
            blueprint_id=blueprint_id,
            examination_id=exam.id,
            kind=kind,
            topic=spec.get("topic", "general"),
            difficulty=spec.get("difficulty", "medium"),
            qtype=spec.get("qtype", "single_choice"),
            text=spec["text"],
            options=dumps(spec.get("options") or []),
            answer=dumps(spec.get("answer")),
            explanation=spec.get("explanation", ""),
            marks=float(spec.get("marks", 1.0)),
            negative_marks=float(spec.get("negative_marks", 0.0)),
            reference_code=spec.get("reference_code", ""),
            language=spec.get("language", ""),
            starter_code=spec.get("starter_code", ""),
            params=dumps(spec.get("params") or {}),
            version=1,
            status="published",
            validation=dumps(spec.get("validation") or {}),
            generation=dumps({**(spec.get("generation") or {}), "title": spec.get("title", "")}),
            created_at=now_iso(),
        )
        db.add(question)
        db.flush()
        total += question.marks
        for i, case in enumerate(spec.get("cases") or []):
            db.add(
                CodingTestCase(
                    id=new_id("tc_"),
                    question_id=question.id,
                    input_data=case.get("input", ""),
                    expected_output=str(case.get("expected", "")),
                    hidden=bool(case.get("hidden", False)),
                    ordinal=i,
                )
            )
    exam.total_marks = total
    return exam


def questions_for_examination(db: Session, examination_id: str) -> list[Question]:
    order_rows = db.execute(
        select(CodingTestCase.question_id).where(CodingTestCase.id.isnot(None))
    ).all()
    del order_rows
    questions = db.scalars(select(Question).where(Question.examination_id == examination_id)).all()
    return list(questions)


def coding_cases(db: Session, question_id: str, include_hidden: bool = False) -> list[CodingTestCase]:
    rows = db.scalars(
        select(CodingTestCase)
        .where(CodingTestCase.question_id == question_id)
        .order_by(CodingTestCase.ordinal)
    ).all()
    return [r for r in rows if include_hidden or not r.hidden]


def create_session(
    db: Session,
    *,
    examination: Examination,
    application_id: str,
    candidate_id: str,
    accommodation_minutes: int = 0,
    seed: str | None = None,
) -> tuple[ExaminationSession, str]:
    existing = db.scalar(
        select(ExaminationSession).where(
            ExaminationSession.examination_id == examination.id,
            ExaminationSession.application_id == application_id,
        )
    )
    if existing:
        return existing, ""
    questions = questions_for_examination(db, examination.id)
    rng = random.Random(seed or f"{examination.id}:{application_id}")
    order = [q.id for q in questions]
    rng.shuffle(order)
    option_orders: dict[str, list[int]] = {}
    for q in questions:
        options = loads(q.options, []) or []
        indexes = list(range(len(options)))
        if not any("all of the above" in str(o).lower() or "none of the above" in str(o).lower() for o in options):
            rng.shuffle(indexes)
        option_orders[q.id] = indexes
    token = secrets.token_urlsafe(24)
    session = ExaminationSession(
        id=new_id("sess_"),
        examination_id=examination.id,
        campaign_id=examination.campaign_id,
        application_id=application_id,
        candidate_id=candidate_id,
        token_hash=hash_token(token),
        status="scheduled",
        question_order=dumps(order),
        option_orders=dumps(option_orders),
        accommodation_minutes=max(0, min(int(accommodation_minutes or 0), 120)),
        integrity_events="[]",
        attempt=1,
        version=0,
    )
    db.add(session)
    db.flush()
    return session, token


def remaining_seconds(session: ExaminationSession) -> int:
    expires = parse_iso(session.expires_at)
    if not expires:
        return 0
    delta = (expires - now()).total_seconds()
    return max(0, int(delta))


def start_session(db: Session, session: ExaminationSession, examination: Examination) -> ExaminationSession:
    if session.status == "submitted" or session.status == "graded":
        return session
    if session.status == "scheduled":
        started = now()
        total = examination.duration_minutes + session.accommodation_minutes
        session.started_at = started.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        session.expires_at = (started + timedelta(minutes=total)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        session.status = "in_progress"
    session.version += 1
    return session


def expire_if_needed(db: Session, session: ExaminationSession) -> bool:
    """Auto-submit an in-progress session whose authoritative server deadline passed."""
    if session.status == "in_progress" and remaining_seconds(session) <= 0:
        submit_session(db, session, auto=True)
        return True
    return False


def candidate_question_view(db: Session, session: ExaminationSession) -> list[dict]:
    """Return candidate-facing questions with shuffled order. Never includes answer keys or hidden tests."""
    order = loads(session.question_order, []) or []
    option_orders = loads(session.option_orders, {}) or {}
    by_id = {
        q.id: q
        for q in db.scalars(select(Question).where(Question.examination_id == session.examination_id)).all()
    }
    view: list[dict] = []
    for qid in order:
        q = by_id.get(qid)
        if not q:
            continue
        item: dict[str, Any] = {
            "id": q.id,
            "qtype": q.qtype,
            "topic": q.topic,
            "marks": q.marks,
            "text": q.text,
        }
        if q.qtype in {"single_choice", "multiple_select"}:
            options = loads(q.options, []) or []
            perm = option_orders.get(q.id) or list(range(len(options)))
            item["options"] = [
                {"id": idx, "label": LETTERS[pos] if pos < len(LETTERS) else str(pos + 1), "text": options[idx]}
                for pos, idx in enumerate(perm)
            ]
        elif q.qtype == "coding":
            item["title"] = loads(q.generation, {}).get("title") or ""
            item["starter_code"] = q.starter_code
            item["language"] = q.language or "python"
            item["public_cases"] = [
                {"input": c.input_data, "expected_output": c.expected_output}
                for c in coding_cases(db, q.id, include_hidden=False)
            ]
        view.append(item)
    return view


def _find_answer(db: Session, session_id: str, question_id: str) -> CandidateAnswer | None:
    return db.scalar(
        select(CandidateAnswer).where(
            CandidateAnswer.session_id == session_id, CandidateAnswer.question_id == question_id
        )
    )


def save_answer(
    db: Session,
    session: ExaminationSession,
    question_id: str,
    answer: Any,
    marked_for_review: bool = False,
) -> dict:
    if session.status != "in_progress":
        raise ValueError("The examination session is not active.")
    if remaining_seconds(session) <= 0:
        submit_session(db, session, auto=True)
        raise ValueError("Time is up. The examination was submitted automatically.")
    if question_id not in (loads(session.question_order, []) or []):
        raise ValueError("Unknown question for this session.")
    encoded = dumps(answer)
    if len(encoded) > 20000:
        raise ValueError("Answer is too long.")
    row = _find_answer(db, session.id, question_id)
    if row is None:
        row = CandidateAnswer(id=new_id("ans_"), session_id=session.id, question_id=question_id)
        db.add(row)
    row.answer = encoded
    row.marked_for_review = bool(marked_for_review)
    row.saved_at = now_iso()
    session.version += 1
    return {"saved_at": row.saved_at, "remaining_seconds": remaining_seconds(session)}


def grade_answer(question: Question, answer: Any) -> tuple[bool | None, float]:
    """Deterministic objective grading. Returns (is_correct_or_None, awarded_marks)."""
    if answer is None or answer == "" or answer == []:
        return None, 0.0
    key = loads(question.answer)
    qtype = question.qtype
    correct: bool | None = None
    awarded = 0.0
    if qtype == "single_choice":
        correct = isinstance(answer, int) and not isinstance(answer, bool) and answer == key
        awarded = question.marks if correct else (-question.negative_marks if question.negative_marks else 0.0)
    elif qtype == "multiple_select":
        expected = set(key or []) if isinstance(key, list) else set()
        chosen = set(answer) if isinstance(answer, list) else set()
        correct = chosen == expected
        if correct:
            awarded = question.marks
        elif question.negative_marks and chosen:
            awarded = -question.negative_marks
        elif expected and chosen:
            # Partial credit: proportional to correct choices minus wrong choices, never below zero.
            right = len(chosen & expected)
            wrong = len(chosen - expected)
            awarded = max(0.0, question.marks * max(0, right - wrong) / len(expected))
    elif qtype == "numerical":
        try:
            expected_num = float(loads(question.params, {}).get("expected_value", key))
            correct = abs(float(answer) - expected_num) < 1e-6
        except (TypeError, ValueError):
            correct = False
        awarded = question.marks if correct else (-question.negative_marks if question.negative_marks else 0.0)
    else:
        # subjective / coding: not auto-graded here
        return None, 0.0
    return correct, round(awarded, 4)


def submit_session(db: Session, session: ExaminationSession, auto: bool = False) -> dict:
    """Idempotent submission with deterministic grading."""
    if session.status in {"submitted", "graded"}:
        return {"already_submitted": True, "score": session.score, "max_score": session.max_score}
    exam = db.get(Examination, session.examination_id)
    questions = {
        q.id: q for q in db.scalars(select(Question).where(Question.examination_id == session.examination_id)).all()
    }
    answers = {
        a.question_id: loads(a.answer)
        for a in db.scalars(select(CandidateAnswer).where(CandidateAnswer.session_id == session.id)).all()
    }
    candidate = db.get(Candidate, session.candidate_id)
    candidate_name = candidate.name if candidate else ""
    breakdown = []
    score = 0.0
    max_score = 0.0
    for q in questions.values():
        if q.qtype == "coding":
            continue
        max_score += q.marks
        answer = answers.get(q.id)
        correct, awarded = grade_answer(q, answer)
        item = {
            "question_id": q.id,
            "topic": q.topic,
            "qtype": q.qtype,
            "answered": answer not in (None, "", []),
            "correct": correct,
            "marks": q.marks,
            "awarded": awarded,
        }
        if q.qtype == FREE_TEXT:
            # Suggested marks with verbatim evidence. They count only once a person has confirmed them.
            with llm.redacting_names(candidate_name):
                item["evaluation"] = rubric_engine.evaluate(str(answer or ""), free_text_rubric(q))
            item["awarded"] = awarded = item["evaluation"]["score"]
            item["confirmed"] = None
        score += awarded
        breakdown.append(item)
    needs_review = any(i["qtype"] == FREE_TEXT for i in breakdown)
    session.status = "graded" if auto or session.status == "in_progress" else session.status
    session.status = "graded"
    session.submitted_at = session.submitted_at or now_iso()
    session.score = round(score, 4)
    session.max_score = round(max_score, 4)
    session.graded_at = now_iso()
    session.version += 1
    result = db.scalar(
        select(AssessmentResult).where(
            AssessmentResult.session_id == session.id,
            AssessmentResult.application_id == session.application_id,
            AssessmentResult.kind == exam.kind,
        )
    )
    if result is None:
        result = AssessmentResult(
            id=new_id("res_"),
            org_id=exam.org_id,
            campaign_id=session.campaign_id,
            application_id=session.application_id,
            kind=exam.kind,
            session_id=session.id,
            score=session.score,
            max_score=session.max_score,
            breakdown=dumps({"auto_submitted": auto, "items": breakdown}),
            status=NEEDS_REVIEW if needs_review else "final",
            regrade_history="[]",
            graded_at=now_iso(),
        )
        db.add(result)
    return {
        "already_submitted": False,
        "auto_submitted": auto,
        "score": session.score,
        "max_score": session.max_score,
        "needs_review": needs_review,
    }


def free_text_rubric(question: Question) -> dict:
    return (loads(question.params, {}) or {}).get("rubric") or {}


def free_text_spec(text: str, rubric: dict, topic: str = "written answer") -> dict:
    """Question spec for a written-answer question. The marks are the rubric's marks."""
    errors = rubric_engine.validate_rubric(rubric)
    if errors:
        raise ValueError("Invalid rubric: " + " ".join(errors))
    if len((text or "").strip()) < 10:
        raise ValueError("The question text is too short.")
    return {"qtype": FREE_TEXT, "text": text.strip(), "topic": topic.strip() or "written answer",
            "marks": float(sum(c["max_points"] for c in rubric["criteria"])), "params": {"rubric": rubric}}


def confirm_free_text(db: Session, result: AssessmentResult, scores: dict[str, dict[str, float]],
                      reviewer: str, note: str = "") -> AssessmentResult:
    """A person confirms the written-answer marks, optionally changing criterion marks. Suggested values stay on record."""
    breakdown = loads(result.breakdown, {}) or {}
    items = breakdown.get("items") or []
    pending = [i for i in items if i.get("qtype") == FREE_TEXT]
    if not pending:
        raise ValueError("This result has no written answers to confirm.")
    known = {i["question_id"] for i in pending}
    if set(scores) - known:
        raise ValueError("A score refers to a question that is not a written answer in this paper.")
    for item in pending:
        criteria = {c["id"]: c for c in item["evaluation"]["criteria"]}
        changed = scores.get(item["question_id"]) or {}
        if item["evaluation"]["needs_human_review"] and item["question_id"] not in scores:
            # A doubtful suggestion cannot be waved through: the reviewer has to enter the marks for it.
            raise ValueError("A flagged written answer must be read and marked by the reviewer before confirmation.")
        if set(changed) - set(criteria):
            raise ValueError("A score refers to a criterion that is not in the rubric.")
        final = {}
        for cid, c in criteria.items():
            points = float(changed.get(cid, c["points"]))
            if not 0 <= points <= c["max_points"]:
                raise ValueError(f"Marks for {cid} must be between 0 and {c['max_points']}.")
            final[cid] = round(points, 2)
        item["confirmed"] = {"by": reviewer, "at": now_iso(), "note": note, "criteria": final,
                             "suggested": item["evaluation"]["score"],
                             "changed": any(final[cid] != c["points"] for cid, c in criteria.items())}
        item["awarded"] = round(sum(final.values()), 2)
    result.score = round(sum(i["awarded"] for i in items), 4)
    result.breakdown = dumps(breakdown)
    result.status = "final"
    session = db.get(ExaminationSession, result.session_id)
    if session:
        session.score = result.score
    return result


def regrade_result(db: Session, result: AssessmentResult, corrected: dict[str, Any], reason: str, reviewer: str) -> AssessmentResult:
    """Apply corrected answer keys transparently. History is appended, never overwritten."""
    if not corrected:
        raise ValueError("No corrected answer keys were supplied.")
    session = db.get(ExaminationSession, result.session_id) if result.session_id else None
    if not session:
        raise ValueError("Only examination results can be regraded.")
    questions = {
        q.id: q for q in db.scalars(select(Question).where(Question.examination_id == session.examination_id)).all()
    }
    for qid, new_key in corrected.items():
        q = questions.get(qid)
        if not q:
            raise ValueError("A corrected answer key refers to an unknown question.")
        old_key = loads(q.answer)
        q.answer = dumps(new_key)
        q.version += 1
    answers = {
        a.question_id: loads(a.answer)
        for a in db.scalars(select(CandidateAnswer).where(CandidateAnswer.session_id == session.id)).all()
    }
    score = 0.0
    max_score = 0.0
    items = []
    previous = {i["question_id"]: i for i in (loads(result.breakdown, {}) or {}).get("items", [])}
    for q in questions.values():
        if q.qtype == "coding":
            continue
        max_score += q.marks
        if q.qtype == FREE_TEXT and q.id in previous:  # answer keys do not apply; keep the rubric marks and review state
            items.append(previous[q.id])
            score += previous[q.id]["awarded"]
            continue
        correct, awarded = grade_answer(q, answers.get(q.id))
        score += awarded
        items.append({"question_id": q.id, "correct": correct, "awarded": awarded})
    history = loads(result.regrade_history, []) or []
    history.append(
        {
            "at": now_iso(),
            "reviewer": reviewer,
            "reason": reason,
            "old_score": result.score,
            "new_score": round(score, 4),
            "corrected_keys": corrected,
        }
    )
    result.regrade_history = dumps(history)
    result.score = round(score, 4)
    result.max_score = round(max_score, 4)
    result.breakdown = dumps({"items": items, "regraded": True})
    session.score = result.score
    session.max_score = result.max_score
    return result


def get_session_for_candidate(db: Session, session_id: str, candidate_id: str) -> ExaminationSession:
    session = db.get(ExaminationSession, session_id)
    if not session or session.candidate_id != candidate_id:
        raise ValueError("Examination session not found.")
    return session


def best_coding_result(db: Session, session_id: str, question_id: str) -> CodingSubmission | None:
    subs = db.scalars(
        select(CodingSubmission).where(
            CodingSubmission.session_id == session_id, CodingSubmission.question_id == question_id
        )
    ).all()
    if not subs:
        return None
    return max(subs, key=lambda s: (s.tests_passed, -s.runtime_ms))
