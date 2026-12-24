"""ProofScreen and SkillVerify evidence investigation.

ProofScreen maps each job requirement to a verbatim resume line (or records why
no reliable evidence exists). SkillVerify records public repository observations.
Neither produces a hiring decision.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from urllib.request import Request, urlopen

from .evaluation import evaluate_equals
from .privacy import INJECTION_RE

SKILLS = (
    "Python Java JavaScript TypeScript React SQL PostgreSQL MySQL MongoDB Docker Kubernetes Git Linux "
    "AWS Azure GCP Node.js HTML CSS FastAPI Django Flask GraphQL Rust Go C C++ C# Swift Kotlin Redis "
    "Terraform Excel Tableau Pandas NumPy PyTorch TensorFlow Spark Kafka RabbitMQ Jenkins CI/CD Ansible "
    "Figma REST gRPC Microservices Spring Spring Boot Express Next.js Vue Angular Tailwind Selenium "
    "Playwright Jest Pytest JUnit Linux Bash PowerShell Statistics Machine Learning Deep Learning NLP "
    "Data Analysis Data Engineering ETL Airflow Snowflake BigQuery Databricks Security SIEM Firewall "
    "Penetration Testing Cryptography OAuth JWT Prometheus Grafana ELK Nginx GitLab GitHub Actions"
).split()

# Aliases that should count as the same requirement skill.
ALIASES = {
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "py": "Python",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "node": "Node.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "reactjs": "React",
    "react.js": "React",
    "c++": "C++",
    "cpp": "C++",
    "c#": "C#",
    "csharp": "C#",
    "golang": "Go",
    "k8s": "Kubernetes",
}

AMBIGUOUS_SKILLS = {"Go", "R", "C"}

AFFIRMATIVE_VERBS = re.compile(
    r"^[\s•*\-–—]*(built|created|developed|implemented|used|wrote|designed|tested|deployed|"
    r"maintained|managed|worked|led|practiced|programmed|optimized|integrated|automated|"
    r"migrated|delivered|engineered|architected|configured|administered|analyzed|analysed|"
    r"authored|shipped|owned|reviewed|debugged|refactored|scaled|supported|taught|mentored|"
    r"experience(\s+with|\s+in|\s+using)?|proficient(\s+in|\s+with)?|skilled(\s+in|\s+with)?|"
    r"expert\s+in|knowledge\s+of|skills|technologies|tools|tech\s+stack|projects?|"
    r"worked\s+with|hands[- ]on|familiar\s+with|exposure\s+to)\b",
    re.I,
)

NEGATION_RE = re.compile(
    r"\b(no|not|never|without|unfamiliar|didn't|did not|haven't|have not|hasn't|cannot|lack|"
    r"lacking|none|zero)\b",
    re.I,
)
LEARNING_RE = re.compile(
    r"\b(learning|beginner|beginner\s+in|plan\s+to|want\s+to|hope\s+to|coursework|"
    r"currently\s+studying|studied\s+theory|tutorial|introductory|basic\s+understanding)\b",
    re.I,
)
PARTIAL_RE = re.compile(
    r"\b(basic|familiar|exposure|some|introductory|coursework|academic|student|beginner)\b",
    re.I,
)

STATUS_FOUND = "evidence_found"
STATUS_PARTIAL = "partial_evidence"
STATUS_AMBIGUOUS = "ambiguous_evidence"
STATUS_NONE = "no_evidence"
STATUS_CLARIFY = "requires_clarification"

COVERED_STATUSES = {STATUS_FOUND, STATUS_PARTIAL}


def canonical_skill(term: str) -> str | None:
    lowered = term.strip().lower()
    if lowered in ALIASES:
        return ALIASES[lowered]
    for skill in SKILLS:
        if skill.lower() == lowered:
            return skill
    return None


def skill_pattern(skill: str) -> re.Pattern:
    escaped = re.escape(skill)
    return re.compile(r"(?<![A-Za-z0-9_+#])" + escaped + r"(?![A-Za-z0-9_+#])", re.I)


def has_skill(skill: str, text: str) -> bool:
    return bool(skill_pattern(skill).search(text or ""))


def extract_skills(text: str) -> list[str]:
    found: list[str] = []
    for skill in SKILLS:
        if skill not in found and has_skill(skill, text):
            found.append(skill)
    lowered = (text or "").lower()
    for alias, canonical in ALIASES.items():
        if canonical in found:
            continue
        if re.search(r"(?<![A-Za-z0-9_+#])" + re.escape(alias) + r"(?![A-Za-z0-9_+#])", lowered):
            found.append(canonical)
    return found


def extract_requirements(
    job_description: str,
    required_skills: list[str] | None = None,
    preferred_skills: list[str] | None = None,
) -> list[dict]:
    """Return the requirement list for a campaign (explicit skills first, then JD terms)."""
    requirements: list[dict] = []

    def add(skill: str, kind: str) -> None:
        canonical = canonical_skill(skill) or skill.strip()
        if not canonical:
            return
        if any(r["skill"].lower() == canonical.lower() for r in requirements):
            return
        requirements.append({"skill": canonical, "text": f"{canonical} experience", "kind": kind})

    for s in required_skills or []:
        add(s, "required")
    if not required_skills:
        for skill in extract_skills(job_description):
            add(skill, "required")
    for s in preferred_skills or []:
        add(s, "preferred")
    if not requirements:
        # Fall back to nouns/phrases from the description so the review is never empty.
        for phrase in re.findall(r"[A-Za-z][A-Za-z0-9+#.\-]{2,}", job_description or ""):
            if phrase.lower() not in {"and", "the", "with", "for", "experience", "developer", "engineer", "role", "team"}:
                add(phrase, "required")
            if len(requirements) >= 5:
                break
    return requirements


def _is_eligible_line(line: str, known_identifiers: list[str]) -> tuple[bool, str]:
    stripped = line.strip()
    if not stripped:
        return False, "empty"
    if INJECTION_RE.search(stripped):
        return False, "injection"
    lowered = stripped.lower()
    for token in known_identifiers:
        if token and re.search(re.escape(token), stripped, re.I):
            return False, "identity"
    if re.search(
        r"@|\b(name|age|gender|dob|male|female|born|years old|college|university|school|institute|"
        r"iit|nit|education|pronouns|photo|address|phone|mobile)\b|\d{7,}",
        stripped,
        re.I,
    ):
        return False, "identity_or_contact"
    if not AFFIRMATIVE_VERBS.match(stripped):
        return False, "not_an_achievement_line"
    return True, "ok"


def screen_line(skill: str, line: str) -> tuple[bool, str]:
    """Return (eligible, reason) for one line and skill."""
    if not has_skill(skill, line):
        return False, "absent"
    if INJECTION_RE.search(line):
        return False, "injection"
    if NEGATION_RE.search(line):
        return False, "negated"
    if LEARNING_RE.search(line):
        return False, "learning_only"
    return True, "ok"


def screen_resume(
    resume_text: str,
    requirements: list[dict],
    *,
    known_identifiers: list[str] | None = None,
) -> list[dict]:
    """Produce one evidence record per requirement with verbatim citation validation."""
    identifiers = [i.strip() for i in (known_identifiers or []) if i and len(i.strip()) >= 2]
    lines = (resume_text or "").splitlines()
    results: list[dict] = []
    for req in requirements:
        skill = req.get("skill") or req.get("text") or ""
        status = STATUS_NONE
        quote = ""
        line_no = None
        confidence = 0.0
        clarification = ""
        validation = {"checked": True, "reason": "no_candidate_line"}
        saw_negative = False
        saw_learning = False
        saw_ambiguous = False
        saw_partial = False
        for idx, raw in enumerate(lines, start=1):
            stripped = raw.strip()
            if not stripped or not has_skill(skill, stripped):
                continue
            eligible, reason = _is_eligible_line(stripped, identifiers)
            if reason == "injection":
                continue
            if not eligible:
                if reason in {"identity", "identity_or_contact"}:
                    # "Used Python at Example College" is not credible evidence.
                    continue
                # Non-achievement lines still surface negated or learning mentions
                # as clarification questions instead of silent "no evidence".
                if NEGATION_RE.search(stripped):
                    saw_negative = True
                elif LEARNING_RE.search(stripped):
                    saw_learning = True
                continue
            eligible_2, reason_2 = screen_line(skill, stripped)
            if not eligible_2:
                if reason_2 == "negated":
                    saw_negative = True
                elif reason_2 == "learning_only":
                    saw_learning = True
                continue
            if skill in AMBIGUOUS_SKILLS and re.search(r"\bgo\b", stripped, re.I) and not re.search(
                r"\b(go|golang)\s+(service|api|backend|microservice|module|worker|binary)\b", stripped, re.I
            ):
                saw_ambiguous = True
                continue
            if PARTIAL_RE.search(stripped):
                saw_partial = True
                candidate_quote, candidate_line = stripped, idx
                continue
            status = STATUS_FOUND
            quote, line_no = stripped, idx
            confidence = 0.9
            validation = {"checked": True, "reason": "affirmative_project_or_skill_line"}
            break
        if status == STATUS_NONE:
            if saw_negative:
                status = STATUS_CLARIFY
                confidence = 0.2
                clarification = f"The résumé mentions {skill} in a negative statement. Ask about actual experience."
                validation = {"checked": True, "reason": "negated_mention"}
            elif saw_learning:
                status = STATUS_CLARIFY
                confidence = 0.25
                clarification = f"The résumé mentions {skill} as learning or coursework. Ask about applied experience."
                validation = {"checked": True, "reason": "learning_mention"}
            elif saw_ambiguous:
                status = STATUS_AMBIGUOUS
                confidence = 0.3
                clarification = f"The term {skill} is ambiguous in the résumé. Ask for a concrete example."
                validation = {"checked": True, "reason": "ambiguous_term"}
            elif saw_partial:
                status = STATUS_PARTIAL
                quote, line_no = candidate_quote, candidate_line
                confidence = 0.55
                clarification = f"Ask for a concrete {skill} project or result."
                validation = {"checked": True, "reason": "qualified_mention"}
        # Independent verbatim citation check using Future AGI's local equals evaluator.
        if quote:
            if line_no is None or not (1 <= line_no <= len(lines)):
                quote, line_no, status = "", None, STATUS_NONE
                validation = {"checked": True, "reason": "invalid_line"}
            else:
                original = lines[line_no - 1].strip()
                eval_result = evaluate_equals(quote, original)
                validation = {
                    "checked": True,
                    "reason": validation.get("reason", ""),
                    "future_agi": eval_result,
                }
                if not eval_result["passed"]:
                    quote, line_no, status, confidence = "", None, STATUS_NONE, 0.0
        results.append(
            {
                "requirement_id": req.get("id"),
                "requirement_text": req.get("text", skill),
                "skill": skill,
                "kind": req.get("kind", "required"),
                "status": status,
                "quote": quote,
                "line_no": line_no,
                "confidence": confidence,
                "clarification": clarification,
                "validation": validation,
            }
        )
    return results


def coverage(rows: list[dict]) -> dict:
    total = len(rows)
    found = sum(1 for r in rows if r["status"] == STATUS_FOUND)
    partial = sum(1 for r in rows if r["status"] == STATUS_PARTIAL)
    ambiguous = sum(1 for r in rows if r["status"] == STATUS_AMBIGUOUS)
    clarify = sum(1 for r in rows if r["status"] == STATUS_CLARIFY)
    none = sum(1 for r in rows if r["status"] == STATUS_NONE)
    covered = found + partial
    return {
        "total": total,
        "evidence_found": found,
        "partial": partial,
        "ambiguous": ambiguous,
        "requires_clarification": clarify,
        "no_evidence": none,
        "covered": covered,
        "ratio": round(covered / total, 3) if total else 0.0,
    }


@dataclass
class GitHubObservation:
    status: str = "unverified"  # observed | no_repositories | unavailable | invalid
    handle_hash: str = ""
    repo_url: str = ""
    repo_owner: str = ""
    repos: list[dict] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    limitations: str = ""
    error: str = ""


def github_observe(handle: str, timeout: float = 6.0) -> GitHubObservation:
    """Retrieve owned, non-fork public repositories and their primary languages.

    Repository code is never downloaded or executed. Popularity, commit counts and
    missing activity are never used as competence signals.
    """
    import hashlib

    if not isinstance(handle, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,39}", handle.strip()):
        return GitHubObservation(status="invalid", error="Enter a GitHub username.")
    handle = handle.strip()
    obs = GitHubObservation(handle_hash=hashlib.sha256(handle.lower().encode()).hexdigest())
    obs.limitations = (
        "Primary repository language only. Does not prove authorship or proficiency. "
        "Private repositories are not visible. Missing work is unverified and never penalized."
    )
    url = f"https://api.github.com/users/{handle}/repos?sort=pushed&per_page=100"
    req = Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "TheNewHR/local"})
    try:
        with urlopen(req, timeout=timeout) as response:
            data = json.load(response)
        if not isinstance(data, list):
            return GitHubObservation(status="unavailable", handle_hash=obs.handle_hash, limitations=obs.limitations,
                                     error="Unexpected GitHub response.")
        repos = []
        languages: list[str] = []
        for repo in data[:100]:
            if not isinstance(repo, dict) or repo.get("fork"):
                continue
            owner = ((repo.get("owner") or {}).get("login") or "")
            if owner.lower() != handle.lower():
                continue
            lang = repo.get("language")
            repos.append(
                {
                    "name": repo.get("name", ""),
                    "url": repo.get("html_url", ""),
                    "owner": owner,
                    "language": lang if isinstance(lang, str) else "",
                    "pushed_at": repo.get("pushed_at", ""),
                }
            )
            if isinstance(lang, str) and lang and lang not in languages:
                languages.append(lang)
        obs.repos = repos
        obs.languages = languages
        obs.repo_owner = handle
        obs.repo_url = f"https://github.com/{handle}"
        obs.status = "observed" if repos else "no_repositories"
        if not repos:
            obs.limitations = "No owned public repositories found. Evidence stays unverified; no penalty."
    except Exception:
        obs.status = "unavailable"
        obs.limitations = "GitHub was unavailable. Evidence stays unverified; no penalty."
        obs.error = "Lookup failed."
    return obs
