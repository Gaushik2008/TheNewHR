# API reference

Base path: `/api`. Interactive OpenAPI documentation: `/api/docs`.
Authentication: `Authorization: Bearer <token>` from `/api/auth/login` (HR user) or
`/api/auth/candidate-login` (candidate). Errors use `{"detail": "..."}` with 400/401/403/404/422.

## Public and auth

| Method | Path | Description |
| --- | --- | --- |
| GET | `/health` | Status, version, Future AGI local SDK availability, Observe configured, email mode, sandbox languages |
| POST | `/auth/login` | HR sign-in (`email`, `password`) → token, user |
| POST | `/auth/candidate-login` | Candidate sign-in (`email`, `reference`) → token, candidate |
| GET | `/auth/me` | Current principal |

## HR – overview and campaigns

| Method | Path | Description |
| --- | --- | --- |
| GET | `/overview` | Counts, active campaigns, recent runs, frontend feature flags |
| GET | `/campaigns` | List campaigns |
| POST | `/campaigns/parse` | Supervisor parses objective text → plan and validation errors |
| POST | `/campaigns` | Create campaign (draft) with validation |
| GET | `/campaigns/{id}` | Campaign workspace: campaign, counts, openings, next step, applications, runs, messages, notifications |
| PATCH | `/campaigns/{id}` | Edit a draft campaign |
| POST | `/campaigns/{id}/activate` | Activate campaign (accepting applications) |
| POST | `/campaigns/{id}/pause` | Pause, remembering the previous state |
| POST | `/campaigns/{id}/resume` | Resume to the previous state |
| POST | `/campaigns/{id}/cancel` | Cancel campaign |
| POST | `/campaigns/{id}/complete` | Complete campaign |
| GET | `/campaigns/{id}/advance` | Supervisor next-step advice from real state |
| POST | `/campaigns/{id}/evidence-review` | Run ProofScreen + SkillVerify for all applications (idempotent) |
| POST | `/campaigns/{id}/invitations` | Authorize assessment invitations (`confirm: true`), idempotent |
| POST | `/campaigns/{id}/final-review` | Compile reports and open final review |
| POST | `/campaigns/{id}/finalize` | Send authorized outcomes (`confirm: true`), enforce openings |
| GET | `/campaigns/{id}/events` | Server-Sent Events stream (`token` query param) |
| GET | `/campaigns/{id}/exceptions` | Pending exceptions (clarifications, unverified public work, etc.) |

## HR – applications

| Method | Path | Description |
| --- | --- | --- |
| GET | `/campaigns/{id}/applications` | Applications with coverage, status and assessment summaries |
| POST | `/campaigns/{id}/applications/upload` | Add application (form fields, optional PDF/DOCX/TXT file) |
| POST | `/campaigns/{id}/applications/bulk` | Bulk intake from CSV and/or ZIP (row-level results) |
| POST | `/campaigns/{id}/emails/intake` | Simulated recruitment-mailbox intake |
| GET | `/applications/{id}` | Candidate workspace: evidence, public evidence, components, sessions, coding, discussion, messages, notifications, reviews, audit |
| POST | `/applications/{id}/review` | Human review (`stage`: `evidence` or `final`; `decision`; `note`; final selection needs `confirm: true`) |
| POST | `/applications/{id}/accommodation` | Apply extra minutes to sessions (`extra_minutes`) |

## HR – assessments

| Method | Path | Description |
| --- | --- | --- |
| GET | `/campaigns/{id}/assessments` | Examinations with questions and keys, blueprints, analytics |
| POST | `/campaigns/{id}/assessments/generate` | Generate and validate a paper (`kind`: `aptitude` or `technical`; optional `demo_fault: true` labelled fixture) |
| GET | `/campaigns/{id}/question-bank` | Questions and version history |

## HR – group discussions

| Method | Path | Description |
| --- | --- | --- |
| POST | `/campaigns/{id}/gd-groups` | Create neutral groups from shortlisted candidates, schedule sessions, send invitations |
| GET | `/campaigns/{id}/gd-groups` | List groups with transcripts and factual summaries |
| POST | `/gd/{group_id}/end` | End a discussion session and produce the factual summary |

## HR – communications and notifications

| Method | Path | Description |
| --- | --- | --- |
| GET | `/campaigns/{id}/communications` | Outbox, inbox, notifications, email mode |
| POST | `/campaigns/{id}/emails/simulate-inbound` | Simulate a candidate reply (`from_email`, `subject`, `body`, optional `in_reply_to`, `provider_message_id`) |
| GET | `/notifications` | All notifications for the organisation |
| POST | `/notifications/{id}/read` | Mark notification as read |

## HR – agent operations

| Method | Path | Description |
| --- | --- | --- |
| GET | `/campaigns/{id}/agent-operations` | Runs with tasks, tool calls, checkpoints, evaluations; agent registry; check flags |
| GET | `/agents` | Agent registry |

## Candidate portal

| Method | Path | Description |
| --- | --- | --- |
| GET | `/portal/openings` | Public list of campaigns accepting applications |
| POST | `/portal/applications` | Apply (multipart form: `campaign_id`, `name`, `email`, optional `phone`, `institution`, `accommodations`, `github_handle`, `resume_text`, `resume` file) |
| GET | `/portal/dashboard` | Candidate applications, sessions, discussion groups, messages |
| GET | `/portal/applications/{id}` | Own application detail (candidate-safe fields only) |
| POST | `/portal/sessions/{id}/start` | Start session and start server timer |
| GET | `/portal/sessions/{id}` | Session state, questions (no keys or hidden tests), answers, receipt; auto-submits when expired |
| PUT | `/portal/sessions/{id}/answers` | Save answer (`question_id`, `answer`, `marked_for_review`) |
| POST | `/portal/sessions/{id}/submit` | Submit (idempotent) |
| POST | `/portal/sessions/{id}/integrity-events` | Log an integrity event for human review (`tab_hidden`, `window_blur`, `fullscreen_exit`, `paste`, `disconnect`, `reconnect`) |
| POST | `/portal/sessions/{id}/code/run` | Run code with candidate's own custom input only |
| POST | `/portal/sessions/{id}/code/submit` | Submit code against public and hidden tests |
| POST | `/portal/gd/{id}/join` | Join the text discussion room (opens the session) |
| GET | `/portal/gd/{id}` | Group transcript and factual summary |
| POST | `/portal/gd/{id}/messages` | Post a message (1–2000 characters) |
| POST | `/portal/gd/{id}/end` | End discussion (HR only) |

## Static frontend

`GET /`, `/portal`, `/portal/*`, `/app`, `/app/*` return `frontend/dist/index.html` when present; `/assets/*`
serves built assets. Routing inside the app is hash-based (`/#/hr/...`, `/#/portal/...`).


## Added 2026-12-25

| Method and path | Purpose |
| --- | --- |
| `GET /api/live` | Liveness probe, no dependencies |
| `POST /api/campaigns/{id}/advance` | Supervisor autopilot: run routine stages up to the next human decision |
| `POST /api/candidates/{id}/erase` | Erase a candidate's personal data (`{"confirm": true, "reason": "..."}`) |
| `POST /api/integrations/email/webhook` | Now requires the `X-Email-Webhook-Secret` header and a configured secret |

Sign-in endpoints return HTTP 429 with `Retry-After` after five failures in five minutes.

## Added 2026-12-25 (release candidate): written-answer questions

| Method and path | Who | Purpose |
| --- | --- | --- |
| `POST /api/campaigns/{id}/assessments/free-text-questions` | HR | Save a written-answer question with its rubric (`kind`, `text`, `rubric`). The rubric is validated. The question is added to every new paper of that kind. |
| `DELETE /api/campaigns/{id}/assessments/free-text-questions/{question_id}` | HR | Withdraw a saved question. Published papers do not change. |
| `GET /api/campaigns/{id}/free-text-reviews` | HR | Written answers with suggested marks per criterion, the quoted sentence for each credited key point, flags and review state. |
| `POST /api/exam-sessions/{session_id}/free-text/confirm` | HR | Confirm the marks (`confirm: true`, optional `scores` per question and criterion, `note`). A flagged answer needs explicit `scores`. The result becomes final. |

A paper with a written answer is graded as `needs_review`. Until HR confirms, the candidate sees no score,
the report marks the component `awaiting_review`, and final outcomes cannot be sent.
`GET /api/health` and `GET /api/llm/status` now report, per provider, `available` and `reason`, and overall
`execution` (`model` or `rules`), `active_model`, `fallback_reason`, `timeout_seconds` and `retries_per_provider`.

## Offer response (final pass)

`POST /api/notifications/{notification_id}/confirm-offer-response` with `{"status": "accepted" | "declined"}`. HR only. Records the
candidate's answer to an offer after HR has read the reply; allowed only for a candidate with an authorised final
selection; audited. Reading a reply never sets this by itself.
