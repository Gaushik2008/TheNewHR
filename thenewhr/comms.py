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
    ("reschedule_request", [r"\breschedul", r"\banother\s+(?:time|slot|date)\b", r"\bchange\s+(?:the\s+)?(?:time|date|slot)\b", r"\bconflict\b", r"\bcan(?:'t|not)\s+(?:attend|make\s+it)\b", r"\bmove\s+(?:the\s+)?(?:interview|assessment|meeting)\b", r"\b(?:moved|shifted|postpone\w*)\b"]),
    ("joining_date_query", [r"\bjoining\s+date\b", r"\bwhen\s+(?:do|can|should|would)\s+i\s+(?:have\s+to\s+|need\s+to\s+)?(?:start|join)\b", r"\bstart\s+date\b", r"\bjoin\b.{0,30}\blater\b"]),
    ("compensation_query", [r"\bsalary\b", r"\bcompensation\b", r"\bctc\b", r"\bpay\s+range\b", r"\bstipend\b", r"\bbenefits\b", r"\bpay\b", r"\bbonus(?:es)?\b", r"\bstock\s+options?\b"]),
    ("document_submission", [r"\battach(?:ed|ing)\b", r"\bsubmitting\s+my\b", r"\b(?:experience|relieving)\s+letter\b", r"\baddress\s+proof\b", r"\bplease\s+find\b", r"\btranscript\b", r"\bdegree\s+certificate\b", r"\bid\s+proof\b", r"\bdocument(?:s)?\s+(?:attached|enclosed)\b"]),
    ("clarification_request", [r"\bclarif", r"\b(?:can|could)\s+you\s+(?:explain|tell|confirm)\b", r"\bwho\s+(?:should|do)\s+i\s+contact\b", r"\bquestion\s+about\b", r"\bwhat\s+(?:does|is)\s+the\s+(?:role|process|next\s+step)\b", r"\bmore\s+(?:details|information)\b"]),
]

AMBIGUOUS_RE = re.compile(r"\b(maybe|perhaps|not\s+sure|unsure|i\s+think|possibly|might\s+be)\b", re.I)


def _classify_by_rules(subject: str, body: str) -> dict:
    text = f"{subject or ''}\n{body or ''}".strip()
    matches: list[tuple[str, list[str]]] = []
    for category, patterns in CATEGORY_RULES:
        evidence = []
        for pattern in patterns:
            m = re.search(pattern, text, re.I)
            if m:
                evidence.append(m.group(0))
        if evidence:
            matches.append((category, evidence))
    categories = [m[0] for m in matches]
    ambiguous = False
    confidence = 0.0
    evidence: list[str] = []
    category = "other"
    withdraw_match = re.search(r"\bwithdraw\w*(?:\s+(?:my\s+|the\s+|this\s+)?application)?"
                               r"|\bno\s+longer\s+(?:wish|want)\s+to\s+be\s+considered\b"
                               r"|\bcancel\s+my\s+(?:application|candidature)\b", text, re.I)
    if withdraw_match:
        category = "withdrawal"
        evidence = [withdraw_match.group(0)]
        confidence = 0.86
    elif len(set(categories)) > 1 and not ({"offer_acceptance", "joining_date_query"} <= set(categories)
                                             or {"offer_acceptance", "compensation_query"} <= set(categories)
                                             or {"offer_decline", "withdrawal"} <= set(categories)):
        # Conflicting intents: acceptance plus decline is ambiguous, as is a mixed negative.
        if "offer_acceptance" in categories and "offer_decline" in categories:
            ambiguous = True
            category = "ambiguous"
            confidence = 0.4
            evidence = [e for _, ev in matches for e in ev][:5]
        else:
            category = categories[0]
            confidence = 0.62
            evidence = [e for _, ev in matches for e in ev][:5]
    elif matches:
        category = categories[0]
        evidence = [e for _, ev in matches for e in ev][:5]
        confidence = 0.86 if len(evidence) > 1 else 0.74
        if category == "offer_acceptance":
            # "accept ... but cannot join" is not a clean acceptance.
            if re.search(r"\b(but|cannot|can't|unable|however)\b", text, re.I):
                ambiguous = True
                category = "ambiguous"
                confidence = 0.42
    if AMBIGUOUS_RE.search(text) and category not in {"other"}:
        ambiguous = True
        confidence = min(confidence, 0.45)
    if not matches and not withdraw_match and not AMBIGUOUS_RE.search(text):
        category = "other"
        confidence = 0.35
    if ambiguous:
        category = "ambiguous"
        confidence = min(confidence, 0.45)
    # Validate the classification against the original message with Future AGI's local contains check.
    validation = []
    for quote in evidence[:3]:
        validation.append(evaluate_contains(text, quote))
    return {
        "category": category,
        "confidence": round(confidence, 2),
        "ambiguous": ambiguous or category == "ambiguous" or confidence < 0.55,
        "evidence": evidence,
        "summary": summarise_reply(body),
        "validation": validation,
        "validated": all(v["passed"] for v in validation) if validation else False,
    }


CONSEQUENTIAL_CATEGORIES = {"offer_acceptance", "offer_decline", "withdrawal"}
MODEL_CATEGORIES = [c for c, _ in CATEGORY_RULES] + ["withdrawal", "other"]


def classify_reply(subject: str, body: str, use_llm: bool | None = None) -> dict:
    """Rules first; when they cannot place a reply, a configured model reads it.

    The model must return an allowed category and a verbatim quote from the message. A model-only
    reading of an acceptance, decline or withdrawal stays flagged for HR: it is never a confirmed decision.
    """
    result = {**_classify_by_rules(subject, body), "source": "rules"}
    if use_llm is None:
        use_llm = any(name not in {"deterministic", ""} for name in app_settings.llm_chain)
    if not use_llm or result["category"] != "other" or len((body or "").strip()) < 12:
        return result
    text = f"{subject or ''}\n{body or ''}".strip()
    guard = guard_scan(text)
    if not guard["passed"]:  # untrusted email that tries to steer the model is never sent to it
        return {**result, "ambiguous": True, "model": {"rejected": "Future AGI guard: " + ", ".join(guard["blocked_by"])}}
    try:
        raw, response = llm.chat_json(
            [{"role": "system", "content": "You classify a job candidate's email reply. JSON only."},
             {"role": "user", "content": (
                 "Categories: " + ", ".join(MODEL_CATEGORIES) + ".\nUse other when the message is unclear, "
                 "undecided or unrelated.\nMessage:\n" + text[:1500] +
                 '\nReturn {"category": "...", "quote": "exact words copied from the message"}')}],
            required=["category", "quote"], purpose="reply_classification", max_tokens=120,
        )
    except Exception:  # no provider answered: the rule result stands
        return result
    category, quote = str(raw.get("category")), str(raw.get("quote") or "").strip()
    check = evaluate_contains(text, quote) if quote else {"passed": False}
    if category not in MODEL_CATEGORIES or category == "other" or not check.get("passed"):
        return {**result, "model": {"provider": response.provider, "model": response.model,
                                    "rejected": f"category={category!r}, quote verbatim={bool(check.get('passed'))}"}}
    return {
        **result, "category": category, "evidence": [quote], "validation": [check], "validated": True,
        "confidence": 0.6, "source": "llm", "ambiguous": category in CONSEQUENTIAL_CATEGORIES,
        "model": {"provider": response.provider, "model": response.model},
    }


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
    result = classify_reply(subject, body)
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
