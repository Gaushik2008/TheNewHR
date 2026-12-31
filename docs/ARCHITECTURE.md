# Architecture

> **Update 2026-12-31:** this page predates the final sprint. The request/tenant model below is still
> correct, but two subsystems were added and are authoritative in code:
> `thenewhr/usage.py` (durable atomic usage counters, concurrency leases, kill switch; table
> `usage_counters`/`usage_leases`/`usage_settings`) and `thenewhr/demo_workspace.py` (one isolated
> organisation per public-demo visitor; table `demo_workspaces` plus `organizations.is_demo`). There are
> now **four** Alembic migrations, not three, and the public demo is multi-tenant isolated rather than a
> shared dataset. The current component diagram is in `README.md`.

## Overview

TheNewHR is a single FastAPI service (`thenewhr.main:app`) with three user surfaces:

1. **HR Command Center** (React, `/#/hr/*`) – campaigns, candidates, assessment studio, communications, agent operations, settings.
2. **Candidate Portal** (React, `/#/portal/*`) – open roles, application form, dashboard, online examination room, text group-discussion room.
3. **Agent Operations Center** (`/#/hr/agents`) – live trace from the database: runs, tasks, retries, tool calls, checkpoints, evaluations and LangGraph node history.

The same process serves the built single-page application from `frontend/dist` and the JSON API under `/api`.
Without the frontend build, the root URL shows a short message and the API and `/api/docs` still work.

```
Browser (React + TanStack Query)
        │  Bearer JWT, JSON / multipart
        ▼
FastAPI routes (thenewhr/main.py) ── SSE /api/campaigns/{id}/events
        │
        ├── security.py      Argon2id passwords, HS256 JWT, HR/candidate guards, org isolation, audit trail
        ├── orchestration.py Campaign lifecycle services, AgentRun/Task execution, human reviews, reports, openings
        ├── agents.py        15 agents, registry, Recorder (tool calls + evaluation rows), bounded retries
        ├── workflow (LangGraph StateGraph) generate → verify → critic → revise → publish | reject
        ├── overview/read models for dashboard and operations views
        │
        ├── screening.py     ProofScreen (cited evidence) + SkillVerify (public sources)
        ├── questions.py     Role profiles, aptitude generators + independent solver, technical bank, coding problems
        ├── exams.py         Paper publishing, sessions, timer, autosave, submit, grading, regrade
        ├── sandbox.py       Subprocess code execution with limits
        ├── gd.py            Groups, text room, deterministic moderator, factual summary
        ├── comms.py         Templates, idempotent outbox, SMTP or simulated delivery, reply classification
        ├── evaluation.py    Future AGI local evaluators (fi.evals) + Observe spans when keys exist
        ├── privacy.py       Redaction of identity/PII lines and prompt-injection lines from analysis copies
        ├── documents.py     PDF / DOCX / TXT parsing, limits, ZIP safety
        └── db.py / models.py SQLAlchemy models (SQLite locally, PostgreSQL-compatible types)
```

## Data model (main tables)

* **Organisation and users:** `organizations`, `users`, `candidates`, `audit_events`.
* **Campaigns:** `campaigns`, `requirements`.
* **Applications:** `applications`, `resume_documents`, `evidence_records`, `public_source_observations`.
* **Assessments:** `assessment_blueprints`, `questions`, `question_versions`, `coding_test_cases`, `examinations`.
* **Examinations:** `examination_sessions`, `candidate_answers`, `assessment_results`, `coding_submissions`.
* **Group discussion:** `discussion_groups`, `discussion_members`, `discussion_sessions`, `discussion_transcripts`.
* **Human decisions:** `human_reviews`, `authorized_decisions`.
* **Communication:** `email_threads`, `email_messages`, `delivery_attempts`, `notifications`.
* **Agents and audit:** `agent_runs`, `agent_tasks`, `tool_calls`, `evaluation_results`, `workflow_checkpoints`.

All identifiers are application-generated strings with type prefixes. JSON fields store structured details.
Tables are created with `Base.metadata.create_all` on startup; there is no migration history yet.

## Campaign lifecycle

```
draft → accepting_applications → evidence_review → shortlisted → assessments_in_progress
      → final_review → awaiting_responses → completed
(any active state can be paused and resumed; any active state can be cancelled)
```

Applications arrive in `accepting_applications`. Running evidence review moves the campaign to
`evidence_review`; HR records shortlist decisions (`shortlist`, `hold`, `not_shortlisted`); the first
shortlist moves it to `shortlisted`. Generating and publishing papers, creating groups and authorizing
invitations move the campaign to `assessments_in_progress`. Compiling reports opens `final_review`.
Finalizing outcomes sends selection and closure messages once, records openings accounting and moves the
campaign to `awaiting_responses`; replies update offer status (`accepted_offers`, `declined_offers`).
HR completes or cancels the campaign explicitly. Completed and cancelled campaigns reject further
consequential actions.

## The 15 agents

| Agent | Responsibility |
| --- | --- |
| `supervisor` | Parses the natural-language objective into an editable plan, validates it, reports next best action and pending items |
| `application_intake` | Normalises applications, detects duplicates, parses documents, sends acknowledgement |
| `privacy` | Builds the analysis copy: removes identity, contact, education-only and instruction-like lines |
| `proofscreen` | Per-requirement evidence status with exact line citations and clarification questions |
| `skillverify` | Read-only public GitHub observation with hashed handles; never penalises missing work |
| `question_generator` | Generates aptitude, technical and coding questions; revises defective ones |
| `question_verifier` | Independently solves maths, recomputes keys, checks duplicates, runs reference solutions |
| `aptitude_examiner` | Publishes validated aptitude papers and owns examination sessions |
| `technical_examiner` | Publishes technical and coding papers |
| `coding_evaluation` | Runs candidate code against public and hidden tests in the sandbox |
| `group_discussion` | Creates neutral groups, moderates the text room, produces factual summaries |
| `evaluation` | Runs Future AGI local evaluations and records them |
| `critic` | Interprets verifier and evaluator results; decides publish, revise or reject |
| `communication` | Renders validated templates, sends through SMTP or simulated outbox, enforces idempotency |
| `response_monitoring` | Classifies replies, flags ambiguity, associates threads, creates one HR notification |

Agent work is recorded in `agent_runs` and `agent_tasks`, with tool calls in `tool_calls` and evaluation
rows in `evaluation_results`. Tasks retry up to a bounded limit; failures are stored and visible.

## Assessment generation workflow (LangGraph)

Trigger: `POST /api/campaigns/{id}/assessments/generate`.

```
generate_questions → verify_questions → critic_review ──publish──▶ publish_examination
                          ▲                   │
                          │                   ├──revise──▶ revise_questions ──┐
                          └───────────────────┘ (max 2 corrections)            │
                                              └──reject──▶ reject_examination   │
```

* State holds the blueprint, question specs, fault fixture flag, attempt count, correction log and node history.
* The verifier recalculates every aptitude answer independently, checks for duplicates and runs coding
  reference solutions against hidden tests.
* The critic evaluates validity through Future AGI local evaluators (`future_agi.local.equals`,
  `future_agi.local.contains`). A failed evaluation is a real gate: the paper is not published until the
  defect is corrected; after two corrections it is rejected with an audit record.
* Published papers are immutable. Generating again creates a new version. Regrading records history.
* The labelled **self-correction demo fixture** (`demo_fault: true`) deliberately corrupts one answer key
  before verification. It is marked `fixture: true` in the correction log and shown in the UI and Agent
  Operations. It is a demonstration of self-correction, not a real evaluation failure.

## Checkpoints and recovery

Each run persists checkpoints (`workflow_checkpoints`) for its nodes/actions. Re-running evidence review
is idempotent: evidence records are reused, no duplicates are created. Tests restart the app against the
same SQLite file and verify that runs, checkpoints and evidence remain consistent.

## Evidence review (ProofScreen + SkillVerify)

* Requirements come from required and preferred skills plus role requirements.
* Each résumé analysis copy is split into lines. A deterministic matcher credits a requirement only when
  a line shows an affirmative, concrete claim for that skill. Negative lines ("No SQL experience") are not
  credited. Word boundaries prevent Java from matching JavaScript; "C family" skills are distinct.
* Every credited quote is verified against the original with Future AGI's local `equals` evaluator and a
  secondary exact comparison. A changed or fabricated citation fails the check.
* Statuses: `evidence_found`, `partial_evidence`, `ambiguous_evidence`, `no_evidence`,
  `requires_clarification`. Missing evidence produces a clarification or an exception for human review,
  never an automatic rejection.
* SkillVerify records public source observations with a hashed handle, observed languages, limitations
  and retrieval time. Missing or unavailable public work is `not_provided` or `unavailable` and never
  changes résumé coverage.

## Communications and replies

* Templates validate required details before rendering (no unresolved `{placeholders}`).
* Outbox messages are idempotent by key. Without `SMTP_HOST`, messages are delivered to the labelled
  local simulated outbox (`provider=simulated`, status `delivered_simulated`). With SMTP, delivery is
  attempted over SMTP_SSL and failures are recorded.
* Replies are associated by `In-Reply-To`/`References` first, then sender email; subject matching alone is
  not used. Duplicate provider message IDs return `duplicate: true` without a second notification.
* Categories: `offer_acceptance`, `offer_decline`, `clarification_request`, `joining_date_query`,
  `compensation_query`, `reschedule_request`, `document_submission`, `withdrawal`, `ambiguous`, `other`.
  Low confidence or mixed signals produce `ambiguous` with a required human follow-up.

## Human oversight

* There is no candidate ranking, score cut-off, automatic shortlist, automatic rejection or automatic
  hiring. Objective scores are shown for human review with weights and missing-component status.
* Group discussion reports show factual participation; no emotion, accent or personality inference.
* Integrity events (e.g. tab hidden) are recorded for human review only and never auto-disqualify.
* Final selection requires `confirm: true`, a note of at least 8 characters and respects openings.
* Every consequential action writes an audit event.

## Frontend

React 18 + TypeScript + Vite 6 + Tailwind CSS 3 with TanStack Query. Hash-based routing keeps the
single-page app compatible with static hosting. Agent Operations subscribes to SSE
(`/api/campaigns/{id}/events?token=…`) and refreshes data when the server reports an update. The
candidate exam page uses the server's remaining time, resyncs periodically and auto-submits when the
server deadline passes. The code editor is a plain monospaced textarea with Tab support.

## Known architectural limits

* Deterministic local engine only; no external LLM is configured in this build.
* SQLite is the only tested database; `create_all` is used instead of migrations.
* The sandbox is process-level. Network isolation requires host permission for `unshare -n`; without it
  the result explicitly reports `network_isolated: false` with a note.
* Group discussion is text-only; WebRTC is not implemented.
