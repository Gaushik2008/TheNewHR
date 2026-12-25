"""Interview scheduling, conflicts, rescheduling, reminders and structured feedback.

Times are stored in UTC and shown in each person's own time zone. The calendar is a labelled
local mock (the interviews table itself); a real provider would implement ``CalendarProvider``.
Interviewer feedback is advisory: it is scored against a fixed rubric, an HR user must confirm
the recommendation, and the hiring decision stays in the existing human final review.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import comms
from .models import (
    Application, Campaign, Candidate, DiscussionGroup, DiscussionMember, Interview, InterviewerAvailability,
    InterviewFeedback, Notification, User,
)
from .utils import dumps, loads, new_id, now, now_iso, parse_iso

ACTIVE = ("scheduled", "reschedule_requested")
INTERVIEW_RUBRIC = [  # criterion id, what the interviewer rates, weight
    ("technical_depth", "Depth and accuracy of technical answers", 0.35),
    ("problem_solving", "Approach to an unfamiliar problem", 0.30),
    ("communication", "Clarity of explanation", 0.20),
    ("collaboration", "How the candidate works with the interviewer's hints", 0.15),
]
RECOMMENDATIONS = {"advance", "hold", "do_not_advance"}


class CalendarProvider(Protocol):
    name: str

    def create_event(self, interview: Interview) -> str: ...
    def cancel_event(self, event_id: str) -> None: ...


class LocalMockCalendar:
    """No external calendar is touched. The event id only labels the stored interview."""
    name = "local_mock"

    def create_event(self, interview: Interview) -> str:
        return f"local-{interview.id}-v{interview.version}"

    def cancel_event(self, event_id: str) -> None:
        return None


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown time zone: {name!r}.") from exc


def to_utc(local_time: str, tz: str) -> datetime:
    """Parse '2027-01-12T10:00' in the given zone (or an ISO string with its own offset) into UTC."""
    try:
        parsed = datetime.fromisoformat((local_time or "").strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("The interview time must be an ISO date and time, for example 2027-01-12T10:00.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_zone(tz))
    return parsed.astimezone(timezone.utc)


def local_label(utc_iso: str, tz: str) -> str:
    moment = parse_iso(utc_iso).astimezone(_zone(tz))
    return f"{moment:%A %d %B %Y, %H:%M} ({tz})"


def set_availability(db: Session, user: User, slots: list[dict], tz: str) -> list[dict]:
    """Replace an interviewer's weekly availability. Each slot: weekday 0-6, start and end as HH:MM."""
    _zone(tz)
    rows = []
    for slot in slots:
        start, end = (int(h) * 60 + int(m) for h, m in (str(slot[k]).split(":") for k in ("start", "end")))
        if not 0 <= int(slot["weekday"]) <= 6 or not 0 <= start < end <= 24 * 60:
            raise ValueError("Each availability slot needs weekday 0-6 and start before end.")
        rows.append(InterviewerAvailability(id=new_id("avl_"), org_id=user.org_id, user_id=user.id, weekday=int(slot["weekday"]),
                                            start_minute=start, end_minute=end, timezone=tz))
    for old in db.scalars(select(InterviewerAvailability).where(InterviewerAvailability.user_id == user.id)).all():
        db.delete(old)
    db.flush()
    db.add_all(rows)
    db.flush()
    return [{"weekday": r.weekday, "start_minute": r.start_minute, "end_minute": r.end_minute, "timezone": r.timezone} for r in rows]


def _overlaps(a_start: datetime, a_minutes: int, b_start: datetime, b_minutes: int) -> bool:
    return a_start < b_start + timedelta(minutes=b_minutes) and b_start < a_start + timedelta(minutes=a_minutes)


def find_conflicts(db: Session, *, interviewer_id: str, candidate_id: str, start: datetime, minutes: int,
                   ignore_interview_id: str = "") -> list[dict]:
    """Everything that makes this slot unusable for the interviewer or the candidate."""
    conflicts = []
    if start <= now():
        conflicts.append({"type": "in_the_past", "detail": "The interview must start in the future."})
    for other in db.scalars(select(Interview).where(Interview.status.in_(ACTIVE), Interview.id != ignore_interview_id)).all():
        if not _overlaps(start, minutes, parse_iso(other.starts_at), other.duration_minutes):
            continue
        if other.interviewer_id == interviewer_id:
            conflicts.append({"type": "interviewer_busy", "interview_id": other.id, "detail": "The interviewer has another interview then."})
        if other.candidate_id == candidate_id:
            conflicts.append({"type": "candidate_busy", "interview_id": other.id, "detail": "The candidate has another interview then."})
    groups = db.execute(select(DiscussionGroup).join(DiscussionMember, DiscussionMember.group_id == DiscussionGroup.id)
                        .where(DiscussionMember.candidate_id == candidate_id)).scalars().all()
    for group in groups:
        scheduled = parse_iso(group.scheduled_at)
        if scheduled and _overlaps(start, minutes, scheduled, group.duration_minutes):
            conflicts.append({"type": "candidate_in_discussion", "detail": f"The candidate's group discussion ({group.name}) overlaps."})
    windows = db.scalars(select(InterviewerAvailability).where(InterviewerAvailability.user_id == interviewer_id)).all()
    if windows:  # no stated availability means no restriction
        inside = False
        for window in windows:
            local = start.astimezone(_zone(window.timezone))
            begin = local.hour * 60 + local.minute
            if local.weekday() == window.weekday and window.start_minute <= begin and begin + minutes <= window.end_minute:
                inside = True
        if not inside:
            conflicts.append({"type": "outside_availability", "detail": "The slot is outside the interviewer's stated availability."})
    return conflicts


def suggest_slots(db: Session, *, interviewer_id: str, candidate_id: str, minutes: int = 45, days: int = 7, limit: int = 5) -> list[str]:
    """Next free slots (UTC) inside the interviewer's availability, on the half hour."""
    out: list[str] = []
    cursor = (now() + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    end = cursor + timedelta(days=days)
    has_windows = bool(db.scalar(select(InterviewerAvailability.id).where(InterviewerAvailability.user_id == interviewer_id)))
    while cursor < end and len(out) < limit:
        if (has_windows or 9 <= cursor.hour < 17) and not find_conflicts(
                db, interviewer_id=interviewer_id, candidate_id=candidate_id, start=cursor, minutes=minutes):
            out.append(cursor.strftime("%Y-%m-%dT%H:%M:%SZ"))
            cursor += timedelta(minutes=minutes)
        cursor += timedelta(minutes=30)
    return out


def _mail(db: Session, interview: Interview, kind: str, intro: str, key: str) -> bool:
    campaign = db.get(Campaign, interview.campaign_id)
    application = db.get(Application, interview.application_id)
    candidate = db.get(Candidate, interview.candidate_id)
    interviewer = db.get(User, interview.interviewer_id)
    body = (f"Dear {candidate.name},\n\n{intro}\n\n"
            f"When: {local_label(interview.starts_at, interview.candidate_timezone)}\n"
            f"      {local_label(interview.starts_at, 'UTC')}\n"
            f"Length: {interview.duration_minutes} minutes\nInterviewer: {interviewer.display_name}\n\n"
            "If you cannot attend, request another time from the candidate portal or reply to this message.\n\n"
            f"Regards,\nRecruitment Team\n{campaign.company_name}")
    _, created = comms.enqueue_email(db, org_id=interview.org_id, campaign=campaign, application=application, candidate=candidate,
                                     kind=kind, subject=f"Interview · {campaign.job_title} at {campaign.company_name}",
                                     body=body, idempotency_key=key)
    return created


def schedule(db: Session, *, campaign: Campaign, application: Application, interviewer: User, local_time: str,
             tz: str, minutes: int, created_by: str, calendar: CalendarProvider | None = None) -> Interview:
    if application.campaign_id != campaign.id or interviewer.org_id != campaign.org_id:
        raise ValueError("The application and the interviewer must belong to this campaign's organisation.")
    if application.status not in {"shortlisted", "assessed", "selected"}:
        raise ValueError("Only candidates a person has shortlisted can be interviewed.")
    if not 15 <= minutes <= 180:
        raise ValueError("An interview lasts between 15 and 180 minutes.")
    start = to_utc(local_time, tz)
    conflicts = find_conflicts(db, interviewer_id=interviewer.id, candidate_id=application.candidate_id, start=start, minutes=minutes)
    if conflicts:
        raise ValueError("The slot is not available: " + " ".join(c["detail"] for c in conflicts))
    calendar = calendar or LocalMockCalendar()
    interview = Interview(id=new_id("int_"), org_id=campaign.org_id, campaign_id=campaign.id, application_id=application.id,
                          candidate_id=application.candidate_id, interviewer_id=interviewer.id,
                          starts_at=start.strftime("%Y-%m-%dT%H:%M:%SZ"), duration_minutes=minutes, candidate_timezone=tz,
                          calendar_provider=calendar.name, created_by=created_by, created_at=now_iso(), updated_at=now_iso())
    db.add(interview)
    db.flush()
    interview.calendar_event_id = calendar.create_event(interview)
    _mail(db, interview, "interview_invitation", "You are invited to an interview.", f"interview:{interview.id}:v1")
    db.flush()
    return interview


def reschedule(db: Session, interview: Interview, *, local_time: str, tz: str, calendar: CalendarProvider | None = None) -> Interview:
    if interview.status not in ACTIVE:
        raise ValueError("Only a scheduled interview can be moved.")
    start = to_utc(local_time, tz)
    conflicts = find_conflicts(db, interviewer_id=interview.interviewer_id, candidate_id=interview.candidate_id, start=start,
                               minutes=interview.duration_minutes, ignore_interview_id=interview.id)
    if conflicts:
        raise ValueError("The slot is not available: " + " ".join(c["detail"] for c in conflicts))
    calendar = calendar or LocalMockCalendar()
    calendar.cancel_event(interview.calendar_event_id)
    interview.starts_at, interview.candidate_timezone = start.strftime("%Y-%m-%dT%H:%M:%SZ"), tz
    interview.version += 1
    interview.status, interview.reschedule_note, interview.updated_at = "scheduled", "", now_iso()
    interview.calendar_event_id = calendar.create_event(interview)
    _mail(db, interview, "interview_invitation", "Your interview has been moved to a new time.",
          f"interview:{interview.id}:v{interview.version}")
    db.flush()
    return interview


def request_reschedule(db: Session, interview: Interview, candidate_id: str, note: str) -> Interview:
    """A candidate asks for another time. Nothing moves until HR picks a slot."""
    if interview.candidate_id != candidate_id:
        raise ValueError("This interview belongs to another candidate.")
    if interview.status not in ACTIVE:
        raise ValueError("This interview can no longer be changed.")
    interview.status, interview.reschedule_note, interview.updated_at = "reschedule_requested", (note or "").strip()[:500], now_iso()
    key = f"interview_reschedule:{interview.id}:v{interview.version}"
    if not db.scalar(select(Notification).where(Notification.dedupe_key == key)):
        candidate = db.get(Candidate, candidate_id)
        db.add(Notification(id=new_id("ntf_"), org_id=interview.org_id, campaign_id=interview.campaign_id,
                            application_id=interview.application_id, candidate_id=candidate_id, kind="interview_reschedule",
                            title=f"Interview reschedule request · {candidate.name}", body=interview.reschedule_note or "No reason given.",
                            payload=dumps({"interview_id": interview.id}), dedupe_key=key, created_at=now_iso()))
    db.flush()
    return interview


def cancel(db: Session, interview: Interview) -> Interview:
    LocalMockCalendar().cancel_event(interview.calendar_event_id)
    interview.status, interview.updated_at = "cancelled", now_iso()
    db.flush()
    return interview


def send_due_reminders(db: Session, org_id: str, within_hours: int = 24) -> int:
    """One reminder per interview version for interviews starting soon. Safe to call repeatedly."""
    horizon = now() + timedelta(hours=within_hours)
    sent = 0
    for interview in db.scalars(select(Interview).where(Interview.org_id == org_id, Interview.status == "scheduled")).all():
        start = parse_iso(interview.starts_at)
        if now() < start <= horizon:
            sent += _mail(db, interview, "interview_reminder", "A reminder of your upcoming interview.",
                          f"interview_reminder:{interview.id}:v{interview.version}")
    db.flush()
    return sent


def submit_feedback(db: Session, interview: Interview, interviewer: User, *, scores: dict, recommendation: str, notes: str) -> InterviewFeedback:
    if interview.interviewer_id != interviewer.id:
        raise ValueError("Only the assigned interviewer can submit feedback.")
    if interview.status == "cancelled":
        raise ValueError("This interview was cancelled.")
    if recommendation not in RECOMMENDATIONS:
        raise ValueError("Recommendation must be advance, hold or do_not_advance.")
    clean, weighted = {}, 0.0
    for criterion, _label, weight in INTERVIEW_RUBRIC:
        item = scores.get(criterion) or {}
        score, evidence = item.get("score"), str(item.get("evidence") or "").strip()
        if not isinstance(score, int) or not 1 <= score <= 5:
            raise ValueError(f"Rate {criterion} from 1 to 5.")
        if len(evidence) < 10:
            raise ValueError(f"Describe what you observed for {criterion}.")  # a rating without an observation is not accepted
        clean[criterion] = {"score": score, "evidence": evidence[:1000]}
        weighted += weight * (score - 1) / 4 * 100
    if set(scores) - {c for c, _, _ in INTERVIEW_RUBRIC}:
        raise ValueError("Feedback contains criteria that are not in the interview rubric.")
    if db.scalar(select(InterviewFeedback).where(InterviewFeedback.interview_id == interview.id,
                                                 InterviewFeedback.interviewer_id == interviewer.id)):
        raise ValueError("Feedback for this interview was already submitted.")
    feedback = InterviewFeedback(id=new_id("ifb_"), interview_id=interview.id, interviewer_id=interviewer.id, scores=dumps(clean),
                                 weighted_score=round(weighted, 1), recommendation=recommendation, notes=(notes or "")[:4000],
                                 submitted_at=now_iso())
    db.add(feedback)
    interview.status, interview.updated_at = "completed", now_iso()
    db.flush()
    return feedback


def approve_recommendation(db: Session, feedback: InterviewFeedback, approver: User) -> InterviewFeedback:
    """HR confirms the interviewer's recommendation. This records agreement; it selects or rejects nobody."""
    if feedback.approved_by:
        raise ValueError("This recommendation was already confirmed.")
    feedback.approved_by, feedback.approved_at = approver.id, now_iso()
    db.flush()
    return feedback


def view(db: Session, interview: Interview, viewer_tz: str = "UTC") -> dict:
    feedback = db.scalar(select(InterviewFeedback).where(InterviewFeedback.interview_id == interview.id))
    candidate = db.get(Candidate, interview.candidate_id)
    interviewer = db.get(User, interview.interviewer_id)
    return {
        "id": interview.id, "campaign_id": interview.campaign_id, "application_id": interview.application_id,
        "candidate": {"id": candidate.id, "name": candidate.name}, "interviewer": {"id": interviewer.id, "name": interviewer.display_name},
        "starts_at": interview.starts_at, "starts_local": local_label(interview.starts_at, viewer_tz),
        "candidate_local": local_label(interview.starts_at, interview.candidate_timezone),
        "duration_minutes": interview.duration_minutes, "status": interview.status, "version": interview.version,
        "calendar": interview.calendar_provider, "reschedule_note": interview.reschedule_note,
        "feedback": None if not feedback else {
            "id": feedback.id, "scores": loads(feedback.scores, {}), "weighted_score": feedback.weighted_score,
            "recommendation": feedback.recommendation, "notes": feedback.notes,
            "approved": bool(feedback.approved_by), "submitted_at": feedback.submitted_at},
    }
