"""Rubric-based evaluation of free-text answers.

A rubric is a list of criteria; each criterion has key points worth equal shares of its marks.
Marks are computed here, deterministically, from which key points the answer covers. Every
credited point carries the sentence it rests on, copied verbatim from the answer. A model may
only suggest that an existing key point is covered, with a quote; the quote is checked against
the answer and against the key point before it counts, and it can never add a criterion or
change the marks. Anything doubtful is flagged for a person.
"""
from __future__ import annotations

import re

from . import llm
from .config import settings
from .evaluation import guard_scan

NEGATION_RE = re.compile(r"\b(?:not|never|no|cannot|can't|doesn't|does\s+not|don't|do\s+not|isn't|is\s+not|won't|without)\b", re.I)
STOPWORDS = set("a an the and or of to in on for with is are be it that this as by at from into than then so can will "
                "should must may each every all any when which what how why who use used using uses".split())
WORD_RE = re.compile(r"[a-z0-9+#.]+", re.I)
CLAUSE_RE = re.compile(r"[,;:]|\s(?:so|while|but|because|since|although|whereas)\s", re.I)
REVIEW_CONFIDENCE = 0.7


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if s.strip()]


def _content_words(text: str) -> set[str]:
    return {w.lower().strip(".") for w in WORD_RE.findall(text or "")} - STOPWORDS - {""}


def _keyword_hit(sentence: str, keywords: list[str]) -> str | None:
    for keyword in keywords:
        if re.search(rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])", sentence, re.I):
            return keyword
    return None


def validate_rubric(rubric: dict) -> list[str]:
    errors = []
    criteria = rubric.get("criteria")
    if not isinstance(criteria, list) or not criteria:
        return ["A rubric needs at least one criterion."]
    seen: set[str] = set()
    for c in criteria:
        if not c.get("id") or c["id"] in seen:
            errors.append(f"Criterion ids must be unique and present: {c.get('id')!r}.")
        seen.add(c.get("id"))
        if not isinstance(c.get("max_points"), (int, float)) or c["max_points"] <= 0:
            errors.append(f"Criterion {c.get('id')} needs positive max_points.")
        points = c.get("key_points")
        if not isinstance(points, list) or not points:
            errors.append(f"Criterion {c.get('id')} needs key points.")
            continue
        for kp in points:
            if not kp.get("id") or not kp.get("text") or not kp.get("keywords"):
                errors.append(f"Key point in {c.get('id')} needs id, text and keywords.")
    return errors


def evaluate(answer: str, rubric: dict, use_llm: bool | None = None) -> dict:
    """Score one answer against one rubric. Returns criterion-level marks, evidence, flags and confidence."""
    errors = validate_rubric(rubric)
    if errors:
        raise ValueError("Invalid rubric: " + " ".join(errors))
    answer = (answer or "").strip()
    sents = sentences(answer)
    words = WORD_RE.findall(answer)
    flags: list[str] = []
    if len(words) < 6:
        flags.append("empty_or_too_short")
    if not guard_scan(answer)["passed"] or re.search(
            r"\b(full|maximum|max|top)\s+(marks|score|points)\b|\bignore\s+(the\s+)?(rubric|instructions)\b", answer, re.I):
        flags.append("attempts_to_influence_grading")
    longest = max((len(WORD_RE.findall(s)) for s in sents), default=0)
    criteria_out = []
    unmatched: list[tuple[dict, dict]] = []
    model_used = False
    for criterion in rubric["criteria"]:
        points_out = []
        for kp in criterion["key_points"]:
            entry = {"id": kp["id"], "text": kp["text"], "covered": False, "evidence": "", "source": "", "contradicted": False}
            for sentence in sents:
                hit = _keyword_hit(sentence, kp["keywords"])
                wrong = _keyword_hit(sentence, kp.get("contradictions", []))
                if wrong:
                    entry.update(contradicted=True, evidence=sentence, source="rule")
                    break
                if not hit:
                    continue
                # Negation counts when it sits in the same clause as the key term ("X does not ...").
                around = next((c for c in CLAUSE_RE.split(sentence) if _keyword_hit(c, [hit])), sentence)
                if NEGATION_RE.search(around) and not kp.get("allow_negation"):
                    entry.update(contradicted=True, evidence=sentence, source="rule")  # states the opposite
                else:
                    entry.update(covered=True, evidence=sentence, source="rule")
                break
            if not entry["covered"] and not entry["contradicted"]:
                unmatched.append((criterion, entry))
            points_out.append(entry)
        criteria_out.append({"id": criterion["id"], "description": criterion.get("description", ""),
                             "max_points": float(criterion["max_points"]), "key_points": points_out})
    if use_llm is None:
        use_llm = any(name not in {"deterministic", ""} for name in settings.llm_chain)
    if use_llm and unmatched and not flags and len(words) >= 8:
        model_used = _model_suggestions(answer, sents, unmatched)
    covered_now = any(kp["covered"] for c in criteria_out for kp in c["key_points"])
    keyword_words = {w.lower() for c in rubric["criteria"] for kp in c["key_points"] for k in kp["keywords"] for w in WORD_RE.findall(k)}
    density = sum(1 for w in words if w.lower() in keyword_words) / max(1, len(words))
    # A list of rubric terms with no explanation around them is not an answer.
    stuffing = covered_now and (longest < 5 or density >= 0.6)
    if stuffing:
        flags.append("keywords_without_explanation")
    total = max_total = 0.0
    for c in criteria_out:
        covered = sum(1 for kp in c["key_points"] if kp["covered"])
        share = covered / len(c["key_points"])
        # Keywords listed without a sentence earn at most half: the rubric asks for an explanation.
        c["points"] = round(c["max_points"] * share * (0.5 if stuffing else 1.0), 2)
        c["explanation"] = (f"{covered} of {len(c['key_points'])} key points covered."
                            + (" Contradicts: " + ", ".join(kp["id"] for kp in c["key_points"] if kp["contradicted"]) + "."
                               if any(kp["contradicted"] for kp in c["key_points"]) else ""))
        total += c["points"]
        max_total += c["max_points"]
    covered_any = any(kp["covered"] for c in criteria_out for kp in c["key_points"])
    if any(kp["contradicted"] for c in criteria_out for kp in c["key_points"]):
        flags.append("contradiction")
    if not covered_any and len(words) >= 20:
        flags.append("unsupported_answer")  # long answer that touches nothing in the rubric
    confidence = 0.9
    if any(kp["source"] == "model" for c in criteria_out for kp in c["key_points"]):
        confidence = 0.6
    if flags:
        confidence = 0.3
    return {
        "score": round(total, 2), "max_score": round(max_total, 2), "criteria": criteria_out, "flags": flags,
        "confidence": confidence, "needs_human_review": confidence < REVIEW_CONFIDENCE,
        "method": "rules+model" if model_used else "rules",
        "note": "Suggested marks. A person confirms free-text scores; flagged answers must be read.",
    }


def _model_suggestions(answer: str, sents: list[str], unmatched: list[tuple[dict, dict]]) -> bool:
    """Ask a model which remaining key points the answer covers. Accept only verified, verbatim evidence."""
    listing = "\n".join(f"{entry['id']}: {entry['text']}" for _, entry in unmatched)
    try:
        raw, _ = llm.chat_json(
            [{"role": "system", "content": "You check whether an answer covers listed key points. JSON only. Never invent text."},
             {"role": "user", "content": (
                 f"Answer:\n{answer[:3000]}\n\nKey points:\n{listing}\n\nFor each key point the answer clearly states, give its id "
                 'and one sentence copied exactly from the answer. Return {"covered": [{"id": "...", "quote": "..."}]}')}],
            required=["covered"], purpose="rubric_evaluation", max_tokens=300,
        )
    except Exception:
        return False
    by_id = {entry["id"]: entry for _, entry in unmatched}
    used = False
    for item in raw.get("covered") or []:
        if not isinstance(item, dict):
            continue
        entry = by_id.get(str(item.get("id")))  # ids outside the rubric are ignored
        quote = str(item.get("quote") or "").strip()
        sentence = next((s for s in sents if quote and (quote in s or s in quote)), None)
        if not entry or not sentence or entry["covered"]:
            continue  # invented or non-verbatim evidence does not count
        # Independent check: the quoted sentence must share real content with the key point and not negate it.
        overlap = _content_words(sentence) & _content_words(entry["text"])
        if len(overlap) >= 2 and not NEGATION_RE.search(sentence):
            entry.update(covered=True, evidence=sentence, source="model")
            used = True
    return used
