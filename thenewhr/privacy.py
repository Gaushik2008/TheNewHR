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
            if guard is None:  # blocked by the rule before the SDK scanner ran: still a guard event in the trace
                from . import observability
                observability.emit("guardrail", "blocked", {"blocked_by": "injection_rule", "status": "blocked"})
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
# Other people: a title, or a word that introduces a person, followed by a capitalised name.
_WORD = r"[A-Z][a-zA-Z'’-]+"
TITLE_NAME_RE = re.compile(r"\b((?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Shri|Smt|Sir|Madam)\.?[ \t]+)(" + _WORD + r"(?:[ \t]+" + _WORD + r"){0,2})")
PERSON_CUE_RE = re.compile(
    r"\b((?i:with|from|by|to|cc|told|asked|met|contact(?:ed)?|manager|mentor|colleague|friend|recruiter|referred\s+by|spoke\s+(?:to|with)"
    r"|thanks\s+to|supervisor|professor|teacher|boss|lead|wife|husband|brother|sister|father|mother|son|daughter|named|called"
    r"|and|like|as)[ \t]+)(" + _WORD + r"(?:[ \t]+" + _WORD + r"){0,2})")
NAME_PAIR_RE = re.compile(r"(?<![\w\]])(" + _WORD + r"[ \t]+" + _WORD + r"(?:[ \t]+" + _WORD + r")?)(?!\w)")
NOT_NAMES = set("""january february march april may june july august september october november december monday tuesday wednesday
thursday friday saturday sunday i the a an it this that these those we you he she they my our your if when while after before
because since although however but and or so then also yes no not please thanks thank regards dear hello hi best sincerely
objective role campaign answer message topic recent categories key points return json question decisions sentences passage point
india english hindi tamil spanish french german mr mrs ms miss mx dr prof shri smt sir madam
apache kafka redis rabbitmq nginx linux windows github gitlab jenkins google amazon microsoft oracle postgres mysql mongodb
docker kubernetes python java javascript typescript react angular node django flask spring rest http https sql nosql json xml
git ci cd api aws azure gcp tcp udp dns tls ssl oauth jwt cdn""".split())


def _skill_words() -> set[str]:
    from .screening import ALIASES, SKILLS  # technology names are vocabulary, not people
    return {w.lower() for term in (*SKILLS, *ALIASES, *ALIASES.values()) for w in str(term).split()}
# Personal identifiers and locations.
ID_RE = re.compile(
    r"\b[A-Z]{5}\d{4}[A-Z]\b|\b[A-Z]\d{7}\b|\b\d{3}-\d{2}-\d{4}\b|\b\d{4}[ -]\d{4}[ -]\d{4}\b"
    r"|\b(?:aadhaar|aadhar|pan|passport|ssn|social\s+security|national\s+id|employee\s+id|voter\s+id|driving\s+licen[cs]e|licen[cs]e)"
    r"(?:\s+(?:card|no\.?|number|#))*\s*(?:is|:|#|-)?\s*[A-Z0-9][A-Z0-9-]{4,}\b", re.I)
BIRTH_RE = re.compile(r"\b(?:dob|d\.o\.b\.?|date\s+of\s+birth|born(?:\s+on)?)\s*[:-]?\s*[\w ,./-]{4,24}\d\b|\b\d{1,2}\s*(?:years?|yrs?)[\s-]+old\b|\b\d{1,2}-year-old\b|\baged?\s*[:-]?\s*\d{1,2}\b", re.I)
_STREET = r"(?:street|st|road|rd|avenue|ave|lane|ln|nagar|colony|layout|cross|block|sector|marg|salai|drive|boulevard|blvd|apartments?|towers?|residency|enclave|phase)"
ADDRESS_RE = re.compile(
    r"\b(?:address|residence|residing\s+at|live\s+at|living\s+at|located\s+at)\s*[:-]?\s*[^\n.;]{6,90}"
    rf"|(?:\b(?:flat|house|door|plot|apt|no)\.?\s*)?#?\b\d{{1,4}}[A-Za-z]?(?:[/-]\d+)?,?\s+(?:[\w.'-]+\s+){{0,4}}{_STREET}\b\.?(?:,\s*[A-Z][\w ]{{2,24}}){{0,3}}", re.I)
POSTCODE_RE = re.compile(r"\b\d{3}\s?\d{3}\b|\b\d{5}(?:-\d{4})?\b")
# Things a person may disclose about themselves that a recruitment model has no business reading.
SENSITIVE_RE = re.compile(
    r"\b(?:pregnan\w*|maternity|miscarriage|ivf|disabilit\w+|disabled|wheelchair|diagnos\w+|cancer|chemotherapy|tumou?r|surgery|hospitali[sz]ed"
    r"|depress\w+|anxiety\s+disorder|bipolar|autis\w+|adhd|dyslexi\w+|epilep\w+|diabet\w+|hiv|mental\s+health|psychiatr\w+|rehab\w*"
    r"|medical\s+(?:condition|leave|history|treatment)|my\s+(?:health|illness|therapy|medication)"
    r"|my\s+(?:religion|faith|caste|ethnicity|race|sexual\s+orientation|gender\s+identity)|i\s+am\s+(?:gay|lesbian|bisexual|transgender|muslim|hindu|christian|sikh|jewish|buddhist|dalit)"
    r"|criminal\s+record|convict\w+|on\s+bail|bankrupt\w*|my\s+(?:divorce|immigration\s+status|visa\s+status|asylum)|trade\s+union\s+member\w*|political\s+(?:party|affiliation))\b", re.I)


def contains_sensitive(text: str) -> bool:
    """Health, belief, orientation, criminal or similar personal disclosures: such text is never sent to a hosted model."""
    return bool(SENSITIVE_RE.search(text or ""))


def residual_identifiers(redacted: str) -> list[str]:
    """Kinds of direct identifier still present in text that has been through redaction. Any hit means the
    redaction cannot be trusted for this text, and the caller must not send it to a hosted model."""
    checks = (("email", EMAIL_RE), ("phone", PHONE_RE), ("number", LONG_DIGITS_RE), ("id", ID_RE))
    return [kind for kind, pattern in checks if pattern.search(redacted or "")]


class Pseudonyms:
    """Stand-ins for names within one model call. The model sees ``[name_1]``; its answer is mapped back here,
    on this machine, so a quoted sentence still matches the original text."""

    def __init__(self) -> None:
        self.originals: dict[str, str] = {}

    def tag(self, original: str) -> str:
        for tag, known in self.originals.items():
            if known.lower() == original.lower():
                return tag
        tag = f"[name_{len(self.originals) + 1}]"
        self.originals[tag] = original
        return tag

    def restore(self, text: str) -> str:
        for tag, original in self.originals.items():
            text = text.replace(tag, original)
        return text


def redact_for_hosted_model(value: str, names: tuple[str, ...] = (), pseudonyms: Pseudonyms | None = None,
                            known_words: frozenset[str] = frozenset()) -> str:
    """Minimise personal data before text is sent to a model outside this machine.

    Removed: e-mail addresses, links, phone numbers, identity numbers, dates of birth and ages, postal addresses
    and codes. Names are replaced: the known names (the candidate, the participants) wherever they occur; names
    after a greeting, sign-off, self-introduction, title or a word that introduces a person; and any two
    capitalised words in a row. ``known_words`` are lower-case words of the same request: a capitalised word
    that also occurs in lower case there is vocabulary, not a name.
    Limit: a single unknown first name with nothing around it that marks a person can still pass.
    """
    name = pseudonyms.tag if pseudonyms else (lambda original: "[name]")
    clean = EMAIL_RE.sub("[email]", value or "")
    clean = URL_RE.sub("[link]", clean)
    clean = ADDRESS_RE.sub("[address]", clean)
    clean = BIRTH_RE.sub("[date of birth or age]", clean)
    clean = ID_RE.sub("[id]", clean)
    clean = PHONE_RE.sub("[phone]", clean)
    clean = LONG_DIGITS_RE.sub("[number]", clean)
    clean = POSTCODE_RE.sub("[postcode]", clean)
    parts = {part for full in names for part in [full, *full.split()] if len(part.strip()) >= 3}
    for part in sorted(parts, key=len, reverse=True):
        clean = re.sub(rf"(?<!\w){re.escape(part.strip())}(?!\w)", lambda m: name(m.group(0)), clean, flags=re.I)
    for pattern in (SIGN_OFF_RE, GREETING_RE):
        clean = pattern.sub(lambda m: m.group(1) + name(m.group(0)[len(m.group(1)):]), clean)
    # Self-introductions: only when a capitalised name follows ("I am Asha Rao", not "I am happy").
    clean = INTRO_RE.sub(lambda m: m.group(1) + name(m.group(0)[len(m.group(1)):]) if m.group(0)[len(m.group(1))].isupper() else m.group(0), clean)

    skills = _skill_words()

    def vocabulary(word: str) -> bool:
        return word.lower() in NOT_NAMES or word.lower() in known_words or word.lower() in skills or word.isupper()

    def person(m: re.Match) -> str:
        words = m.group(2).split()
        while words and vocabulary(words[-1]):
            words.pop()
        if not words or vocabulary(words[0]):
            return m.group(0)
        kept = " ".join(words)
        return m.group(1) + name(kept) + m.group(2)[len(kept):]

    clean = TITLE_NAME_RE.sub(lambda m: m.group(1) + name(m.group(2)), clean)
    clean = PERSON_CUE_RE.sub(person, clean)
    clean = NAME_PAIR_RE.sub(lambda m: m.group(0) if any(vocabulary(w) for w in m.group(1).split()) else name(m.group(1)), clean)
    return LAST_LINE_NAME_RE.sub(lambda m: m.group(1) + name(m.group(0)[len(m.group(1)):].strip()), clean) if clean.count("\n") >= 1 else clean
