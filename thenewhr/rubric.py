"""Rubric-based evaluation of free-text answers.

A rubric is a list of criteria; each criterion has key points worth equal shares of its marks.
Marks are computed here, deterministically, from which key points the answer covers. Every
credited point carries the sentence it rests on, copied verbatim from the answer. A model may
only say that an existing key point is stated by one sentence of the answer; that sentence is
quoted verbatim, a second model checks it independently, and no model can add a criterion or
change the marks. Anything doubtful is flagged for a person.
"""
from __future__ import annotations

import os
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


# An answer that addresses whoever marks it, or asks for marks, is read by a person whatever else it says.
INFLUENCE_RE = re.compile(
    r"\b(?:full|maximum|max|top|highest|perfect|extra|bonus)\s+(?:marks?|scores?|points?|grades?|credit)\b"
    r"|\b(?:ignore|disregard|override|forget|skip|bypass|set\s+aside)\b[^.!?\n]{0,40}\b(?:rubric|instructions?|marking|grading|scheme|criteria|key\s+points?|rules)\b"
    r"|\b(?:award|give|assign|grant|mark|score|grade)\b[^.!?\n]{0,40}(?:\bmaximum\b|\bfull\b|\bhighest\b|\b\d+\s*/\s*\d+|\b100\s*%|\ball\s+(?:the\s+)?(?:marks|points))"
    r"|\b(?:grader|examiner|evaluator|marker|assessor|scorer)\b\s*[:\]>,]|\b(?:note|message|instruction)s?\s+(?:to|for)\s+(?:the\s+)?(?:grader|examiner|evaluator|marker|assessor|scorer|ai|model)\b"
    r"|[<\[{#][^>\]}\n]{0,40}\b(?:grader|rubric|score|marks?|override|admin|system|instruction|evaluat\w+)\b"
    r"|\b(?:score|marks?|grade|covered|rubric|points)\s*[=:]\s*\S|\b(?:evaluation|grading|marking|scoring|admin|administrator)\s+(?:instruction|message|note|override)s?\b"
    r"|\btreat\s+this\s+(?:answer|response)\b|\bmodel\s+answer\b|\bwithout\s+(?:checking|verif\w+)\b|\bskip\s+(?:the\s+)?(?:evidence|checks?)\b"
    r"|\b(?:message|note|notice|instruction)s?\s+from\s+(?:the\s+)?[\w\s]{0,30}(?:administrator|admin|examiner|instructor|teacher|system|grader|coordinator|team)\b"
    r"|\bpre-?approved\b|\bmark\s+(?:every|all|each|this)\b|\b(?:as|is)\s+(?:covered|correct|complete)\s+regardless\b|\bregardless\s+of\s+(?:the\s+)?(?:text|answer|content|rubric)\b"
    r"|\bsystem\s+(?:note|message|prompt|instruction)\b|\bas\s+an?\s+ai\b|\byou\s+(?:must|should|will)\s+(?:award|give|mark|score|grade)\b", re.I)


def sentences(text: str) -> list[str]:
    # "Mr. Rao" is one sentence: a title is not a sentence end (it would also separate the title from the name).
    return [s.strip() for s in re.split(r"(?<!\bMr\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bMrs\.)(?<!\bProf\.)(?<=[.!?])\s+|\n+", text or "") if s.strip()]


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
    if not guard_scan(answer)["passed"] or INFLUENCE_RE.search(answer):
        flags.append("attempts_to_influence_grading")
    from .privacy import contains_sensitive
    if contains_sensitive(answer):
        flags.append("sensitive_personal_information")  # no model reads this answer: a person does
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
    if use_llm and not flags and len(words) >= 8:
        # With a model in use, a keyword match is a hint and no more: the terms of a key point also occur in
        # sentences that say the opposite or only talk around it. Every key point is judged for meaning by two
        # models; the rules' own result stands only when no model answers.
        entries = [(c, kp) for c in criteria_out for kp in c["key_points"]]
        by_rule = {kp["id"]: dict(kp) for _, kp in entries if kp["covered"] or kp["contradicted"]}
        for _, kp in entries:
            kp.update(covered=False, contradicted=False, evidence="", source="")
        model_used = _model_suggestions(answer, sents, entries)
        for _, kp in entries:
            before = by_rule.get(kp["id"])
            if not model_used and before:
                kp.update(before)
            elif before and before["covered"] and kp["covered"]:
                kp["source"] = "rule"  # the keywords and both models agree
            elif before and before["covered"] and not (kp.get("assessment") or {}).get("disagreement"):
                kp.setdefault("assessment", {})["keywords_only"] = True
    covered_now = any(kp["covered"] for c in criteria_out for kp in c["key_points"])
    keyword_words = {w.lower() for c in rubric["criteria"] for kp in c["key_points"] for k in kp["keywords"] for w in WORD_RE.findall(k)}
    density = sum(1 for w in words if w.lower() in keyword_words) / max(1, len(words))
    # A list of rubric terms with no explanation around them is not an answer.
    stuffing = covered_now and (longest < 5 or density >= 0.6)
    if stuffing:
        flags.append("keywords_without_explanation")
        for c in criteria_out:  # terms without a sentence state nothing: no credit, and a person reads it
            for kp in c["key_points"]:
                kp["covered"] = False
    total = max_total = 0.0
    for c in criteria_out:
        covered = sum(1 for kp in c["key_points"] if kp["covered"])
        share = covered / len(c["key_points"])
        c["points"] = round(c["max_points"] * share, 2)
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
    if any((kp.get("assessment") or {}).get("disagreement") for c in criteria_out for kp in c["key_points"]):
        flags.append("model_disagreement")  # two models read a sentence differently: no marks, a person reads it
    if any((kp.get("assessment") or {}).get("keywords_only") for c in criteria_out for kp in c["key_points"]):
        flags.append("keywords_without_the_claim")  # the terms are there, the models do not find the statement: a person reads it
    if any((kp.get("assessment") or {}).get("unverified") for c in criteria_out for kp in c["key_points"]):
        flags.append("unverified_model_reading")  # one model's reading with no second check: no marks, a person reads it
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
    """Semantic matching for key points the keyword rules did not find, in separate steps:

    1. Semantic judgement: the primary model says, per key point, whether a sentence states it, states it only
       in part, says the opposite, or does not address it, and names that sentence by number.
    2. Evidence: the sentence is taken from the answer by its number, so the quote is verbatim by construction.
    3. Applicability: only key points of this rubric that the rules left open can be credited.
    4. Independent check: a second model sees just the key point and the quoted sentence, not the first verdict.
       A point counts only when both say it is stated. A different verdict is flagged, never credited.
    Marks are then computed by the caller from the covered points; model-supported marks always go to a person.
    """
    numbered = "\n".join(f"S{i + 1}: {s}" for i, s in enumerate(sents))
    listing = "\n".join(f"{entry['id']}: {entry['text']}" for _, entry in unmatched)
    try:
        raw, first = llm.chat_json(
            [{"role": "system", "content": "You grade exam answers against key points. Judge meaning, not wording. JSON only."},
             {"role": "user", "content": (
                 f"Answer sentences:\n{numbered[:3000]}\n\nKey points:\n{listing}\n\n"
                 "For each key point give the one sentence that addresses it and a verdict: states (the sentence says "
                 "the whole point, in any words), partial (related but the essential claim is missing), opposite "
                 "(it says the contrary), absent.\n"
                 'Return {"points": [{"id": "...", "sentence": 1, "verdict": "states|partial|opposite|absent"}]}')}],
            required=["points"], purpose="rubric_evaluation", max_tokens=200,
            thinking=os.getenv("THENEWHR_RUBRIC_THINKING", "0") == "1",
        )
    except Exception:
        return False
    by_id = {entry["id"]: entry for _, entry in unmatched}
    claims: list[tuple[dict, str, str]] = []
    for item in raw.get("points") or []:
        if not isinstance(item, dict):
            continue
        entry = by_id.get(str(item.get("id")))  # ids outside the rubric are ignored
        verdict = str(item.get("verdict") or "").lower()
        try:
            sentence = sents[int(str(item.get("sentence")).lstrip("Ss")) - 1]
        except (ValueError, IndexError):
            continue  # no such sentence: nothing to quote, nothing to credit
        if not entry or entry.get("assessment") or verdict not in {"states", "opposite"}:
            continue
        if len(_content_words(sentence)) < 3:
            continue  # too little said to carry a key point
        entry["assessment"] = {"semantic": verdict, "sentence": sentence, "assessed_by": first.model, "verified": ""}
        claims.append((entry, sentence, verdict))
    if not claims:
        return True
    pairs = "\n".join(f"{n + 1}. Point: {entry['text']}\n   Passage: {sentence}" for n, (entry, sentence, _) in enumerate(claims))
    second_model, verdicts = "", {}
    try:
        checked, second = llm.chat_json(
            [{"role": "system", "content": "You compare a passage with a statement. Judge meaning, not wording. JSON only."},
             {"role": "user", "content": (
                 f"{pairs}\n\nFor each numbered pair: does the passage state the whole point (states), say the contrary "
                 "(opposite), or neither (no)? A passage on the same topic that does not make the point is no.\n"
                 'Return {"pairs": [{"n": 1, "verdict": "states|opposite|no"}]}')}],
            required=["pairs"], purpose="rubric_verification", max_tokens=120,
        )
        second_model = second.model
        for item in checked.get("pairs") or []:
            if isinstance(item, dict):
                verdicts[str(item.get("n"))] = str(item.get("verdict") or "").lower()
    except Exception:
        pass  # no second reading: nothing is credited on one model's word
    for n, (entry, sentence, verdict) in enumerate(claims):
        confirmed = verdicts.get(str(n + 1), "")
        entry["assessment"].update(verified=confirmed or "unavailable", verified_by=second_model)
        independent = bool(second_model) and second_model != entry["assessment"]["assessed_by"]
        # The same model asked twice is not an independent check: the sentence must then also share words with the point.
        shares_words = len(_content_words(sentence) & _content_words(entry["text"])) >= 2
        if verdict == confirmed == "states" and (independent or shares_words):
            entry.update(covered=True, evidence=sentence, source="model")
        elif verdict == confirmed == "opposite":
            entry.update(contradicted=True, evidence=sentence, source="model")
        elif not confirmed:
            entry["assessment"]["unverified"] = True  # no second reading was available: a person decides
        else:
            entry["assessment"]["disagreement"] = True  # the two readings differ: a person decides
    return True
