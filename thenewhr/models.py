"""Normalised relational model for campaigns, evidence, assessments, agents and communications."""
from __future__ import annotations

from sqlalchemy import (
    Boolean,
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
)

from .db import Base
from .utils import new_id, now_iso


def _pk() -> Column:
    return Column(String(40), primary_key=True, default=lambda: new_id())


def _ts(name: str = "created_at") -> Column:
    return Column(String(40), nullable=False, default=now_iso)


class Organization(Base):
    __tablename__ = "organizations"
    id = _pk()
    name = Column(String(200), nullable=False)
    # Synthetic-only organisations (the shared demo template and every isolated visitor workspace).
    # A public demonstration refuses to start when any organisation is not flagged synthetic.
    is_demo = Column(Boolean, nullable=False, default=False, server_default=false())
    created_at = _ts()


class User(Base):
    __tablename__ = "users"
    id = _pk()
    org_id = Column(String(40), ForeignKey("organizations.id"), nullable=False, index=True)
    email = Column(String(320), nullable=False, unique=True, index=True)
    password_hash = Column(String(400), nullable=False)
    role = Column(String(30), nullable=False, default="recruiter")  # hr_admin | recruiter
    display_name = Column(String(200), nullable=False, default="")
    created_at = _ts()


class Campaign(Base):
    __tablename__ = "campaigns"
    id = _pk()
    org_id = Column(String(40), ForeignKey("organizations.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    company_name = Column(String(200), nullable=False, default="")
    job_title = Column(String(200), nullable=False)
    description = Column(Text, nullable=False, default="")
    openings = Column(Integer, nullable=False, default=1)
    required_skills = Column(Text, nullable=False, default="[]")
    preferred_skills = Column(Text, nullable=False, default="[]")
    qualifications = Column(Text, nullable=False, default="[]")
    application_deadline = Column(String(40), nullable=False, default="")
    config = Column(Text, nullable=False, default="{}")
    plan = Column(Text, nullable=False, default="{}")
    state = Column(String(40), nullable=False, default="draft", index=True)
    created_by = Column(String(40), nullable=True)
    created_at = _ts()
    updated_at = _ts("updated_at")


class CampaignRequirement(Base):
    __tablename__ = "campaign_requirements"
    id = _pk()
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    text = Column(String(300), nullable=False)
    skill = Column(String(120), nullable=False, default="")
    kind = Column(String(30), nullable=False, default="required")  # required | preferred | qualification


class Candidate(Base):
    __tablename__ = "candidates"
    id = _pk()
    org_id = Column(String(40), ForeignKey("organizations.id"), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    email = Column(String(320), nullable=False, index=True)
    phone = Column(String(60), nullable=False, default="")
    accommodations = Column(Text, nullable=False, default="")
    created_at = _ts()


class Application(Base):
    __tablename__ = "applications"
    __table_args__ = (
        UniqueConstraint("campaign_id", "candidate_id", name="uq_application_candidate_campaign"),
        Index("ix_application_org_campaign", "org_id", "campaign_id"),
    )
    id = _pk()
    org_id = Column(String(40), ForeignKey("organizations.id"), nullable=False)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    candidate_id = Column(String(40), ForeignKey("candidates.id"), nullable=False, index=True)
    reference = Column(String(40), nullable=False, unique=True, index=True)
    status = Column(String(40), nullable=False, default="received", index=True)
    source = Column(String(40), nullable=False, default="portal")
    created_at = _ts()
    updated_at = _ts("updated_at")


class ResumeDocument(Base):
    __tablename__ = "resume_documents"
    id = _pk()
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    filename = Column(String(300), nullable=False, default="resume.txt")
    content_type = Column(String(100), nullable=False, default="text/plain")
    sha256 = Column(String(64), nullable=False, default="")
    size_bytes = Column(Integer, nullable=False, default=0)
    raw_text = Column(Text, nullable=False, default="")
    text = Column(Text, nullable=False, default="")  # sanitized analysis copy
    pages = Column(Text, nullable=False, default="[]")
    created_at = _ts()


class EvidenceRecord(Base):
    __tablename__ = "evidence_records"
    id = _pk()
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    requirement_id = Column(String(40), nullable=True)
    requirement_text = Column(String(300), nullable=False, default="")
    skill = Column(String(120), nullable=False, default="")
    status = Column(String(40), nullable=False, default="no_evidence")
    quote = Column(Text, nullable=False, default="")
    line_no = Column(Integer, nullable=True)
    page_no = Column(Integer, nullable=True)
    confidence = Column(Float, nullable=False, default=0.0)
    clarification = Column(Text, nullable=False, default="")
    validation = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class PublicSourceObservation(Base):
    __tablename__ = "public_source_observations"
    id = _pk()
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    provider = Column(String(40), nullable=False, default="github")
    handle_hash = Column(String(64), nullable=False, default="")
    repo_url = Column(String(400), nullable=False, default="")
    repo_owner = Column(String(200), nullable=False, default="")
    observed_languages = Column(Text, nullable=False, default="[]")
    evidence = Column(Text, nullable=False, default="[]")
    status = Column(String(40), nullable=False, default="unverified")
    limitations = Column(Text, nullable=False, default="")
    retrieved_at = Column(String(40), nullable=False, default=now_iso)


class AssessmentBlueprint(Base):
    __tablename__ = "assessment_blueprints"
    id = _pk()
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    kind = Column(String(30), nullable=False)  # aptitude | technical
    config = Column(Text, nullable=False, default="{}")
    version = Column(Integer, nullable=False, default=1)
    created_at = _ts()


class Question(Base):
    __tablename__ = "questions"
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    blueprint_id = Column(String(40), nullable=True, index=True)
    examination_id = Column(String(40), nullable=True, index=True)
    kind = Column(String(30), nullable=False, default="aptitude")
    topic = Column(String(120), nullable=False, default="general")
    difficulty = Column(String(20), nullable=False, default="medium")
    qtype = Column(String(30), nullable=False, default="single_choice")
    text = Column(Text, nullable=False)
    options = Column(Text, nullable=False, default="[]")
    answer = Column(Text, nullable=False, default="null")
    explanation = Column(Text, nullable=False, default="")
    marks = Column(Float, nullable=False, default=1.0)
    negative_marks = Column(Float, nullable=False, default=0.0)
    reference_code = Column(Text, nullable=False, default="")
    language = Column(String(20), nullable=False, default="")
    starter_code = Column(Text, nullable=False, default="")
    params = Column(Text, nullable=False, default="{}")
    version = Column(Integer, nullable=False, default=1)
    status = Column(String(30), nullable=False, default="draft", index=True)
    validation = Column(Text, nullable=False, default="{}")
    generation = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class QuestionVersion(Base):
    __tablename__ = "question_versions"
    id = _pk()
    question_id = Column(String(40), ForeignKey("questions.id"), nullable=False, index=True)
    version = Column(Integer, nullable=False, default=1)
    snapshot = Column(Text, nullable=False, default="{}")
    validation = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class CodingTestCase(Base):
    __tablename__ = "coding_test_cases"
    id = _pk()
    question_id = Column(String(40), ForeignKey("questions.id"), nullable=False, index=True)
    input_data = Column(Text, nullable=False, default="")
    expected_output = Column(Text, nullable=False, default="")
    hidden = Column(Boolean, nullable=False, default=False)
    ordinal = Column(Integer, nullable=False, default=0)


class Examination(Base):
    __tablename__ = "examinations"
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    blueprint_id = Column(String(40), nullable=True)
    kind = Column(String(30), nullable=False)  # aptitude | technical
    title = Column(String(200), nullable=False)
    duration_minutes = Column(Integer, nullable=False, default=30)
    total_marks = Column(Float, nullable=False, default=0.0)
    negative_marking = Column(Float, nullable=False, default=0.0)
    version = Column(Integer, nullable=False, default=1)
    status = Column(String(30), nullable=False, default="draft")
    published_at = Column(String(40), nullable=False, default="")
    config = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class ExaminationSession(Base):
    __tablename__ = "examination_sessions"
    __table_args__ = (UniqueConstraint("examination_id", "application_id", name="uq_session_exam_app"),)
    id = _pk()
    examination_id = Column(String(40), ForeignKey("examinations.id"), nullable=False, index=True)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    candidate_id = Column(String(40), ForeignKey("candidates.id"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, default="")
    status = Column(String(30), nullable=False, default="scheduled")
    started_at = Column(String(40), nullable=False, default="")
    expires_at = Column(String(40), nullable=False, default="")
    submitted_at = Column(String(40), nullable=False, default="")
    question_order = Column(Text, nullable=False, default="[]")
    option_orders = Column(Text, nullable=False, default="{}")
    score = Column(Float, nullable=True)
    max_score = Column(Float, nullable=True)
    graded_at = Column(String(40), nullable=False, default="")
    accommodation_minutes = Column(Integer, nullable=False, default=0)
    integrity_events = Column(Text, nullable=False, default="[]")
    attempt = Column(Integer, nullable=False, default=1)
    version = Column(Integer, nullable=False, default=0)


class CandidateAnswer(Base):
    __tablename__ = "candidate_answers"
    __table_args__ = (UniqueConstraint("session_id", "question_id", name="uq_answer_session_question"),)
    id = _pk()
    session_id = Column(String(40), ForeignKey("examination_sessions.id"), nullable=False, index=True)
    question_id = Column(String(40), ForeignKey("questions.id"), nullable=False)
    answer = Column(Text, nullable=False, default="null")
    marked_for_review = Column(Boolean, nullable=False, default=False)
    saved_at = Column(String(40), nullable=False, default=now_iso)


class AssessmentResult(Base):
    __tablename__ = "assessment_results"
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    kind = Column(String(30), nullable=False)  # aptitude | technical | coding | discussion
    session_id = Column(String(40), nullable=True)
    score = Column(Float, nullable=False, default=0.0)
    max_score = Column(Float, nullable=False, default=0.0)
    breakdown = Column(Text, nullable=False, default="{}")
    status = Column(String(30), nullable=False, default="final")
    regrade_history = Column(Text, nullable=False, default="[]")
    error = Column(Text, nullable=False, default="")
    graded_at = Column(String(40), nullable=False, default=now_iso)


class CodingSubmission(Base):
    __tablename__ = "coding_submissions"
    id = _pk()
    session_id = Column(String(40), nullable=False, index=True)
    question_id = Column(String(40), ForeignKey("questions.id"), nullable=False)
    application_id = Column(String(40), nullable=False, index=True)
    language = Column(String(20), nullable=False, default="python")
    code = Column(Text, nullable=False, default="")
    status = Column(String(30), nullable=False, default="pending")
    output = Column(Text, nullable=False, default="")
    error = Column(Text, nullable=False, default="")
    tests_passed = Column(Integer, nullable=False, default=0)
    tests_total = Column(Integer, nullable=False, default=0)
    runtime_ms = Column(Float, nullable=False, default=0.0)
    memory_kb = Column(Integer, nullable=False, default=0)
    results = Column(Text, nullable=False, default="[]")
    created_at = _ts()


class DiscussionGroup(Base):
    __tablename__ = "discussion_groups"
    id = _pk()
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    topic = Column(Text, nullable=False, default="")
    scheduled_at = Column(String(40), nullable=False, default="")
    duration_minutes = Column(Integer, nullable=False, default=20)
    status = Column(String(30), nullable=False, default="scheduled")
    config = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class DiscussionMember(Base):
    __tablename__ = "discussion_members"
    __table_args__ = (UniqueConstraint("group_id", "application_id", name="uq_gd_member"),)
    id = _pk()
    group_id = Column(String(40), ForeignKey("discussion_groups.id"), nullable=False, index=True)
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    candidate_id = Column(String(40), nullable=False)
    consent_transcription = Column(Boolean, nullable=False, default=False)


class DiscussionSession(Base):
    __tablename__ = "discussion_sessions"
    id = _pk()
    group_id = Column(String(40), ForeignKey("discussion_groups.id"), nullable=False, index=True)
    status = Column(String(30), nullable=False, default="waiting")
    started_at = Column(String(40), nullable=False, default="")
    ended_at = Column(String(40), nullable=False, default="")
    moderator = Column(Text, nullable=False, default="{}")
    summary = Column(Text, nullable=False, default="{}")


class DiscussionTranscript(Base):
    __tablename__ = "discussion_transcripts"
    id = _pk()
    session_id = Column(String(40), ForeignKey("discussion_sessions.id"), nullable=False, index=True)
    seq = Column(Integer, nullable=False, default=0)
    speaker = Column(String(200), nullable=False, default="")
    role = Column(String(30), nullable=False, default="candidate")  # moderator | candidate | system
    text = Column(Text, nullable=False, default="")
    created_at = _ts()


class DiscussionSignal(Base):
    """WebRTC signaling and room-control events for a group discussion session."""

    __tablename__ = "discussion_signals"
    id = _pk()
    session_id = Column(String(40), ForeignKey("discussion_sessions.id"), nullable=False, index=True)
    from_participant = Column(String(80), nullable=False, default="")
    to_participant = Column(String(80), nullable=False, default="")
    kind = Column(String(40), nullable=False, default="")  # offer | answer | ice | state | control
    payload = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class HumanReview(Base):
    __tablename__ = "human_reviews"
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    reviewer_id = Column(String(40), nullable=False)
    stage = Column(String(40), nullable=False, default="evidence")
    decision = Column(String(40), nullable=False)
    notes = Column(Text, nullable=False, default="")
    created_at = _ts()


class AuthorizedDecision(Base):
    __tablename__ = "authorized_decisions"
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    stage = Column(String(40), nullable=False)
    decision = Column(String(40), nullable=False)
    authorized_by = Column(String(40), nullable=False)
    note = Column(Text, nullable=False, default="")
    meta = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class EmailThread(Base):
    __tablename__ = "email_threads"
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    candidate_id = Column(String(40), nullable=False, index=True)
    subject = Column(String(300), nullable=False, default="")
    created_at = _ts()


class EmailMessage(Base):
    __tablename__ = "email_messages"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_email_idempotency"),)
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    thread_id = Column(String(40), ForeignKey("email_threads.id"), nullable=False, index=True)
    campaign_id = Column(String(40), nullable=False, index=True)
    application_id = Column(String(40), nullable=False, index=True)
    direction = Column(String(15), nullable=False, default="outbound")
    kind = Column(String(60), nullable=False, default="acknowledgement")
    to_email = Column(String(320), nullable=False, default="")
    from_email = Column(String(320), nullable=False, default="")
    subject = Column(String(300), nullable=False, default="")
    body = Column(Text, nullable=False, default="")
    status = Column(String(30), nullable=False, default="queued")
    provider = Column(String(30), nullable=False, default="simulated")
    provider_message_id = Column(String(200), nullable=False, default="")
    in_reply_to = Column(String(200), nullable=False, default="")
    references_header = Column(String(1000), nullable=False, default="")
    idempotency_key = Column(String(200), nullable=False)
    error = Column(Text, nullable=False, default="")
    created_at = _ts()
    sent_at = Column(String(40), nullable=False, default="")


class DeliveryAttempt(Base):
    __tablename__ = "delivery_attempts"
    id = _pk()
    message_id = Column(String(40), ForeignKey("email_messages.id"), nullable=False, index=True)
    attempt_no = Column(Integer, nullable=False, default=1)
    status = Column(String(30), nullable=False, default="queued")
    error = Column(Text, nullable=False, default="")
    created_at = _ts()


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("dedupe_key", name="uq_notification_dedupe"),)
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), nullable=False, index=True)
    application_id = Column(String(40), nullable=False, default="", index=True)
    candidate_id = Column(String(40), nullable=False, default="")
    kind = Column(String(60), nullable=False, default="reply")
    title = Column(String(300), nullable=False, default="")
    body = Column(Text, nullable=False, default="")
    payload = Column(Text, nullable=False, default="{}")
    dedupe_key = Column(String(200), nullable=False, default="")
    read = Column(Boolean, nullable=False, default=False)
    created_at = _ts()


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    workflow_id = Column(String(80), nullable=False, default="")
    trigger = Column(String(80), nullable=False, default="advance")
    status = Column(String(30), nullable=False, default="running")
    state = Column(Text, nullable=False, default="{}")
    error = Column(Text, nullable=False, default="")
    started_at = Column(String(40), nullable=False, default=now_iso)
    finished_at = Column(String(40), nullable=False, default="")


class AgentTask(Base):
    __tablename__ = "agent_tasks"
    id = _pk()
    run_id = Column(String(40), ForeignKey("agent_runs.id"), nullable=False, index=True)
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), nullable=False, index=True)
    agent = Column(String(60), nullable=False)
    task_type = Column(String(80), nullable=False)
    status = Column(String(30), nullable=False, default="pending", index=True)
    depends_on = Column(Text, nullable=False, default="[]")
    input = Column(Text, nullable=False, default="{}")
    output = Column(Text, nullable=False, default="{}")
    evidence = Column(Text, nullable=False, default="[]")
    attempt = Column(Integer, nullable=False, default=0)
    max_retries = Column(Integer, nullable=False, default=2)
    error = Column(Text, nullable=False, default="")
    started_at = Column(String(40), nullable=False, default="")
    finished_at = Column(String(40), nullable=False, default="")
    created_at = _ts()


class ToolCall(Base):
    __tablename__ = "tool_calls"
    id = _pk()
    task_id = Column(String(40), ForeignKey("agent_tasks.id"), nullable=False, index=True)
    agent = Column(String(60), nullable=False, default="")
    tool_name = Column(String(100), nullable=False)
    arguments = Column(Text, nullable=False, default="{}")
    result = Column(Text, nullable=False, default="{}")
    status = Column(String(30), nullable=False, default="ok")
    latency_ms = Column(Float, nullable=False, default=0.0)
    created_at = _ts()


class EvaluationResult(Base):
    __tablename__ = "evaluation_results"
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), nullable=False, default="", index=True)
    task_id = Column(String(40), nullable=False, default="", index=True)
    evaluator = Column(String(120), nullable=False)
    mode = Column(String(20), nullable=False, default="local")
    subject_type = Column(String(60), nullable=False, default="")
    subject_id = Column(String(60), nullable=False, default="")
    score = Column(Float, nullable=False, default=0.0)
    passed = Column(Boolean, nullable=False, default=False)
    detail = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class WorkflowCheckpoint(Base):
    __tablename__ = "workflow_checkpoints"
    id = _pk()
    run_id = Column(String(40), ForeignKey("agent_runs.id"), nullable=False, index=True)
    campaign_id = Column(String(40), nullable=False, index=True)
    node = Column(String(80), nullable=False)
    state = Column(Text, nullable=False, default="{}")
    version = Column(Integer, nullable=False, default=1)
    created_at = _ts()


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), nullable=False, default="", index=True)
    actor_type = Column(String(30), nullable=False, default="system")  # system | user | candidate | agent
    actor_id = Column(String(80), nullable=False, default="")
    action = Column(String(120), nullable=False)
    entity_type = Column(String(60), nullable=False, default="")
    entity_id = Column(String(60), nullable=False, default="")
    detail = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class LLMInvocation(Base):
    """One provider call: latency, tokens, estimated cost and fallback history."""

    __tablename__ = "llm_invocations"
    id = _pk()
    org_id = Column(String(40), nullable=False, default="", index=True)
    campaign_id = Column(String(40), nullable=False, default="", index=True)
    task_id = Column(String(40), nullable=False, default="", index=True)
    purpose = Column(String(80), nullable=False, default="")
    provider = Column(String(60), nullable=False, default="")
    model = Column(String(120), nullable=False, default="")
    status = Column(String(30), nullable=False, default="ok", index=True)  # ok | error | fallback
    attempts = Column(Integer, nullable=False, default=1)
    fallback_used = Column(Boolean, nullable=False, default=False)
    prompt_tokens = Column(Integer, nullable=False, default=0)
    completion_tokens = Column(Integer, nullable=False, default=0)
    cost_usd = Column(Float, nullable=False, default=0.0)
    latency_ms = Column(Float, nullable=False, default=0.0)
    error = Column(Text, nullable=False, default="")
    detail = Column(Text, nullable=False, default="{}")
    created_at = _ts()


class AgentMemory(Base):
    """Shared persistent memory for agents, scoped to an organisation and campaign."""

    __tablename__ = "agent_memory"
    __table_args__ = (UniqueConstraint("campaign_id", "agent", "namespace", "memo_key", name="uq_agent_memory"),)
    id = _pk()
    org_id = Column(String(40), nullable=False, index=True)
    campaign_id = Column(String(40), nullable=False, index=True)
    agent = Column(String(60), nullable=False, default="shared", index=True)
    namespace = Column(String(60), nullable=False, default="fact")
    memo_key = Column(String(160), nullable=False, default="")
    value = Column(Text, nullable=False, default="{}")
    keywords = Column(String(400), nullable=False, default="")
    importance = Column(Float, nullable=False, default=0.5)
    uses = Column(Integer, nullable=False, default=0)
    created_at = _ts()
    updated_at = _ts("updated_at")


class SandboxAudit(Base):
    """Every code execution attempt, including refusals when isolation is unavailable."""

    __tablename__ = "sandbox_audits"
    id = _pk()
    org_id = Column(String(40), nullable=False, default="")
    campaign_id = Column(String(40), nullable=False, default="", index=True)
    application_id = Column(String(40), nullable=False, default="", index=True)
    language = Column(String(20), nullable=False, default="")
    status = Column(String(30), nullable=False, default="")
    isolation = Column(String(60), nullable=False, default="")
    network_isolated = Column(Boolean, nullable=False, default=False)
    runtime_ms = Column(Float, nullable=False, default=0.0)
    memory_kb = Column(Integer, nullable=False, default=0)
    exit_code = Column(Integer, nullable=True)
    note = Column(Text, nullable=False, default="")
    created_at = _ts()


__all__ = [name for name, obj in list(globals().items()) if isinstance(obj, type) and issubclass(obj, Base)]


# ---------------------------------------------------------------------------
# Interviews
# ---------------------------------------------------------------------------

class InterviewerAvailability(Base):
    """Weekly working window of an interviewer, in the interviewer's own time zone."""
    __tablename__ = "interviewer_availability"
    id = _pk()
    org_id = Column(String(40), ForeignKey("organizations.id"), nullable=False, index=True)
    user_id = Column(String(40), ForeignKey("users.id"), nullable=False, index=True)
    weekday = Column(Integer, nullable=False)          # 0 = Monday
    start_minute = Column(Integer, nullable=False)     # minutes after local midnight
    end_minute = Column(Integer, nullable=False)
    timezone = Column(String(64), nullable=False, default="UTC")
    __table_args__ = (UniqueConstraint("user_id", "weekday", "start_minute", name="uq_availability_slot"),)


class Interview(Base):
    __tablename__ = "interviews"
    id = _pk()
    org_id = Column(String(40), ForeignKey("organizations.id"), nullable=False, index=True)
    campaign_id = Column(String(40), ForeignKey("campaigns.id"), nullable=False, index=True)
    application_id = Column(String(40), ForeignKey("applications.id"), nullable=False, index=True)
    candidate_id = Column(String(40), ForeignKey("candidates.id"), nullable=False, index=True)
    interviewer_id = Column(String(40), ForeignKey("users.id"), nullable=False, index=True)
    starts_at = Column(String(40), nullable=False, index=True)   # UTC, ISO 8601
    duration_minutes = Column(Integer, nullable=False, default=45)
    candidate_timezone = Column(String(64), nullable=False, default="UTC")
    status = Column(String(30), nullable=False, default="scheduled")  # scheduled | reschedule_requested | completed | cancelled
    version = Column(Integer, nullable=False, default=1)              # increases on every reschedule
    calendar_provider = Column(String(40), nullable=False, default="local_mock")
    calendar_event_id = Column(String(120), nullable=False, default="")
    reschedule_note = Column(Text, nullable=False, default="")
    created_by = Column(String(40), nullable=False, default="")
    created_at = _ts()
    updated_at = _ts()


class InterviewFeedback(Base):
    __tablename__ = "interview_feedback"
    id = _pk()
    interview_id = Column(String(40), ForeignKey("interviews.id"), nullable=False, index=True)
    interviewer_id = Column(String(40), ForeignKey("users.id"), nullable=False)
    scores = Column(Text, nullable=False, default="{}")            # criterion id -> {"score": 1-5, "evidence": "..."}
    weighted_score = Column(Float, nullable=False, default=0.0)    # 0-100, computed from the rubric weights
    recommendation = Column(String(30), nullable=False, default="")  # advance | hold | do_not_advance (advisory)
    notes = Column(Text, nullable=False, default="")
    approved_by = Column(String(40), nullable=False, default="")   # HR user who confirmed the recommendation
    approved_at = Column(String(40), nullable=False, default="")
    submitted_at = _ts()
    __table_args__ = (UniqueConstraint("interview_id", "interviewer_id", name="uq_feedback_once"),)


# ---------------------------------------------------------------------------
# Sessions and multi-factor authentication
# ---------------------------------------------------------------------------

class RevokedToken(Base):
    """A signed-out token. Kept until the token would have expired anyway."""
    __tablename__ = "revoked_tokens"
    jti = Column(String(60), primary_key=True)
    subject = Column(String(40), nullable=False, index=True)
    expires_at = Column(Float, nullable=False, default=0.0)


class SessionCutoff(Base):
    """Tokens issued to this user or candidate at or before this moment are no longer valid."""
    __tablename__ = "session_cutoffs"
    subject = Column(String(40), primary_key=True)
    not_after = Column(Float, nullable=False, default=0.0)


class UserMfa(Base):
    """Optional time-based one-time password for an HR user."""
    __tablename__ = "user_mfa"
    user_id = Column(String(40), ForeignKey("users.id"), primary_key=True)
    secret = Column(String(64), nullable=False)  # shortcut: stored in clear, encrypt with a KMS key before production use
    enabled = Column(Boolean, nullable=False, default=False)
    confirmed_at = Column(String(40), nullable=False, default="")


# ---------------------------------------------------------------------------
# Durable usage protection and isolated public-demo workspaces
# ---------------------------------------------------------------------------

class UsageCounter(Base):
    """Atomic fixed-window counter. One row per scope/subject/metric/period/bucket.

    Counters live in the application database so limits survive restarts and are
    shared by every worker. Writes use a single INSERT ... ON CONFLICT UPDATE.
    """

    __tablename__ = "usage_counters"
    id = _pk()
    scope = Column(String(20), nullable=False)        # ip | session | tenant | global | workspace
    subject = Column(String(120), nullable=False, default="")
    metric = Column(String(40), nullable=False)       # requests|model_calls|model_tokens|assessments|uploads|upload_bytes|workspaces
    period = Column(String(10), nullable=False)       # minute | hour | day | total
    bucket = Column(String(20), nullable=False)        # window start, e.g. 20261230T1403 / 20261230
    value = Column(Integer, nullable=False, default=0)
    updated_at = _ts("updated_at")

    __table_args__ = (
        UniqueConstraint("scope", "subject", "metric", "period", "bucket", name="uq_usage_counter_bucket"),
    )


class UsageLease(Base):
    """A held concurrency slot (e.g. an in-flight hosted model call).

    Leases carry an expiry so a crashed worker cannot hold a slot forever.
    """

    __tablename__ = "usage_leases"
    id = _pk()
    scope = Column(String(20), nullable=False)
    subject = Column(String(120), nullable=False, default="")
    metric = Column(String(40), nullable=False)
    owner = Column(String(60), nullable=False, unique=True, index=True)
    acquired_at = Column(Float, nullable=False, default=0.0)
    expires_at = Column(Float, nullable=False, index=True)

    __table_args__ = (
        Index("ix_usage_lease_key", "scope", "subject", "metric"),
    )


class UsageSetting(Base):
    """Operator-tunable runtime switches that must survive a restart (kill switch)."""

    __tablename__ = "usage_settings"
    key = Column(String(80), primary_key=True)
    value = Column(Text, nullable=False, default="")
    updated_at = _ts("updated_at")


class DemoWorkspace(Base):
    """One isolated synthetic workspace issued through /api/auth/demo-login.

    The opaque resume token is stored only as a SHA-256 hash. The browser keeps
    the raw token in an httpOnly cookie (and the JSON body for non-browser clients).
    """

    __tablename__ = "demo_workspaces"
    id = _pk()
    org_id = Column(String(40), ForeignKey("organizations.id"), nullable=False, unique=True, index=True)
    owner_user_id = Column(String(40), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    label = Column(String(120), nullable=False, default="")
    status = Column(String(20), nullable=False, default="active")  # active | expired | purged
    created_at = _ts()
    last_seen = Column(String(40), nullable=False, default="")
    expires_at = Column(Float, nullable=False, index=True)
