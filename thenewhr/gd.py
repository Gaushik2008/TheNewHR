"""AI-moderated group discussion coordination (text room mode)."""
from __future__ import annotations

import random
import re
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    Application,
    Campaign,
    Candidate,
    DiscussionGroup,
    DiscussionMember,
    DiscussionSession,
    DiscussionTranscript,
    DiscussionSignal,
)
from .utils import dumps, loads, new_id, now, now_iso, parse_iso

TOPIC_BANK: dict[str, list[str]] = {
    "software": [
        "Should small teams use microservices or a modular monolith for a new product?",
        "How should an engineering team balance delivery speed with code review quality?",
        "Is open-source contribution a fair signal for hiring software developers?",
        "When should an application use a relational database instead of a document store?",
    ],
    "data": [
        "Which data quality checks are essential before a dashboard is shared with leaders?",
        "Should a company centralise analytics in one team or distribute analysts to product teams?",
        "How can a team detect a misleading chart before it influences a decision?",
    ],
    "devops": [
        "Is a blue-green deployment or a canary release safer for a small operations team?",
        "How much of a deployment pipeline should a developer own versus a platform team?",
        "Should infrastructure changes always go through a reviewed merge request?",
    ],
    "security": [
        "How should a team prioritise security fixes when there are more issues than engineers?",
        "Is passwordless authentication always better than passwords with multi-factor login?",
        "What should happen after an employee reports a suspected phishing message?",
    ],
    "general": [
        "Is remote work better for early-career employees or for experienced employees?",
        "Should companies publish salary ranges in every job advert?",
        "How should a team decide when to rebuild a feature instead of improving it?",
    ],
}


def _domain(role: str) -> str:
    r = (role or "").lower()
    if any(w in r for w in ("devops", "platform", "cloud", "infrastructure")):
        return "devops"
    if any(w in r for w in ("security", "cyber")):
        return "security"
    if any(w in r for w in ("data", "analyst", "scientist", "ml", "ai", "machine")):
        return "data"
    if any(w in r for w in ("developer", "engineer", "software", "frontend", "backend", "full")):
        return "software"
    return "general"


def generate_topics(campaign: Campaign, count: int = 1, seed: str | None = None) -> list[dict]:
    domain = _domain(campaign.job_title)
    pool = list(TOPIC_BANK.get(domain) or []) + list(TOPIC_BANK["general"])
    rng = random.Random(seed or f"{campaign.id}:{domain}")
    rng.shuffle(pool)
    selected = []
    for topic in pool[: max(1, count)]:
        selected.append(
            {
                "topic": topic,
                "domain": domain,
                "validated": True,
                "checks": {
                    "length_ok": 20 <= len(topic) <= 220,
                    "balanced_open_question": not re.search(r"\b(best|worst|obviously|always wrong)\b", topic, re.I),
                },
            }
        )
    return selected


def create_groups(
    db: Session,
    *,
    campaign: Campaign,
    applications: list[Application],
    group_size: int = 4,
    scheduled_at: str | None = None,
    duration_minutes: int = 20,
    seed: str | None = None,
) -> list[DiscussionGroup]:
    """Create neutral groups, assign validated topics and schedule sequential sessions."""
    group_size = max(2, min(int(group_size or 4), 10))
    duration = max(5, min(int(duration_minutes or 20), 90))
    rng = random.Random(seed or f"{campaign.id}:gd")
    order = list(applications)
    rng.shuffle(order)
    topics = generate_topics(campaign, count=8, seed=seed)
    start = parse_iso(scheduled_at) or (now() + timedelta(days=1))
    groups: list[DiscussionGroup] = []
    existing_groups = db.scalars(
        select(DiscussionGroup).where(DiscussionGroup.campaign_id == campaign.id)
    ).all()
    if existing_groups:
        return existing_groups
    for index in range(0, len(order), group_size):
        members = order[index: index + group_size]
        if not members:
            continue
        slot = start + timedelta(minutes=duration * (index // group_size))
        topic = topics[(index // group_size) % len(topics)]["topic"]
        group = DiscussionGroup(
            id=new_id("gd_"),
            campaign_id=campaign.id,
            name=f"Group {(index // group_size) + 1}",
            topic=topic,
            scheduled_at=slot.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            duration_minutes=duration,
            status="scheduled",
            config=dumps({"text_mode": True, "video_available": False, "moderator": "deterministic_v1"}),
            created_at=now_iso(),
        )
        db.add(group)
        db.flush()
        for app in members:
            db.add(
                DiscussionMember(
                    id=new_id("gdm_"),
                    group_id=group.id,
                    application_id=app.id,
                    candidate_id=app.candidate_id,
                )
            )
        groups.append(group)
    return groups


def group_members(db: Session, group_id: str) -> list[tuple[DiscussionMember, Candidate]]:
    rows = db.scalars(select(DiscussionMember).where(DiscussionMember.group_id == group_id)).all()
    out = []
    for member in rows:
        cand = db.get(Candidate, member.candidate_id)
        if cand:
            out.append((member, cand))
    return out


def ensure_session(db: Session, group: DiscussionGroup) -> DiscussionSession:
    session = db.scalar(
        select(DiscussionSession).where(DiscussionSession.group_id == group.id).order_by(DiscussionSession.id)
    )
    if session:
        return session
    session = DiscussionSession(
        id=new_id("gds_"),
        group_id=group.id,
        status="waiting",
        moderator=dumps({"phase": "waiting", "turns": 0}),
    )
    db.add(session)
    db.flush()
    return session


def _add_line(db: Session, session: DiscussionSession, speaker: str, role: str, text: str) -> DiscussionTranscript:
    count = len(
        db.scalars(select(DiscussionTranscript).where(DiscussionTranscript.session_id == session.id)).all()
    )
    line = DiscussionTranscript(
        id=new_id("gdt_"),
        session_id=session.id,
        seq=count + 1,
        speaker=speaker,
        role=role,
        text=text[:4000],
        created_at=now_iso(),
    )
    db.add(line)
    db.flush()
    return line


def start_session(db: Session, group: DiscussionGroup) -> DiscussionSession:
    session = ensure_session(db, group)
    if session.status in {"active", "completed"}:
        return session
    session.status = "active"
    session.started_at = now_iso()
    group.status = "active"
    members = group_members(db, group.id)
    names = ", ".join(c.name for _, c in members)
    _add_line(
        db,
        session,
        "AI Moderator",
        "moderator",
        f"Welcome to {group.name}. Today's topic: {group.topic}\n"
        f"Participants: {names}.\n"
        f"Rules: this session runs for {group.duration_minutes} minutes. Share evidence and examples. "
        "Let others finish. You may disagree with the idea, not the person. "
        "This room is text-based in this demonstration; no video or audio is recorded.",
    )
    session.moderator = dumps({"phase": "opening", "turns": 0, "topic": group.topic})
    return session


def post_message(db: Session, session: DiscussionSession, speaker: Candidate | str, text: str) -> list[DiscussionTranscript]:
    """Post a candidate message and run deterministic moderator interventions."""
    if session.status != "active":
        raise ValueError("The discussion session is not active.")
    group = db.get(DiscussionGroup, session.group_id)
    started = parse_iso(session.started_at)
    if started and now() > started + timedelta(minutes=group.duration_minutes + 2):
        return end_session(db, session)
    if isinstance(speaker, Candidate):
        display = speaker.name
        candidate_id = speaker.id
    else:
        display = str(speaker)
        candidate_id = ""
    lines = [_add_line(db, session, display, "candidate", text.strip())]
    state = loads(session.moderator, {}) or {}
    state["turns"] = int(state.get("turns", 0)) + 1
    members = group_members(db, group.id)
    counts: dict[str, int] = {}
    for line in db.scalars(
        select(DiscussionTranscript).where(DiscussionTranscript.session_id == session.id, DiscussionTranscript.role == "candidate")
    ).all():
        counts[line.speaker] = counts.get(line.speaker, 0) + 1
    # Encourage quieter participants when one voice dominates.
    quiet = [c.name for _, c in members if counts.get(c.name, 0) == 0]
    if state["turns"] == 1:
        lines.append(
            _add_line(db, session, "AI Moderator", "moderator",
                      "Thank you. Who would like to add a different perspective or an example from their work?")
        )
    elif quiet and state["turns"] % 3 == 0:
        lines.append(
            _add_line(db, session, "AI Moderator", "moderator",
                      f"{quiet[0]}, we would value your view on this point. What is your experience or example?")
        )
    elif state["turns"] % 4 == 0:
        lines.append(
            _add_line(db, session, "AI Moderator", "moderator",
                      "Consider the trade-offs: cost, reliability and user impact. Can someone give a concrete example?")
        )
    session.moderator = dumps(state)
    return lines


def end_session(db: Session, session: DiscussionSession) -> list[DiscussionTranscript]:
    if session.status == "completed":
        return []
    group = db.get(DiscussionGroup, session.group_id)
    members = group_members(db, group.id)
    lines = db.scalars(
        select(DiscussionTranscript).where(DiscussionTranscript.session_id == session.id).order_by(DiscussionTranscript.seq)
    ).all()
    candidate_lines = [l for l in lines if l.role == "candidate"]
    counts: dict[str, int] = {}
    examples: list[dict] = []
    for line in candidate_lines:
        counts[line.speaker] = counts.get(line.speaker, 0) + 1
        if len(line.text) >= 60 or re.search(r"\b(for example|in my|we used|i built|example)\b", line.text, re.I):
            examples.append({"speaker": line.speaker, "quote": line.text[:280], "at": line.created_at})
    quiet = [c.name for _, c in members if counts.get(c.name, 0) == 0]
    summary = {
        "topic": group.topic,
        "group": group.name,
        "total_contributions": len(candidate_lines),
        "contributions_per_speaker": counts,
        "participants_without_contribution": quiet,
        "examples": examples[:8],
        "moderator_notes": "Factual summary only. No emotion, personality or employability inference is made. "
                           "Subjective discussion judgements require human review.",
        "generated_at": now_iso(),
    }
    closing = _add_line(
        db,
        session,
        "AI Moderator",
        "moderator",
        f"Time is up. Thank you all. Summary: {len(candidate_lines)} contributions from "
        f"{len(counts)} of {len(members)} participants. "
        + (f"No contribution recorded from: {', '.join(quiet)}. " if quiet else "")
        + "The factual transcript is available to the human recruiter.",
    )
    session.status = "completed"
    session.ended_at = now_iso()
    session.summary = dumps(summary)
    group.status = "completed"
    return [closing]



def webrtc_config() -> dict:
    return {
        "ice_servers": [
            {"urls": "stun:stun.l.google.com:19302"},
            {"urls": "stun:stun1.l.google.com:19302"},
        ],
        "mode": "webrtc_with_text_fallback",
    }


def set_transcription_consent(db: Session, session: DiscussionSession, candidate_id: str, consented: bool) -> dict:
    member = db.scalar(
        select(DiscussionMember).where(
            DiscussionMember.group_id == session.group_id, DiscussionMember.candidate_id == candidate_id
        )
    )
    if member is None:
        raise ValueError("Discussion member not found.")
    member.consent_transcription = bool(consented)
    db.flush()
    consents = {
        m.candidate_id: bool(m.consent_transcription)
        for m in db.scalars(select(DiscussionMember).where(DiscussionMember.group_id == session.group_id)).all()
    }
    return {"candidate_id": candidate_id, "consented": bool(consented), "consents": consents}


def signal_state(session: DiscussionSession) -> dict:
    state = loads(session.moderator, {}) or {}
    state.setdefault("raised_hands", [])
    state.setdefault("active_speaker", "")
    state.setdefault("follow_ups", [])
    return state


def save_signal_state(session: DiscussionSession, state: dict) -> None:
    session.moderator = dumps(state)


def send_signal(db: Session, session: DiscussionSession, *, from_participant: str, to_participant: str = "",
                kind: str, payload: dict | None = None) -> str:
    if kind not in {"offer", "answer", "ice", "state", "control", "chat"}:
        raise ValueError("Unsupported signal kind.")
    signal = DiscussionSignal(
        id=new_id("gdsig_"),
        session_id=session.id,
        from_participant=from_participant[:80],
        to_participant=(to_participant or "")[:80],
        kind=kind,
        payload=dumps(payload or {}),
        created_at=now_iso(),
    )
    db.add(signal)
    db.flush()
    return signal.id


def signals_since(db: Session, session_id: str, after: str = "") -> list[dict]:
    rows = db.scalars(
        select(DiscussionSignal).where(DiscussionSignal.session_id == session_id).order_by(DiscussionSignal.created_at, DiscussionSignal.id)
    ).all()
    if after:  # ids are random, so the cursor is a position in the ordered list, not a comparison
        position = next((i for i, r in enumerate(rows) if r.id == after), -1)
        rows = rows[position + 1:]
    return [
        {"id": r.id, "from": r.from_participant, "to": r.to_participant, "kind": r.kind,
         "payload": loads(r.payload, {}), "at": r.created_at}
        for r in rows[-200:]
    ]


def raise_hand(db: Session, session: DiscussionSession, candidate_id: str, raised: bool) -> dict:
    state = signal_state(session)
    hands = [h for h in state.get("raised_hands", []) if h != candidate_id]
    if raised:
        hands.append(candidate_id)
    state["raised_hands"] = hands
    save_signal_state(session, state)
    db.flush()
    return {"raised_hands": hands, "active_speaker": state.get("active_speaker", "")}


def grant_speaking_turn(db: Session, session: DiscussionSession, candidate_id: str) -> dict:
    state = signal_state(session)
    state["active_speaker"] = candidate_id
    state["raised_hands"] = [h for h in state.get("raised_hands", []) if h != candidate_id]
    save_signal_state(session, state)
    db.flush()
    return {"active_speaker": candidate_id, "raised_hands": state["raised_hands"]}


def release_speaking_turn(db: Session, session: DiscussionSession) -> dict:
    state = signal_state(session)
    state["active_speaker"] = ""
    save_signal_state(session, state)
    db.flush()
    return {"active_speaker": "", "raised_hands": state.get("raised_hands", [])}


def follow_up_question(db: Session, session: DiscussionSession, use_llm: bool = False) -> str:
    group = db.get(DiscussionGroup, session.group_id)
    lines = db.scalars(
        select(DiscussionTranscript).where(DiscussionTranscript.session_id == session.id, DiscussionTranscript.role == "candidate")
    ).all()
    quiet = []
    members = group_members(db, group.id)
    counts = {}
    for line in lines:
        counts[line.speaker] = counts.get(line.speaker, 0) + 1
    quiet = [c.name for _, c in members if counts.get(c.name, 0) == 0]
    if quiet:
        question = f"{quiet[0]}, what evidence or example would change your view on {group.topic.lower()}?"
    elif lines:
        question = "Can someone connect that point to a measurable outcome or a risk we have not considered?"
    else:
        question = f"What is the strongest argument on the other side of {group.topic.lower()}?"
    if use_llm:
        try:
            from . import llm
            with llm.redacting_names(*[c.name for _, c in members]):  # participants name each other in contributions
                raw, _response = llm.chat_json(
                    [{"role": "system", "content": "You are a neutral discussion moderator. Return JSON only."},
                     {"role": "user", "content": f"Topic: {group.topic}\nRecent contributions: {[l.text for l in lines[-5:]]}\nWrite one concise follow-up question."}],
                    required=["question"],
                )
            candidate = str(raw.get("question", "")).strip()
            if 10 <= len(candidate) <= 240:
                question = candidate
        except Exception:
            pass
    state = signal_state(session)
    state.setdefault("follow_ups", []).append(question)
    save_signal_state(session, state)
    _add_line(db, session, "AI Moderator", "moderator", question)
    db.flush()
    return question


def transcript_view(db: Session, session_id: str) -> dict:
    session = db.get(DiscussionSession, session_id)
    if not session:
        raise ValueError("Discussion session not found.")
    group = db.get(DiscussionGroup, session.group_id)
    lines = db.scalars(
        select(DiscussionTranscript).where(DiscussionTranscript.session_id == session_id).order_by(DiscussionTranscript.seq)
    ).all()
    members = group_members(db, group.id) if group else []
    return {
        "session_id": session.id,
        "group_id": session.group_id,
        "group_name": group.name if group else "",
        "topic": group.topic if group else "",
        "status": session.status,
        "started_at": session.started_at,
        "ended_at": session.ended_at,
        "duration_minutes": group.duration_minutes if group else 0,
        "participants": [
            {"candidate_id": c.id, "name": c.name, "consent_transcription": bool(m.consent_transcription)}
            for m, c in members
        ],
        "transcript": [
            {"seq": l.seq, "speaker": l.speaker, "role": l.role, "text": l.text, "at": l.created_at} for l in lines
        ],
        "summary": loads(session.summary, {}) or {},
        "mode": "text+webrtc",
        "limitations": "Text chat is always available. Optional WebRTC audio/video requires browser permission and a supported browser; no emotion, accent or competence inference is performed.",
        "webrtc": webrtc_config(),
        "transcription_consent": {
            m.candidate_id: bool(m.consent_transcription)
            for m in db.scalars(select(DiscussionMember).where(DiscussionMember.group_id == group.id)).all()
        } if group else {},
        "raised_hands": signal_state(session).get("raised_hands", []),
        "active_speaker": signal_state(session).get("active_speaker", ""),
    }
