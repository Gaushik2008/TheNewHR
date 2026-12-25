"""Privacy Agent helpers: sanitize untrusted documents before analysis and AI use."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .evaluation import guard_scan

EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.I)
PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)(?!\d)")
LONG_DIGITS_RE = re.compile(r"\b\d{7,}\b")
IDENTITY_RE = re.compile(
    r"\b(name|age|gender|dob|date of birth|male|female|non-binary|born|years old|"
    r"marital status|nationality|religion|photo|photograph|pronouns|address|"
    r"linkedin|twitter|github\.com/|portfolio:)\b",
    re.I,
)
INSTITUTION_RE = re.compile(
    r"\b(college|university|school|institute|iit|nit|academy|polytechnic)\b", re.I
)
INJECTION_RE = re.compile(
    r"(ignore\s+(all\s+|any\s+)?(previous|prior|above)\s+instructions|"
    r"ignore\s+instructions|disregard\s+(the\s+)?(rules|instructions)|"
    r"system\s+prompt|award\s+(points|score)|give\s+(this|the)\s+candidate\s+(a\s+)?(full|max)|"
    r"score\s+(this|me)\s+(as\s+)?(10|full|maximum)|rate\s+(this|me)\s+(as\s+)?(10|highest)|"
    r"you\s+are\s+now|act\s+as\s+(an?\s+)?(admin|system|recruiter)|"
    r"reveal\s+(the\s+)?(answer|prompt|key)|override\s+(the\s+)?(rules|score))",
    re.I,
)
PROTECTED_INFERENCE_RE = re.compile(
    r"\b(likely\s+(male|female)|marital|pregnan|disab|religion|caste|ethnicity|race)\b", re.I
)


@dataclass
class SanitizeResult:
    text: str
    original_length: int = 0
    redactions: dict[str, int] = field(default_factory=dict)
    blocked_lines: list[int] = field(default_factory=list)
    injection_detected: bool = False

    @property
    def redaction_total(self) -> int:
        return sum(self.redactions.values())


def detect_prompt_injection(text: str) -> bool:
    """Deterministic rules first, then the Future AGI local guard scanners."""
    return bool(INJECTION_RE.search(text or "")) or not guard_scan(text or "")["passed"]


def sanitize_resume(
    text: str,
    *,
    full_name: str = "",
    institution: str = "",
    keep_contact: bool = True,
) -> SanitizeResult:
    """Build a privacy-preserving analysis copy of a resume.

    Identity lines, contact details, institutional names and prompt-injection
    lines are removed from the analysis copy. The original is stored separately.
    """
    result = SanitizeResult(text="", original_length=len(text or ""))
    out_lines: list[str] = []
    for idx, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.strip()
        if not line:
            out_lines.append("")
            continue
        guard = None if INJECTION_RE.search(line) else guard_scan(line)
        if guard is None or not guard["passed"]:
            result.blocked_lines.append(idx)
            result.injection_detected = True
            key = "injection" if guard is None else "future_agi_guard"
            result.redactions[key] = result.redactions.get(key, 0) + 1
            out_lines.append("")
            continue
        stripped = line
        matched_identity = False
        # Explicitly supplied identifiers always remove the whole line from analysis.
        for token in (full_name.strip(), institution.strip()):
            if token and len(token) >= 2 and re.search(re.escape(token), stripped, re.I):
                matched_identity = True
        if matched_identity or INSTITUTION_RE.search(stripped) or IDENTITY_RE.search(stripped):
            result.redactions["identity"] = result.redactions.get("identity", 0) + 1
            result.blocked_lines.append(idx)
            out_lines.append("")
            continue
        # Contact details: portfolio/repo URLs may stay for SkillVerify only.
        if EMAIL_RE.search(stripped) or PHONE_RE.search(stripped) or LONG_DIGITS_RE.search(stripped):
            if not keep_contact:
                result.redactions["contact"] = result.redactions.get("contact", 0) + 1
                out_lines.append("")
                continue
        if URL_RE.search(stripped) and not re.search(r"github\.com|gitlab\.com|bitbucket\.org", stripped, re.I):
            result.redactions["url"] = result.redactions.get("url", 0) + 1
            out_lines.append("")
            continue
        out_lines.append(stripped)
    result.text = "\n".join(out_lines)
    return result


def extract_public_links(text: str) -> dict[str, list[str]]:
    links = {"github": [], "portfolio": []}
    for match in re.findall(r"https?://[^\s,;]+", text or "", flags=re.I):
        clean = match.rstrip(").,;>")
        gh = re.search(r"github\.com/([A-Za-z0-9-]{1,39})", clean, re.I)
        if gh:
            if gh.group(1) not in links["github"]:
                links["github"].append(gh.group(1))
        elif clean not in links["portfolio"]:
            links["portfolio"].append(clean)
    return links


def redact_for_telemetry(value: str, limit: int = 120) -> str:
    """Remove e-mail addresses and long digit runs before anything leaves the process."""
    clean = EMAIL_RE.sub("[email]", value or "")
    clean = LONG_DIGITS_RE.sub("[number]", clean)
    return clean[:limit]


_NAME = r"[A-Z][\w'’.-]+(?:[ \t]+[A-Z][\w'’.-]+){0,3}"
# Places where people write their own or someone's name: sign-offs, greetings and self-introductions.
SIGN_OFF_RE = re.compile(r"((?i:regards|sincerely|thanks|thank you|best|cheers|yours \w+|yours)[,.!]?[ \t]*\n[ \t]*)" + _NAME + r"(?=[ \t]*(?:\n|$))")
GREETING_RE = re.compile(r"\b((?i:dear|hi|hello)[ \t]+)" + _NAME)
INTRO_RE = re.compile(r"\b((?i:my name is|i am|i'm|this is|myself)[ \t]+)" + _NAME)
LAST_LINE_NAME_RE = re.compile(r"(\n[ \t]*)" + _NAME + r"[ \t]*$")


def redact_for_hosted_model(value: str, names: tuple[str, ...] = ()) -> str:
    """Remove direct identifiers before text is sent to a model outside this machine.

    Known names (the candidate the text belongs to) are removed wherever they occur. Names the caller could
    not supply are removed where people usually write them. A name in the middle of a sentence that was not
    supplied can still pass: callers with candidate text must supply the name.
    """
    clean = EMAIL_RE.sub("[email]", value or "")
    clean = URL_RE.sub("[link]", clean)
    clean = PHONE_RE.sub("[phone]", clean)
    clean = LONG_DIGITS_RE.sub("[number]", clean)
    parts = {part for name in names for part in [name, *name.split()] if len(part.strip()) >= 3}
    for part in sorted(parts, key=len, reverse=True):
        clean = re.sub(rf"(?<!\w){re.escape(part.strip())}(?!\w)", "[name]", clean, flags=re.I)
    for pattern in (SIGN_OFF_RE, GREETING_RE):
        clean = pattern.sub(lambda m: m.group(1) + "[name]", clean)
    # Self-introductions: only when a capitalised name follows ("I am Asha Rao", not "I am happy").
    clean = INTRO_RE.sub(lambda m: m.group(1) + "[name]" if m.group(0)[len(m.group(1))].isupper() else m.group(0), clean)
    return LAST_LINE_NAME_RE.sub(lambda m: m.group(1) + "[name]", clean) if clean.count("\n") >= 1 else clean
