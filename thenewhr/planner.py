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
from .config import settings
from .models import Campaign
from .utils import dumps, loads, now_iso

MANDATORY_HUMAN_GATES = {"human_shortlist", "human_final"}

# Tasks an LLM plan may not drop: privacy, evidence, verification, human gates and communications.
CORE_TASKS = ("requirements", "intake", "privacy", "proofscreen", "human_shortlist", "question_verify",
              "question_critic", "evaluation", "human_final", "communication", "response_monitoring")

STAGE_TASKS = {"aptitude": "aptitude_plan", "group_discussion": "gd_plan", "technical": "technical_plan", "coding": "coding_plan"}
OPTIONAL_TASKS = ("skillverify", "accessibility", "compliance", "comms_language")
MANDATORY_ORDER = [("human_shortlist", "proofscreen"), ("aptitude_plan", "human_shortlist"), ("gd_plan", "human_shortlist"),
                   ("technical_plan", "human_shortlist"), ("coding_plan", "human_shortlist"),
                   ("question_verify", "human_shortlist"), ("evaluation", "question_critic"),
                   ("human_final", "evaluation"), ("human_final", "human_shortlist"),
                   ("communication", "human_final"), ("response_monitoring", "communication")]

DECISION_WORDS = re.compile(
    r"\b(auto[- ]?(?:reject|rank|hire|select)|reject\s+candidate|rank\s+candidates?|"
    r"final\s+(?:decision|selection)\s+by\s+(?:ai|agent|model)|score\s+candidates?\s+for\s+rejection)\b",
    re.I,
)


ROUNDS = ("aptitude", "group_discussion", "technical", "coding")  # the platform's rounds, in the order they run
ROUND_LABELS = {"aptitude": "aptitude test", "group_discussion": "group discussion",
                "technical": "technical test", "coding": "coding test"}
_NOUN = r"(?:tests?|rounds?|challenges?|assessments?|exams?|interviews?|exercises?|screens?|stages?|sessions?|papers?)"
_ROUND_RE = re.compile(
    rf"\b(?:(?P<aptitude>aptitude)|(?P<group_discussion>group[\s-]+discussions?|gds?)|(?P<technical>technical)"
    rf"|(?P<coding>coding|programming))(?P<noun>\s+{_NOUN})?\b", re.I)
# A bare "technical" or "coding" is a round only in a list of rounds ("technical and coding only"), never in
# "technical debt" or "coding bootcamp".
_BARE_OK = re.compile(r"\s*(?:$|[,.;:!?)/&+]|(?:and|or|nor|only|alone|plus|as\s+well|too|either|first|then|before|after|last|followed)\b)", re.I)
_R = r"<r\d>"
_LIST = rf"{_R}(?:\s*(?:,\s*(?:and|or)?|and|or|nor|plus|&|/|\+|as\s+well\s+as)\s*(?:(?:the|an?|no|any)\s+)?{_R})*"
_ART = r"(?:(?:an?|the|any|our|usual|separate|both|one|single)\s+){0,3}"
_KEEP_RE = re.compile(rf"\b(?:do\s+not|don'?t|never|must\s+not|should\s+not)\s+(?:skip|drop|omit|exclude|remove|leave\s+out)\s+{_ART}({_LIST})", re.I)
_EXCLUDE_RES = [re.compile(pattern, re.I) for pattern in (
    rf"\b(?:no|without|skip(?:ping)?|drop(?:ping)?|omit(?:ting)?|exclud\w+|remov\w+|leav\w+\s+out|minus|except(?:\s+for)?"
    rf"|no\s+need\s+(?:for|to\s+(?:run|have|hold|do|include))"
    rf"|(?:do\s+not|don'?t|does\s+not|doesn'?t|will\s+not|won'?t|shall\s+not)\s+(?:need|want|require|run|have|hold|do|include|use|bother\s+with))"
    rf"\s+{_ART}({_LIST})",
    rf"({_LIST})\s+(?:is|are|will\s+be|can\s+be|should\s+be|may\s+be)\s+(?:not\s+(?:needed|required|necessary|wanted)"
    rf"|unnecessary|skipped|dropped|omitted|excluded|left\s+out)",
)]
_ONLY_RES = [re.compile(pattern, re.I) for pattern in (
    rf"\b(?:only|just|solely|exclusively|purely)\s+(?:(?:an?|the|one|single|run|do|use|need|want|have|hold|conduct|with|on)\s+){{0,3}}({_LIST})",
    rf"({_LIST})\s*,?\s*(?:only|alone)\b",
    rf"\brounds?\s*(?:should|must|will|shall|need\s+to|are\s+to)?\s*(?:be|are|:|consist\s+of|comprise)\s*:?\s*{_ART}({_LIST})",
)]
_NOTHING_ELSE_RE = re.compile(r"\bnothing\s+(?:else|more)\b|\bno\s+other\s+(?:rounds?|tests?|stages?|assessments?)\b|\bthat(?:'s|\s+is)\s+(?:it|all)\b", re.I)
_INCLUDE_RE = re.compile(
    rf"\b(?:includ\w+|add(?:ing)?|with|must\s+have|make\s+sure\s+(?:there\s+is|we\s+have)|ensure\s+(?:there\s+is)?|keep(?:ing)?"
    rf"|need|want|require|have|run|conduct|hold|plus|also)\s+{_ART}({_LIST})", re.I)
_ROUND_HEDGE_RE = re.compile(
    r"\b(?:maybe|perhaps|possibly|might|not\s+sure|unsure|if\s+possible|or\s+not|you\s+(?:choose|decide|pick)|up\s+to\s+you"
    r"|optional(?:ly)?|consider|probably|ideally|unless|depending|whichever|either)\b", re.I)
_ORDER_RE = re.compile(r"\b(?:first|then|followed\s+by|before|prior\s+to|start(?:ing)?\s+with|begin(?:ning)?\s+with|end(?:ing)?\s+with|last|finally|afterwards?)\b", re.I)
_AFTER_RE = re.compile(rf"<r(\d)>(?:[\s,]+\w+){{0,3}}?[\s,]+(?:after|following)\s+{_ART}<r(\d)>", re.I)
_UNAVAILABLE_RE = re.compile(
    rf"\b(psychometric|typing|personality|iq|english(?:\s+language)?|language(?:\s+proficiency)?|case[\s-]stud(?:y|ies)|system[\s-]design"
    rf"|take[\s-]home|presentation|whiteboard|pair[\s-]programming|handwriting|culture[\s-]fit|behaviou?ral|verbal|reasoning"
    rf"|communication\s+skills?)\s+{_NOUN}\b", re.I)
_NO_ROUNDS_RE = re.compile(r"\b(?:no|without\s+any|skip|drop|exclude|remove|omit)\s+(?:all|every|any|each)?\s*(?:of\s+)?(?:the\s+)?"
                           r"(?:assessment\s+)?(?:rounds?|assessments?)\b(?!\s+(?:of|other))", re.I)
_DELEGATED_RE = re.compile(r"\b(?:whichever|whatever|any|some)\s+(?:of\s+the\s+)?(?:rounds?|tests?|stages?|assessments?)\s+(?:you|that\s+you|as\s+you)\b"
                           r"|\brounds?\s+(?:you|that\s+you)\s+(?:think|feel|consider|see\s+fit|find|like|prefer)\b", re.I)
_COUNT_WORDS = {"one": 1, "a single": 1, "single": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_COUNT_RE = re.compile(r"\b(\d|one|a\s+single|single|two|three|four|five|six)(\s+(?:or|to)\s+(?:\d|one|two|three|four|five|six))?"
                       r"\s+(?:assessment\s+|selection\s+|test\s+)?rounds?\b", re.I)


def round_constraints(objective: str) -> dict:
    """Read the assessment rounds an objective asks for. Rules only: this is what a plan must comply with.

    Returns the rounds in the order the platform runs them, how they were decided, and the questions to put
    to HR when the instructions contradict each other or cannot be read with confidence.
    """
    excluded: set[str] = set()
    only: set[str] = set()
    included: set[str] = set()
    questions: list[str] = []
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", objective or ""):
        found: list[str] = []

        def mark(m: re.Match) -> str:
            name = m.lastgroup if m.lastgroup != "noun" else next(k for k in ROUNDS if m.group(k))
            if not m.group("noun") and name != "group_discussion" and not _BARE_OK.match(sentence, m.end()):
                return m.group(0)
            found.append(name)
            return f"<r{len(found) - 1}>"

        text = _ROUND_RE.sub(mark, sentence)
        if not found:
            unavailable = _UNAVAILABLE_RE.search(sentence)
            if unavailable:
                questions.append(f"The platform has no {unavailable.group(0).lower()}. Its rounds are: "
                                 + ", ".join(ROUND_LABELS.values()) + ". Which of these should run?")
            continue
        used: dict[int, str] = {}

        def take(pattern: re.Pattern, kind: str) -> None:
            for m in pattern.finditer(text):
                for index in re.findall(r"<r(\d)>", m.group(1)):
                    used.setdefault(int(index), kind)

        take(_KEEP_RE, "include")
        for pattern in _EXCLUDE_RES:
            take(pattern, "exclude")
        for pattern in _ONLY_RES:
            take(pattern, "only")
        take(_INCLUDE_RE, "include")
        if _NOTHING_ELSE_RE.search(text):
            for index in range(len(found)):
                if used.get(index, "include") == "include":
                    used[index] = "only"
        for index, kind in used.items():
            {"exclude": excluded, "only": only, "include": included}[kind].add(found[index])
        decided = [found[i] for i, kind in used.items() if kind in {"exclude", "only"}]
        if decided and _ROUND_HEDGE_RE.search(text):
            questions.append("The instruction about the " + " and ".join(ROUND_LABELS[r] for r in dict.fromkeys(decided))
                             + " is not definite. Should it run or not?")
        unavailable = _UNAVAILABLE_RE.search(sentence)
        if unavailable:
            questions.append(f"The platform has no {unavailable.group(0).lower()}. Its rounds are: "
                             + ", ".join(ROUND_LABELS.values()) + ". Which of these should run?")
        if len(set(found)) > 1 and _ORDER_RE.search(text) or _AFTER_RE.search(text):
            wanted = list(dict.fromkeys(found))
            for later, earlier in _AFTER_RE.findall(text):  # "coding after aptitude": aptitude comes first
                a, b = found[int(later)], found[int(earlier)]
                if a != b and wanted.index(a) < wanted.index(b):
                    wanted.remove(b)
                    wanted.insert(wanted.index(a), b)
            if wanted != [r for r in ROUNDS if r in wanted]:
                questions.append("Rounds always run in this order: " + ", ".join(ROUND_LABELS[r] for r in ROUNDS if r in wanted)
                                 + ". The requested order (" + ", ".join(ROUND_LABELS[r] for r in wanted)
                                 + ") is not available. Is the fixed order acceptable?")
    if _DELEGATED_RE.search(objective or ""):  # "skip whichever rounds you think are unnecessary": HR's call, not ours
        questions.append("The objective leaves the choice of rounds open. Which should run? Available: " + ", ".join(ROUND_LABELS.values()) + ".")
    if _NO_ROUNDS_RE.search(objective or ""):
        excluded = set(ROUNDS)
    stages = [r for r in ROUNDS if r in only] if only else [r for r in ROUNDS if r not in excluded]
    conflicts = (only & excluded) | (excluded & included) | ((included - only) if only else set())
    if conflicts:
        questions.append("The instructions disagree about the " + " and ".join(ROUND_LABELS[r] for r in ROUNDS if r in conflicts)
                         + ". Should it run?")
    if not stages:
        questions.append("Every round was excluded. At least one assessment round is needed: which should run?")
    count = _COUNT_RE.search(objective or "")
    if count:
        number = _COUNT_WORDS.get(re.sub(r"\s+", " ", count.group(1).lower()), None) or (int(count.group(1)) if count.group(1).isdigit() else 0)
        # Beside a stated number, a bare round word is a round: "three rounds: aptitude, technical and coding for ...".
        # (in a list only: after a comma or "and", so "coding bootcamp" stays a job description)
        mentioned = {next(k for k in ROUNDS if m.group(k)) for m in _ROUND_RE.finditer(objective)
                     if m.group("noun") or m.group("group_discussion") or _BARE_OK.match(objective, m.end())
                     or re.search(r"(?:,|\band|\bor|&|\bplus)\s*$", objective[:m.start()], re.I)}
        if not excluded and not count.group(2) and len(mentioned) == number < len(ROUNDS) and only <= mentioned:
            only, stages = mentioned, [r for r in ROUNDS if r in mentioned]
        explicit = bool(only or excluded)
        if count.group(2) or number > len(ROUNDS) or (explicit and number != len(stages)) or (not explicit and number != len(ROUNDS)):
            questions.append(f"The objective asks for {count.group(0).lower()}"
                             + (f", but the named rounds make {len(stages)}" if explicit else "")
                             + ". Which rounds should run? Available: " + ", ".join(ROUND_LABELS.values()) + ".")
    return {"stages": stages or list(ROUNDS), "source": "explicit" if (only or excluded) else "default",
            "requested_only": [r for r in ROUNDS if r in only], "excluded": [r for r in ROUNDS if r in excluded],
            "clarifications": list(dict.fromkeys(questions))}


def objective_features(objective: str, config: dict | None = None, stages: list[str] | None = None) -> dict:
    """Deterministic reading of the objective that shapes the plan."""
    text = (objective or "").lower()
    cfg = config or {}
    chosen_stages = [r for r in ROUNDS if r in (stages or cfg.get("stages") or [])]  # HR's own selection wins
    if not chosen_stages:
        chosen_stages = round_constraints(objective)["stages"]
    if settings.coding_disabled:
        chosen_stages = [stage for stage in chosen_stages if stage != "coding"]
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

    def needs(node: str, target: str, seen: set[str] | None = None) -> bool:
        seen = seen or set()
        if node in seen:
            return False
        seen.add(node)
        return any(dep == target or needs(dep, target, seen) for dep in graph.get(node, []))

    if not errors:  # the order nothing may change: no assessment before the shortlist, no outcome before the final decision
        for after, before in MANDATORY_ORDER:
            if after in graph and before in graph and not needs(after, before):
                errors.append(f"Mandatory dependency missing: {after} must come after {before}.")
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
        if str(item.get("id")) in catalog:  # a known task keeps its own agent, tool and dependencies
            if item["id"] not in {t["id"] for t in tasks}:
                tasks.append(dict(catalog[item["id"]], depends_on=list(catalog[item["id"]]["depends_on"])))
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
    # Rounds are decided before the model is asked (HR's instructions, read by rules). What the model chose is
    # recorded, then the required rounds are enforced: a round it dropped is restored, one it added is removed.
    required = [STAGE_TASKS[stage] for stage in baseline["stages"]]
    chosen = [stage for stage, tid in STAGE_TASKS.items() if tid in {t["id"] for t in tasks}]
    repairs = [f"restored {tid}" for tid in required if tid not in {t["id"] for t in tasks}] \
        + [f"removed {t['id']}" for t in tasks if t["id"] in STAGE_TASKS.values() and t["id"] not in required]
    tasks = [t for t in tasks if t["id"] not in STAGE_TASKS.values() or t["id"] in required]
    # The core pipeline is not optional either.
    restored = [tid for tid in (*CORE_TASKS, *required) if tid in catalog and tid not in {t["id"] for t in tasks}]
    tasks += [dict(catalog[tid], depends_on=list(catalog[tid]["depends_on"])) for tid in restored]
    order = {tid: i for i, tid in enumerate(catalog)}
    tasks.sort(key=lambda t: order.get(t["id"], len(order)))
    # Re-attach human gates if the model dropped them.
    ids = {t["id"] for t in tasks}
    for t in tasks:  # dependencies on tasks the model left out are dropped
        t["depends_on"] = [d for d in t["depends_on"] if d in ids or d in baseline["human_gates"]]
    stages = list(baseline["stages"])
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
        "model_stages": chosen,  # the rounds the model's own answer contained, before enforcement
        "constraint_repairs": repairs,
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
    "You are the Supervisor Agent of a recruitment platform. The core pipeline with its two human approval steps "
    "is added by the system. Read which assessment rounds the objective asks for, then pick the optional tasks "
    "it needs. Return JSON only."
)
_ROUND_READING = (
    "Rounds available, always run in this order: " + ", ".join(ROUNDS) + " (group_discussion is also called GD).\n"
    "Which rounds does the objective ask to run? All four when it gives no instruction about rounds; a round word "
    "used in another sense (technical writer, coding bootcamp) is not an instruction. Set unclear to true when the "
    "instruction is contradictory, indefinite, leaves the choice to you, asks for another order, asks for a round "
    "that is not available, or gives a number of rounds that does not match the rounds named.\n"
)


def _read_rounds(raw: dict) -> tuple[list[str], bool]:
    rounds = raw.get("rounds")
    named = [str(r).lower() for r in rounds] if isinstance(rounds, list) else []
    stages = [r for r in ROUNDS if r in named]
    return stages, bool(raw.get("unclear")) or not stages or len(stages) != len(set(named))


def _second_round_reading(objective: str, **record) -> tuple[list[str], bool] | None:
    """The same question put to the verifier model, which never sees the first reading. None when it cannot answer."""
    try:
        raw, _ = llm.chat_json(
            [{"role": "system", "content": "You read a hiring objective. Return JSON only."},
             {"role": "user", "content": f"Objective: {objective}\n{_ROUND_READING}" 'Return {"rounds": ["..."], "unclear": false}'}],
            required=["rounds"], purpose="plan_verification", max_tokens=120, **record)
    except Exception:
        return None
    return _read_rounds(raw)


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
    explicit = [r for r in ROUNDS if r in (stages or (config or {}).get("stages") or [])]
    constraints = {"stages": explicit, "source": "selected", "clarifications": []} if explicit else round_constraints(objective)
    result["constraints"] = constraints
    result["clarifications"] = constraints["clarifications"]
    # compliance: raw is the model's own answer, final is the plan put into effect
    result["compliance"] = {"required_stages": features["stages"], "model_stages": None, "raw": None,
                            "final": baseline["stages"] == features["stages"], "repaired": False}
    if constraints["clarifications"]:
        # Contradictory or unclear instructions are HR's to settle: no model guesses at them.
        result["errors"] = ["Clarification needed: " + q for q in constraints["clarifications"]]
        return result
    if use_llm is None:
        use_llm = any(name not in {"deterministic", ""} for name in llm.settings.llm_chain)
    if not use_llm:
        return result
    catalog = {t["id"]: t for t in _catalog(objective)["tasks"]}
    required = [STAGE_TASKS[stage] for stage in features["stages"]]
    prompt = (
        f"Objective: {objective}\n{_ROUND_READING}Optional tasks (id: purpose):\n"
        + "\n".join(f"{tid}: {catalog[tid]['title']}" for tid in OPTIONAL_TASKS)
        + '\nReturn {"rounds": ["..."], "unclear": false, "tasks": ["optional task ids"], "rationale": "at most 12 words"}'
    )
    try:
        specs = llm.provider_specs(tier="plan")
        local = bool(specs) and specs[0].kind == "ollama"
        raw, response = llm.chat_json(
            [{"role": "system", "content": _PLAN_SYSTEM}, {"role": "user", "content": prompt}],
            required=["tasks"], db=db, org_id=org_id, campaign_id=campaign_id,
            task_id=task_id, purpose="supervisor_plan", max_tokens=200,
            # The rounds are fixed, so what is left is a short selection: no long reasoning is needed.
            thinking=os.getenv("THENEWHR_PLAN_THINKING", "0") == "1",
            # CPU-only local models need longer than the default request timeout for a plan.
            timeout=max(llm.settings.llm_timeout_seconds, float(os.getenv("THENEWHR_PLAN_TIMEOUT", "180"))) if local
            else min(llm.settings.llm_timeout_seconds, 60.0),
        )
        reading = None
        if isinstance(raw.get("rounds"), list) and not explicit:
            # The model read the round instruction on its own. The rules' reading stands when both agree. When they
            # differ, the rules found no instruction, and an independent second model gives the same reading as the
            # first, that reading is used (HR sees and edits the plan before it runs). Anything else is a question
            # for HR: no plan is built on a reading that one of the readers disputes.
            model_stages, unclear = reading = _read_rounds(raw)
            result["compliance"].update(model_stages=model_stages, raw=not unclear and model_stages == features["stages"])
            if unclear or model_stages != features["stages"]:
                # The readers differ, so the verifier model reads the objective too, without seeing either answer.
                # It sides with the rules: the rules stand, whatever the first model said. It sides with the
                # first model: that reading is used only where the rules found no instruction at all; against an
                # instruction the rules did read, HR is asked. No agreement, or no answer: HR is asked.
                second = _second_round_reading(objective, db=db, org_id=org_id, campaign_id=campaign_id, task_id=task_id)
                result["compliance"]["second_reading"] = list(second[0]) if second and not second[1] else None
                if second == (features["stages"], False):
                    result["compliance"]["read_by"] = "rules, confirmed by the verifier model"
                elif second == (model_stages, False) and not unclear and constraints["source"] == "default" and _ROUND_RE.search(objective):
                    features = objective_features(objective, config, model_stages)
                    baseline = deterministic_plan(objective, features)
                    constraints.update(stages=model_stages, source="model_reading_confirmed")
                    result.update(features=features, plan=baseline)
                    result["compliance"].update(required_stages=model_stages, final=True, read_by="two models")
                else:
                    question = ("The instruction about the rounds can be read in more than one way (rules: "
                                + ", ".join(ROUND_LABELS[r] for r in features["stages"]) + "; model: "
                                + ("not clear" if unclear else ", ".join(ROUND_LABELS[r] for r in model_stages))
                                + "). Which rounds should run?")
                    constraints["clarifications"].append(question)
                    result["errors"] = ["Clarification needed: " + question]
                    return result
            raw = {**raw, "tasks": [STAGE_TASKS[r] for r in features["stages"]] + [t for t in raw.get("tasks", []) if t not in STAGE_TASKS.values()]}
        candidate = _normalise_llm_plan(raw, objective, baseline)
        errors = validate_plan(candidate)
        if reading is None:
            result["compliance"].update(model_stages=candidate["model_stages"], raw=candidate["model_stages"] == features["stages"])
        result["compliance"]["repaired"] = bool(candidate["constraint_repairs"])
        if errors:
            result["errors"] = ["LLM plan rejected by deterministic validation: " + "; ".join(errors[:6])]
            result["validation"] = {"valid": False, "errors": errors}
        else:
            result.update({
                "plan": candidate, "source": "llm", "provider": response.provider, "model": response.model,
                "cost_usd": response.cost_usd, "latency_ms": response.latency_ms,
                "validation": {"valid": True, "errors": []},
            })
            result["compliance"]["final"] = candidate["stages"] == features["stages"]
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
