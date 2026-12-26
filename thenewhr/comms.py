"""Communication engine: idempotent transactional outbox, templates, inbound reply classification and HR notifications."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import llm
from .config import settings as app_settings
from .evaluation import evaluate_contains, guard_scan, record_evaluation
from .models import (
    Application,
    Campaign,
    Candidate,
    DeliveryAttempt,
    EmailMessage,
    EmailThread,
    Notification,
)
from .utils import dumps, loads, new_id, now_iso

TEMPLATES: dict[str, dict[str, str]] = {
    "acknowledgement": {
        "subject": "Application received · {job_title} at {company_name}",
        "body": (
            "Dear {candidate_name},\n\nThank you for applying for the {job_title} role at {company_name}. "
            "Your application reference is {reference}. We will contact you about the next step.\n\n"
            "You can track your application status in the candidate portal.\n\nRegards,\n{recruiter_name}\n{company_name}"
        ),
    },
    "assessment_invitation": {
        "subject": "Assessment invitation · {job_title} at {company_name}",
        "body": (
            "Dear {candidate_name},\n\nYou are invited to the next assessment stage for the {job_title} role "
            "at {company_name}.\n\n{session_summary}\n\n"
            "Sign in to the candidate portal with your email {candidate_email} and application reference {reference}. "
            "If you need an adjustment or accommodation, reply to this message.\n\nRegards,\n{recruiter_name}"
        ),
    },
    "examination_reminder": {
        "subject": "Reminder · {job_title} assessment at {company_name}",
        "body": (
            "Dear {candidate_name},\n\nThis is a reminder that your {job_title} assessment for {company_name} "
            "is available. {session_summary}\n\nRegards,\n{recruiter_name}"
        ),
    },
    "gd_invitation": {
        "subject": "Group discussion invitation · {job_title} at {company_name}",
        "body": (
            "Dear {candidate_name},\n\nYour group discussion for the {job_title} role is scheduled at {gd_time} UTC. "
            "Open the candidate portal and join the discussion room for group {gd_group}. "
            "The session runs for {gd_duration} minutes and is text-based in this demonstration.\n\nRegards,\n{recruiter_name}"
        ),
    },
    "selection": {
        "subject": "Next step · {job_title} at {company_name}",
        "body": (
            "Dear {candidate_name},\n\nAfter human review of the assessment evidence, we are pleased to move forward "
            "with your application for the {job_title} role at {company_name}. "
            "Your application reference is {reference}. Our team will contact you about the offer and joining details.\n\n"
            "Regards,\n{recruiter_name}\n{company_name}"
        ),
    },
    "application_closed": {
        "subject": "Your application · {job_title} at {company_name}",
        "body": (
            "Dear {candidate_name},\n\nThank you for your interest in the {job_title} role at {company_name}. "
            "After careful review of the assessment evidence, we will not proceed with your application at this time. "
            "We appreciate the time you gave to the process.\n\nRegards,\n{recruiter_name}\n{company_name}"
        ),
    },
    "offer_followup": {
        "subject": "Offer follow-up · {job_title} at {company_name}",
        "body": (
            "Dear {candidate_name},\n\nWe are following up on our communication about the {job_title} role at "
            "{company_name}. Please tell us if you have any questions about the next step.\n\nRegards,\n{recruiter_name}"
        ),
    },
    "joining_info": {
        "subject": "Joining information · {job_title} at {company_name}",
        "body": (
            "Dear {candidate_name},\n\nPlease share your preferred joining date for the {job_title} role at "
            "{company_name}. Reply to this message and our team will confirm the details.\n\nRegards,\n{recruiter_name}"
        ),
    },
}

PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def render_template(kind: str, ctx: dict) -> tuple[str, str]:
    template = TEMPLATES.get(kind)
    if not template:
        raise ValueError("Unknown email template.")
    subject = PLACEHOLDER_RE.sub(lambda m: str(ctx.get(m.group(1), "")), template["subject"])
    body = PLACEHOLDER_RE.sub(lambda m: str(ctx.get(m.group(1), "")), template["body"])
    unresolved = PLACEHOLDER_RE.findall(subject + body)
    if unresolved:
        raise ValueError("Missing campaign details for email: " + ", ".join(sorted(set(unresolved))))
    if not ctx.get("candidate_name") or not ctx.get("job_title"):
        raise ValueError("Candidate name and job title are required.")
    return subject.strip(), body.strip()


def deliver(message: EmailMessage) -> tuple[str, str, str, str]:
    """Attempt delivery through the configured provider chain.

    Without real provider credentials, the message is stored in the labelled local
    simulated outbox. Provider failures are recorded and the next configured
    provider is tried; there is no silent fallback from a failed real provider to
    simulated delivery.
    """
    from . import email_providers

    result = email_providers.deliver_with_providers(message)
    return result.status, result.provider, result.provider_id, result.error


def app_settings_smtp_host() -> str:
    import os

    return os.getenv("SMTP_HOST", "")


def app_settings_smtp_port() -> str:
    import os

    return os.getenv("SMTP_PORT", "465")


def app_settings_smtp_user() -> str:
    import os

    return os.getenv("SMTP_USER", "recruiter@thenewhr.local")


def app_settings_smtp_password() -> str:
    import os

    return os.getenv("SMTP_PASSWORD", "")


def get_or_create_thread(db: Session, *, org_id: str, campaign_id: str, application_id: str,
                         candidate_id: str, subject: str) -> EmailThread:
    thread = db.scalar(
        select(EmailThread).where(EmailThread.application_id == application_id).order_by(EmailThread.created_at.desc())
    )
    if thread:
        return thread
    thread = EmailThread(
        id=new_id("thr_"),
        org_id=org_id,
        campaign_id=campaign_id,
        application_id=application_id,
        candidate_id=candidate_id,
        subject=subject[:280],
        created_at=now_iso(),
    )
    db.add(thread)
    db.flush()
    return thread


def enqueue_email(
    db: Session,
    *,
    org_id: str,
    campaign: Campaign,
    application: Application,
    candidate: Candidate,
    kind: str,
    subject: str,
    body: str,
    idempotency_key: str,
    attempt_delivery: bool = True,
) -> tuple[EmailMessage, bool]:
    """Idempotent outbound email. Returns (message, created_new)."""
    existing = db.scalar(select(EmailMessage).where(EmailMessage.idempotency_key == idempotency_key))
    if existing:
        return existing, False
    thread = get_or_create_thread(
        db,
        org_id=org_id,
        campaign_id=campaign.id,
        application_id=application.id,
        candidate_id=candidate.id,
        subject=subject,
    )
    message = EmailMessage(
        id=new_id("msg_"),
        org_id=org_id,
        thread_id=thread.id,
        campaign_id=campaign.id,
        application_id=application.id,
        direction="outbound",
        kind=kind,
        to_email=candidate.email,
        from_email=app_settings_smtp_user(),
        subject=subject[:280],
        body=body,
        status="queued",
        provider="simulated" if not app_settings.smtp_enabled else "smtp",
        idempotency_key=idempotency_key,
        created_at=now_iso(),
    )
    db.add(message)
    db.flush()
    if attempt_delivery:
        process_outbound(db, message)
    return message, True


def process_outbound(db: Session, message: EmailMessage, max_attempts: int = 3) -> EmailMessage:
    if message.status in {"delivered", "delivered_simulated"}:
        return message
    attempts = db.scalars(
        select(DeliveryAttempt).where(DeliveryAttempt.message_id == message.id)
    ).all()
    attempt_no = len(attempts) + 1
    if attempt_no > max_attempts:
        return message
    status, provider, provider_id, error = deliver(message)
    db.add(
        DeliveryAttempt(
            id=new_id("att_"),
            message_id=message.id,
            attempt_no=attempt_no,
            status=status,
            error=error,
            created_at=now_iso(),
        )
    )
    message.status = status
    message.provider = provider
    message.provider_message_id = provider_id
    message.error = error
    if status.startswith("delivered"):
        message.sent_at = now_iso()
    return message


def build_context(campaign: Campaign, candidate: Candidate, application: Application, extra: dict | None = None) -> dict:
    config = loads(campaign.config, {}) or {}
    recruiter = config.get("recruiter", {}) if isinstance(config, dict) else {}
    ctx = {
        "candidate_name": candidate.name,
        "candidate_email": candidate.email,
        "job_title": campaign.job_title,
        "company_name": campaign.company_name or "TheNewHR Demo Company",
        "recruiter_name": recruiter.get("name", "Recruitment Team"),
        "reference": application.reference,
    }
    ctx.update(extra or {})
    return ctx


# ---------------------------------------------------------------------------
# Reply classification
# ---------------------------------------------------------------------------

CATEGORY_RULES: list[tuple[str, list[str]]] = [
    ("offer_decline", [r"\bnot\s+(?:accept|taking|interested|proceeding)", r"\bdeclin\w*", r"\bturn(?:ing)?\s+down\b", r"\bno,?\s+thank", r"\bother\s+offer\b", r"\bwon't\s+be\s+able\s+to\s+join"]),
    ("offer_acceptance", [r"\baccept(?:ed|ing)?\s+(?:the\s+)?(?:offer|role|position)\b", r"\b(?:i\s+)?(?:gladly|happily)\s+accept\b", r"\byes,?\s+i\s+(?:accept|would\s+like\s+to\s+join)\b", r"\blook(?:ing)?\s+forward\s+to\s+joining\b", r"\bconfirm(?:ing)?\s+(?:my\s+)?acceptance\b"]),
    ("reschedule_request", [r"\breschedul", r"\banother\s+(?:time|slot|date)\b", r"\bchange\s+(?:the\s+)?(?:time|date|slot)\b", r"\bconflict\b", r"\bcan(?:'t|not)\s+(?:attend|make\s+it)\b", r"\bmove\s+(?:(?:the|my|our|this)\s+)?(?:\w+\s+)?(?:interview|assessment|meeting|test|discussion|round|slot)\b", r"\b(?:moved|shifted|postpone\w*)\b", r"\b(?:later|another|different|alternative)\s+(?:day|date|time|slot)\b", r"\binstead\b", r"\b(?:morning|afternoon|evening)\s+(?:slot|batch)\b"]),
    ("joining_date_query", [r"\bjoining\s+date\b", r"\bwhen\s+(?:do|can|should|would)\s+i\s+(?:have\s+to\s+|need\s+to\s+)?(?:start|join)\b", r"\bstart\s+date\b", r"\bjoin\b.{0,30}\blater\b", r"\bjoin(?:ing)?\s+on\b", r"\bnotice\s+period\b"]),
    ("compensation_query", [r"\bsalary\b", r"\bcompensation\b", r"\bctc\b", r"\bpay\s+range\b", r"\bstipend\b", r"\bbenefits\b", r"\bpay\b", r"\bbonus(?:es)?\b", r"\bstock\s+options?\b", r"\blpa\b", r"\blakhs?\b", r"\bprovident\s+fund\b", r"\bvariable\s+(?:pay|component)\b", r"\ballowances?\b", r"\bremuneration\b", r"\btake[\s-]home\b", r"\bpackage\b"]),
    ("document_submission", [r"\battach(?:ed|ing|ments?)\b", r"\bsubmitting\s+my\b", r"\b(?:experience|relieving)\s+letter\b", r"\baddress\s+proof\b", r"\bplease\s+find\b", r"\btranscript\b", r"\bdegree\s+certificate\b", r"\bid\s+proof\b", r"\bdocument(?:s)?\s+(?:attached|enclosed)\b"]),
    ("clarification_request", [r"\bclarif", r"\b(?:can|could)\s+you\s+(?:explain|tell|confirm)\b", r"\bwho\s+(?:should|do)\s+i\s+contact\b", r"\bquestion\s+about\b", r"\bwhat\s+(?:does|is)\s+the\s+(?:role|process|next\s+step)\b", r"\bmore\s+(?:details|information)\b", r"\b(?:does|do|is|are|will)\s+(?:the|this|it)\b[^.!?\n]*\?"]),
]

AMBIGUOUS_RE = re.compile(r"\b(maybe|perhaps|not\s+sure|unsure|i\s+think|possibly|might\s+be)\b", re.I)


QUOTED_HEADER_RE = re.compile(
    r"^(?:on\s.+\swrote:|le\s.+\sa\s+écrit\s*:|am\s.+\sschrieb.*:|el\s.+\sescribió\s*:|.+\sने\s+लिखा\s*:"
    r"|-{2,}\s*(?:original|forwarded)\s+message\s*-{2,}|-{2,}\s*(?:ursprüngliche\s+nachricht|message\s+d'origine|mensaje\s+original)\s*-{2,}"
    r"|(?:from|von|de)\s*:\s.+|sent:\s.+|_{5,}|-{5,})\s*$", re.I)
SIGNATURE_RE = re.compile(r"^(?:sent\s+from\s+my\s+\w+|get\s+outlook\s+for\s+\w+)\b", re.I)


def strip_quoted(text: str) -> str:
    """Keep only what the candidate wrote: drop '>' lines, device signatures and everything below a quoted-mail header."""
    kept = []
    lines = (text or "").splitlines()
    for i, line in enumerate(lines):
        following = lines[i + 1].strip() if i + 1 < len(lines) else ""
        # Mail clients wrap "On <date>, <name> <address> wrote:" over two lines.
        if QUOTED_HEADER_RE.match(line.strip()) or (re.match(r"on\s", line.strip(), re.I) and QUOTED_HEADER_RE.match(f"{line.strip()} {following}")):
            break
        if not line.lstrip().startswith(">") and not SIGNATURE_RE.match(line.strip()):
            kept.append(line)
    return "\n".join(kept).strip()


_NEG = r"(?:not|never|cannot|can't|cant|won't|wont|don't|dont|do\s+not|unable\s+to|no\s+longer|haven't|have\s+not|no\s+way|wouldn't|couldn't)"
NEGATED_ACCEPT_RE = re.compile(rf"\b{_NEG}\b(?:\s+\w+){{0,4}}?\s+(?:accept\w*|take\s+up|join(?:ing)?)\b", re.I)
NEGATED_DECLINE_RE = re.compile(rf"\b{_NEG}\b(?:\s+\w+){{0,3}}?\s+(?:declin\w*|say(?:ing)?\s+no|refus\w*|reject\w*|withdraw\w*|turn\w*\s+(?:it\s+|this\s+)?down|pass\w*\s+on)\b", re.I)
# Any of these beside an acceptance means the rules do not confirm it on their own.
NEGATIVE_WORD_RE = re.compile(r"\b(?:no|not|never|neither|nor|another|other|elsewhere|instead|except)\b|n't\b", re.I)
# The decision rules are English. They confirm nothing in a message that is mostly another language.
_ENGLISH = set("""i the a an to of and is am are my your you for this that it in on at be will would can not have has with me we
please thank thanks as from after but so do does did was were been by or if no yes dear hi hello regards am our us there here
been being had what when which who how all any some very just also about up out than then them they their""".split())


def _english(text: str) -> bool:
    words = re.findall(r"[^\W\d_]+", text.lower())
    # Too few words to tell ("Accepted"): plain letters are taken as English; the bare-reply rule deals with those.
    return bool(words) and all(w.isascii() for w in words) and (len(words) < 5 or sum(w in _ENGLISH for w in words) >= 0.25 * len(words))
# "accepting the offer is not possible": the negation follows the verb.
ACCEPT_IMPOSSIBLE_RE = re.compile(r"\baccept\w*(?:[\s,]+\w+){0,4}?[\s,]+(?:is|was|will|would|won't|isn't|wouldn't)[\s,]*(?:\w+[\s,]+)?"
                                  r"(?:not\s+(?:be\s+)?possible|n't\s+(?:be\s+)?possible|(?:be\s+)?impossible)\b", re.I)
# A polite lead-in before a firm answer ("Thank you, but I must decline") is not hesitation.
COURTESY_RE = re.compile(
    r"\b(?:thank(?:s|\s+you)|many\s+thanks|sorry|apologies|i\s+(?:really\s+|truly\s+)?appreciate|i\s+am\s+grateful|i'm\s+grateful|grateful"
    r"|unfortunately|regrettably|sadly|with\s+regret)[^.!?\n]{0,60}?,?\s+(?:but|however|though)\b,?", re.I)
# Conditions and indecision: with these in the message no reading, by rules or by a model, is a firm decision.
HARD_HEDGE_RE = re.compile(
    r"\b(?:if|provided|as\s+long\s+as|so\s+long\s+as|assuming|otherwise|in\s+case|subject\s+to|on\s+(?:the\s+)?condition|unless|depends?|depending|contingent|pending|once\s+i"
    r"|maybe|perhaps|not\s+sure|unsure|i\s+think|possibly|might|probably|undecided|not\s+decided|haven't\s+decided"
    r"|need\s+(?:more\s+|some\s+)?time|think\s+(?:about|it\s+over)|second\s+thoughts?|or\s+not|torn|first\s+see|not\s+yet|for\s+now)\b", re.I)
CONDITION_RE = re.compile(r"\b(?:subject\s+to|provided|on\s+(?:the\s+)?condition|as\s+long\s+as|contingent|only\s+if)\b", re.I)
OFFER_CUE_RE = re.compile(r"\b(?:yes|offer|accept\w*|join(?:ing)?|agree\w*|go\s+ahead|sign(?:ing)?|on\s+board|declin\w*|withdraw\w*)\b", re.I)
ACCEPT_RE = re.compile(
    # "accepted another offer" or "accepted a position elsewhere" is not an acceptance of this one.
    r"\baccept(?:ed|ing|ance)?\b(?!\s+(?:another|a\s+different|an?\s+(?:offer|position|role|job)\s+(?:elsewhere|from|at|with)))|\blook(?:ing)?\s+forward\s+to\s+joining\b|\byes,?\s+i\s+would\s+like\s+to\s+join\b", re.I)
DECLINE_RE = re.compile(
    r"\bdeclin\w*|\bturn(?:ing)?\s+down\b|\bno,?\s+thank|\bpass\s+on\s+this\b|\brefus\w*|\breject\w*"
    r"|\bsay\s+no\b|\bnot\s+(?:be\s+)?(?:interested|proceeding|joining)\b|\b(?:another|other)\s+offer\b", re.I)
WITHDRAW_RE = re.compile(
    r"\bwithdraw\w*|\bno\s+longer\s+(?:wish|want)\s+to\s+be\s+considered\b|\bcancel\s+my\s+(?:application|candidature)\b"
    r"|\bpull(?:ing)?\s+out\b|\btake\s+me\s+out\s+of\b|\bremove\s+me\s+from\b", re.I)
# A decision next to any of these is not a decision yet: a person has to read it.
HEDGE_RE = re.compile(
    r"\b(?:if|once|until|should\s+(?:the|you|they|we|it|my|this)|haven't\s+made\s+up|not\s+made\s+up|provided|as\s+long\s+as|so\s+long\s+as|assuming|otherwise|in\s+case|subject\s+to|on\s+(?:the\s+)?condition|unless|depends?|depending|but|however|although|though"
    r"|maybe|perhaps|not\s+sure|unsure|i\s+think|possibly|might|probably|undecided|not\s+decided|haven't\s+decided"
    r"|need\s+(?:more\s+|some\s+)?time|think\s+(?:about|it\s+over)|actually|wait|second\s+thoughts?|or\s+not|torn|first\s+see)\b", re.I)


# The decision words above are English. A negation in another language next to one of them ("offer accept nahi
# kar sakta") reverses it, so the rules do not confirm anything in such a message.
# shortcut: a word list for Hindi, Tamil, Spanish, French and German; other languages need a language check.
FOREIGN_NEGATION_RE = re.compile(
    r"(?<!\w)(?:nahi|nahin|nahee|nhi|mat|na\s+hai|illai|illa|vendam|no\s+puedo|no\s+voy|tampoco|nicht|kein\w*|leider|ne\s+\w+\s+pas|n'\w+\s+pas|agar|warna|wenn|falls|sofern|siempre\s+que|[àa]\s+condition|pourvu|என்றால்|यदि|अगर"
    r"|malheureusement|नहीं|नही|मत|இல்லை|வேண்டாம்)(?!\w)", re.I)
FOREIGN_CONDITION_RE = re.compile(r"(?<!\w)(?:agar|warna|wenn|falls|sofern|siempre\s+que|[àa]\s+condition|pourvu|என்றால்|यदि|अगर)(?!\w)", re.I)
# "I would sign if ...", "if the bonus were fixed I'd say yes": a yes that depends on something.
CONDITIONAL_YES_RE = re.compile(
    r"\b(?:say\s+yes|accept|join|sign|i'?m\s+in)\b[^.?!\n]*\b(?:if|once|until|when|after|as\s+soon\s+as)\b(?![^.!\n]*\?)"
    r"|\b(?:if|once|until|when|after|as\s+soon\s+as)\b[^.?!\n]*\b(?:say\s+yes|i\s*(?:will|would|can|'ll|'d)\s+(?:accept|join|sign)|i'?m\s+in)\b", re.I)
# Someone who declines and also asks for the contract or a start date has said two things.
PROCEED_CUE_RE = re.compile(r"\b(?:sign(?:ing)?|contract|start(?:ing)?\s+date|joining\s+date|onboarding|look(?:ing)?\s+forward)\b", re.I)


DECISION_OBJECT_RE = re.compile(r"\b(?:offer\w*|position|role|job|post|opening|accept\w*|declin\w*|withdraw\w*|join\w*|application|candidature"
                                r"|candidacy|process|contract|employment|opportunity|consider\w*|list|interview\w*|rounds?)\b", re.I)


def _classify_by_rules(subject: str, body: str) -> dict:
    return _rules(subject, body)[0]


def _rules(subject: str, body: str, context: str = "") -> tuple[dict, dict]:
    """Decisions first, with negation, conditions and conflicts; then routine categories.

    Also returns what the rules saw (decision words, conditions), which bounds what a model may conclude later.
    """
    text = strip_quoted(f"{subject or ''}\n{body or ''}")
    evidence: list[str] = []
    category, confidence, ambiguous = "other", 0.35, False
    def outside(pattern: re.Pattern, spans: list) -> re.Match | None:
        return next((m for m in pattern.finditer(text) if not any(a <= m.start() < b for a, b in spans)), None)

    negated_accepts = [m for p in (NEGATED_ACCEPT_RE, ACCEPT_IMPOSSIBLE_RE) for m in p.finditer(text)]
    negated_declines = list(NEGATED_DECLINE_RE.finditer(text))
    negated_accept = negated_accepts[0] if negated_accepts else None
    # A decision word counts only where it is not itself negated: "no reason not to accept, so yes, I accept" has both.
    accept = outside(ACCEPT_RE, [m.span() for m in negated_accepts])
    decline = outside(DECLINE_RE, [m.span() for m in negated_declines]) or negated_accept
    withdraw = outside(WITHDRAW_RE, [m.span() for m in negated_declines])
    # "I am not withdrawing" reassures; "I am not declining" is close to a yes. Only the second is a decision signal.
    negated_decline = next((m for m in negated_declines if "withdraw" not in m.group(0).lower()), None)
    if withdraw and decline and not accept:
        decline = None  # "I withdraw, I won't be taking it up" says one thing twice: the candidate is out
    decisions = [(name, m) for name, m in (("offer_acceptance", accept), ("offer_decline", decline), ("withdrawal", withdraw)) if m]
    words = re.findall(r"\w+", strip_quoted(body or ""))
    # "Accepted." or "No, thank you." does not say what it answers, and a subject line is not enough to go on:
    # a short reply is a decision only when it names its object or the message it answers is known to be an offer.
    bare = bool(decisions) and len(words) <= 8 and context not in {"offer", "offer_letter"} and not re.search(
        r"\b(?:offer\w*|position|role|job|post|opening|application|candidature|candidacy|process|contract|employment|opportunity)\b",
        strip_quoted(body or ""), re.I)
    mixed = bool(decisions) and bool(FOREIGN_NEGATION_RE.search(text) or (not accept and PROCEED_CUE_RE.search(text)))
    foreign = bool(decisions) and not _english(strip_quoted(body or "") or text)
    # An acceptance with a negative word anywhere in the message: the rules do not confirm it. Two models may say
    # which way it goes (acceptance or decline), and it stays with HR either way.
    doubtful_yes = [n for n, _ in decisions] == ["offer_acceptance"] and bool(NEGATIVE_WORD_RE.search(text))
    # A decision followed by a question ("I withdraw. When is my interview?") is not settled: the rules confirm nothing.
    asks = bool(decisions) and "?" in strip_quoted(body or "")
    hedge = HEDGE_RE.search(COURTESY_RE.sub(" ", text))
    hard = HARD_HEDGE_RE.search(text)
    routine = [name for name, patterns in CATEGORY_RULES if name not in {"offer_acceptance", "offer_decline"}
               and any(re.search(p, text, re.I) for p in patterns)]
    signals = {"decisions": [name for name, _ in decisions] + (["offer_acceptance"] if negated_decline else []),
               "condition_or_indecision": bool(hard), "routine": routine,
               "may_settle": ["offer_acceptance", "offer_decline"] if doubtful_yes else None}
    conditional_yes = not decisions and ((CONDITION_RE.search(text) and OFFER_CUE_RE.search(text)) or CONDITIONAL_YES_RE.search(text))
    if bare or mixed:
        signals["condition_or_indecision"] = True  # no model may settle these either
    if foreign and not FOREIGN_CONDITION_RE.search(text):
        # Not English: the rules decide nothing. A model reads the message; a decision it finds stays with HR.
        decisions, signals["decisions"], signals["routine"], signals["condition_or_indecision"] = [], [], [], bool(hard)
    elif negated_decline or len(decisions) > 1 or (decisions and hedge) or conditional_yes or bare or mixed or doubtful_yes or asks:
        # "not declining", accept-and-decline, "I accept if ...", "yes, subject to ...": never a confirmed decision.
        category, confidence, ambiguous = "ambiguous", 0.4, True
        evidence = [m.group(0) for _, m in decisions][:3] + ([hedge.group(0)] if hedge else [])
    elif decisions:
        category, match = decisions[0]
        evidence, confidence = [match.group(0)], 0.86
    else:
        matches = []
        for name, patterns in CATEGORY_RULES:
            if name in {"offer_acceptance", "offer_decline"}:
                continue
            found = [m.group(0) for m in (re.search(p, text, re.I) for p in patterns) if m]
            if found:
                matches.append((name, found))
        if matches:
            category = matches[0][0]
            evidence = [e for _, found in matches for e in found][:5]
            confidence = 0.62 if len(matches) > 1 else (0.86 if len(evidence) > 1 else 0.74)
        elif hedge and OFFER_CUE_RE.search(text):
            confidence = 0.2  # undecided about the offer and nothing else to go on
    validation = [evaluate_contains(text, quote) for quote in evidence[:3]]
    return {
        "category": category,
        "confidence": round(confidence, 2),
        "ambiguous": ambiguous or confidence < 0.55,
        "evidence": evidence,
        "summary": summarise_reply(strip_quoted(body or "")),
        "validation": validation,
        "validated": all(v["passed"] for v in validation) if validation else False,
    }, signals


CONSEQUENTIAL_CATEGORIES = {"offer_acceptance", "offer_decline", "withdrawal"}
MODEL_CATEGORY_HELP = {
    "offer_acceptance": "the candidate accepts the job offer",
    "offer_decline": "the candidate declines or refuses the job offer",
    "withdrawal": "the candidate withdraws their application from the hiring process",
    "reschedule_request": "the candidate asks to move a test, discussion or interview to another time",
    "joining_date_query": "the candidate asks about, or proposes, a joining or start date",
    "compensation_query": "the candidate asks about salary, pay, bonus or benefits",
    "document_submission": "the candidate sends or attaches documents",
    "clarification_request": "the candidate asks a question about the process, the role or the assessments",
    "other": "none of the above, or unclear",
}
MODEL_CATEGORIES = list(MODEL_CATEGORY_HELP)


REPLY_CONTEXTS = {"offer": "a job offer", "offer_letter": "a job offer", "interview_invitation": "an interview invitation",
                  "interview_reschedule": "a changed interview time", "assessment_invitation": "an assessment invitation",
                  "gd_invitation": "a group discussion invitation", "acknowledgement": "an acknowledgement of the application"}


def classify_reply(subject: str, body: str, use_llm: bool | None = None, context: str = "") -> dict:
    """Rules first; when they cannot place a reply, a configured model reads it.

    The model must return an allowed category and a verbatim quote from the message. An acceptance, decline or
    withdrawal is confirmed only when the rules and two models all read it; every other reading of one stays
    flagged for HR. Nothing here acts on a reply: HR is notified and decides.
    ``context`` is the kind of message being answered (an allowlisted label, never its text).
    """
    rule_result, signals = _rules(subject, body, context)
    result = {**rule_result, "source": "rules"}
    guard = guard_scan(strip_quoted(f"{subject or ''}\n{body or ''}"))
    if not guard["passed"]:  # text that tries to steer an agent is read by a person, whatever it claims
        return {**result, "category": "ambiguous", "ambiguous": True,
                "model": {"rejected": "Future AGI guard: " + ", ".join(guard["blocked_by"])}}
    if use_llm is None:
        use_llm = any(name not in {"deterministic", ""} for name in app_settings.llm_chain)
    text = strip_quoted(f"{subject or ''}\n{body or ''}")
    words = re.findall(r"\w+", strip_quoted(body or ""))
    if use_llm and result["category"] == "ambiguous" and len(set(signals["decisions"])) == 1 and not signals["condition_or_indecision"]:
        # The rules saw one decision next to "but" or "however", and no condition or doubt. Two models may confirm
        # that decision; HR still confirms it. Two different decisions in one message always stay unclear.
        return _resolve_hedged(text, result, signals["may_settle"] or signals["decisions"])
    if result["category"] in CONSEQUENTIAL_CATEGORIES and not result["ambiguous"]:
        # Word rules cannot foresee every way of attaching a condition or taking a decision back, so on their own
        # they never confirm one. The decision is confirmed only when two models, asked separately, read the same
        # decision; if they do not, the reply is unclear; if no model answers, it is shown to HR as unconfirmed.
        flagged = {**result, "ambiguous": True, "unconfirmed": "read by rules only"}
        if not use_llm:
            return flagged
        checked = _resolve_hedged(text, flagged, [result["category"]])
        if checked.get("source") == "rules+llm":
            return {**checked, "ambiguous": False, "confidence": 0.9, "unconfirmed": ""}
        return {**checked, "category": "ambiguous", "unconfirmed": "the models did not confirm it"} if "model" in checked else flagged
    several = len(signals["routine"]) > 1 and result["category"] in signals["routine"]  # e.g. start date and reschedule both match
    # Abstain without asking a model when the rules already saw hesitation, or there is nothing to read.
    # A reply of a few words ("I agree. Thanks.") says nothing a model could add to, unless it is known to answer an offer.
    if not use_llm or not (result["category"] == "other" or several) or result["confidence"] <= 0.2 \
            or len(strip_quoted(body or "")) < 12 or (len(words) <= 4 and context not in {"offer", "offer_letter"}):
        return result
    replying_to = REPLY_CONTEXTS.get(context, "")
    try:
        raw, response = llm.chat_json(
            [{"role": "system", "content": "You classify a job candidate's email reply. The message may be in any language. JSON only."},
             {"role": "user", "content": (
                 "Categories:\n" + "\n".join(f"- {name}: {meaning}" for name, meaning in MODEL_CATEGORY_HELP.items()) +
                 "\nAnswer other if the candidate sets a condition, is undecided, says conflicting things, only "
                 "sends thanks or greetings, or agrees or confirms without saying what (unless 'In reply to' tells you)."
                 + (f"\nIn reply to: {replying_to}" if replying_to else "") + "\nMessage:\n" + text[:1500] +
                 '\nReturn {"category": "...", "quote": "exact words copied from the message"}')}],
            required=["category", "quote"], purpose="reply_classification", max_tokens=120,
        )
    except Exception:  # no provider answered: the rule result stands
        return result
    category, quote = str(raw.get("category")), str(raw.get("quote") or "").strip()
    check = evaluate_contains(text, quote) if quote else {"passed": False}
    model = {"provider": response.provider, "model": response.model}
    if several and category not in signals["routine"]:
        return {**result, "model": {**model, "rejected": f"category={category!r} is not one the rules found"}}
    if category in CONSEQUENTIAL_CATEGORIES and signals["condition_or_indecision"]:
        return {**result, "ambiguous": True, "model": {**model, "rejected": "the message sets a condition or is undecided"}}
    body_text = strip_quoted(body or "")
    if category in CONSEQUENTIAL_CATEGORIES and context not in {"offer", "offer_letter"} and len(words) <= 8 \
            and _english(body_text) and not DECISION_OBJECT_RE.search(body_text):
        # "Sure, fine by me." under an offer subject: the body does not say what is agreed to.
        return {**result, "ambiguous": True, "model": {**model, "rejected": "the message does not say what is decided"}}
    if category not in MODEL_CATEGORY_HELP or category == "other" or not check.get("passed"):
        return {**result, "model": {**model, "rejected": f"category={category!r}, quote verbatim={bool(check.get('passed'))}"}}
    if category in CONSEQUENTIAL_CATEGORIES and not _second_opinion(text, category):
        # Independent check disagreed: abstain rather than report a decision.
        return {**result, "ambiguous": True, "model": {**model, "rejected": f"second opinion did not confirm {category}"}}
    return {
        **result, "category": category, "evidence": [quote], "validation": [check], "validated": True,
        "confidence": 0.6, "source": "llm", "ambiguous": category in CONSEQUENTIAL_CATEGORIES, "model": model,
    }


def _resolve_hedged(text: str, result: dict, allowed: list[str]) -> dict:
    try:
        raw, response = llm.chat_json(
            [{"role": "system", "content": "You read a job candidate's email reply. The message may be in any language. JSON only."},
             {"role": "user", "content": (
                 "Decisions:\n" + "\n".join(f"- {name}: {MODEL_CATEGORY_HELP[name]}" for name in sorted(CONSEQUENTIAL_CATEGORIES)) +
                 "\n- none: no decision, or a decision that is conditional, hesitant or contradicted elsewhere in the message"
                 "\nA polite opening followed by 'but' is not hesitation. Message:\n" + text[:1500] +
                 '\nReturn {"decision": "...", "quote": "exact words copied from the message"}')}],
            required=["decision", "quote"], purpose="reply_classification", max_tokens=120,
        )
    except Exception:
        return result
    decision, quote = str(raw.get("decision")), str(raw.get("quote") or "").strip()
    check = evaluate_contains(text, quote) if quote else {"passed": False}
    model = {"provider": response.provider, "model": response.model}
    if decision not in allowed or not check.get("passed") or not _second_opinion(text, decision):
        return {**result, "model": {**model, "rejected": f"decision={decision!r} not confirmed: the reply stays unclear"}}
    return {**result, "category": decision, "evidence": [quote], "validation": [check], "validated": True,
            "confidence": 0.6, "source": "rules+llm", "ambiguous": True, "model": model}


def _second_opinion(text: str, category: str) -> bool:
    """A separate yes/no question about the same message. Any doubt, error or 'no' means not confirmed."""
    try:
        raw, _ = llm.chat_json(
            [{"role": "system", "content": "Answer strictly about what the message says. JSON only."},
             {"role": "user", "content": (
                 f"Message from a job candidate (any language):\n{text[:1500]}\n\nQuestion: does the candidate clearly and "
                 f"unconditionally state this: {MODEL_CATEGORY_HELP[category]}?\n"
                 'Return {"answer": "yes" or "no"}')}],
            required=["answer"], purpose="reply_second_opinion", max_tokens=20,
        )
        return str(raw.get("answer")).strip().lower() == "yes"
    except Exception:
        return False


def summarise_reply(body: str, limit: int = 240) -> str:
    clean = re.sub(r"\s+", " ", (body or "")).strip()
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3].rstrip() + "..."


CATEGORY_LABELS = {
    "offer_acceptance": "Offer acceptance",
    "offer_decline": "Offer decline",
    "clarification_request": "Request for clarification",
    "joining_date_query": "Joining date query",
    "compensation_query": "Compensation query",
    "reschedule_request": "Rescheduling request",
    "document_submission": "Document submission",
    "withdrawal": "Withdrawal",
    "ambiguous": "Ambiguous response",
    "other": "Other",
}

FOLLOW_UPS = {
    "offer_acceptance": "Review the acceptance and send joining information.",
    "offer_decline": "Acknowledge the decline and close the candidate record.",
    "clarification_request": "Answer the candidate's question.",
    "joining_date_query": "Confirm a joining date.",
    "compensation_query": "Route the compensation question to the authorised recruiter.",
    "reschedule_request": "Propose a new assessment or interview slot.",
    "document_submission": "Review the submitted documents.",
    "withdrawal": "Acknowledge the withdrawal and close the application.",
    "ambiguous": "Read the original message and ask the candidate to clarify.",
    "other": "Read the original message and decide the next step.",
}


def process_inbound_reply(
    db: Session,
    *,
    from_email: str,
    subject: str,
    body: str,
    in_reply_to: str = "",
    references: str = "",
    provider_message_id: str = "",
    received_for_campaign: str | None = None,
) -> dict:
    """Associate an inbound reply with an application, classify it and notify HR once."""
    from .security import audit

    sender = (from_email or "").strip().lower()
    parent = None
    if in_reply_to:
        parent = db.scalar(select(EmailMessage).where(EmailMessage.provider_message_id == in_reply_to))
        if parent is None:
            parent = db.scalar(select(EmailMessage).where(EmailMessage.id == in_reply_to))
    if parent is None and references:
        for ref in references.split():
            parent = db.scalar(select(EmailMessage).where(EmailMessage.provider_message_id == ref))
            if parent:
                break
    if parent is None and sender:
        candidates = db.scalars(
            select(Candidate).where(Candidate.email == sender)
        ).all()
        if candidates:
            apps = db.scalars(
                select(Application).where(Application.candidate_id.in_([c.id for c in candidates]))
            ).all()
            if received_for_campaign:
                apps = [a for a in apps if a.campaign_id == received_for_campaign]
            apps = sorted(apps, key=lambda a: a.created_at, reverse=True)
            if apps:
                app = apps[0]
                parent = db.scalar(
                    select(EmailMessage)
                    .where(EmailMessage.application_id == app.id, EmailMessage.direction == "outbound")
                    .order_by(EmailMessage.created_at.desc())
                )
    if parent is None:
        raise ValueError("The reply could not be associated with a known candidate and application.")
    if parent.provider_message_id == provider_message_id and provider_message_id:
        raise ValueError("Duplicate reply event.")
    application = db.get(Application, parent.application_id)
    candidate = db.get(Candidate, application.candidate_id)
    thread = db.get(EmailThread, parent.thread_id)

    dedupe = provider_message_id or f"reply:{new_id()}"
    existing = db.scalar(select(EmailMessage).where(EmailMessage.provider_message_id == dedupe, EmailMessage.direction == "inbound"))
    if existing:
        return {"message_id": existing.id, "duplicate": True}

    inbound = EmailMessage(
        id=new_id("msg_"),
        org_id=parent.org_id,
        thread_id=parent.thread_id,
        campaign_id=parent.campaign_id,
        application_id=parent.application_id,
        direction="inbound",
        kind="candidate_reply",
        to_email=parent.from_email,
        from_email=sender,
        subject=subject[:280],
        body=body[:20000],
        status="received",
        provider="simulated",
        provider_message_id=dedupe,
        in_reply_to=in_reply_to or parent.provider_message_id,
        references_header=references or parent.provider_message_id,
        idempotency_key=f"inbound:{dedupe}",
        created_at=now_iso(),
        sent_at=now_iso(),
    )
    db.add(inbound)
    db.flush()
    with llm.redacting_names(candidate.name if candidate else ""):  # the name never reaches a hosted model
        result = classify_reply(subject, body, context=parent.kind or "")
    application.status = "candidate_replied"
    application.updated_at = now_iso()

    notification = db.scalar(select(Notification).where(Notification.dedupe_key == f"reply:{inbound.id}"))
    if notification is None:
        notification = Notification(
            id=new_id("ntf_"),
            org_id=parent.org_id,
            campaign_id=parent.campaign_id,
            application_id=application.id,
            candidate_id=candidate.id,
            kind="reply",
            title=f"{CATEGORY_LABELS.get(result['category'], 'Candidate reply')} · {candidate.name}",
            body=result["summary"],
            payload=dumps(
                {
                    "category": result["category"],
                    "category_label": CATEGORY_LABELS.get(result["category"], "Other"),
                    "confidence": result["confidence"],
                    "ambiguous": result["ambiguous"],
                    "follow_up": FOLLOW_UPS.get(result["category"], ""),
                    "inbound_message_id": inbound.id,
                    "thread_id": thread.id if thread else "",
                    "application_id": application.id,
                    "candidate_id": candidate.id,
                    "original_message": body[:4000],
                    "from_email": sender,
                    "received_at": inbound.created_at,
                    "evidence": result["evidence"],
                }
            ),
            dedupe_key=f"reply:{inbound.id}",
            created_at=now_iso(),
        )
        db.add(notification)

    for check in result["validation"]:
        record_evaluation(
            db,
            org_id=parent.org_id,
            campaign_id=parent.campaign_id,
            result=check,
            subject_type="reply_classification",
            subject_id=inbound.id,
            detail={"category": result["category"], "quote": check.get("evaluator", "")},
        )
    audit(
        db,
        org_id=parent.org_id,
        campaign_id=parent.campaign_id,
        actor_type="agent",
        actor_id="response_monitoring",
        action="reply_classified",
        entity_type="email_message",
        entity_id=inbound.id,
        detail={"category": result["category"], "confidence": result["confidence"], "ambiguous": result["ambiguous"]},
    )
    return {
        "message_id": inbound.id,
        "duplicate": False,
        "application_id": application.id,
        "candidate_id": candidate.id,
        "category": result["category"],
        "label": CATEGORY_LABELS.get(result["category"], "Other"),
        "confidence": result["confidence"],
        "ambiguous": result["ambiguous"],
        "summary": result["summary"],
        "evidence": result["evidence"],
        "notification_id": notification.id,
        "thread_id": parent.thread_id,
    }
