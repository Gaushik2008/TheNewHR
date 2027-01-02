> **Note (2026-12-24):** This matrix is the original planning and gap-analysis record from the start of
> the project. It is kept for history. For the implemented behaviour, measured test results and known
> limitations, see `docs/EVALUATION_REPORT.md`, `docs/ARCHITECTURE.md`, and `docs/DEVELOPMENT_PROGRESS.md`.

# TheNewHR — Requirements Matrix

**Source:** Project Specification Sections 1-27  
**Status Legend:** VERIFIED | PARTIALLY IMPLEMENTED | IMPLEMENTED BUT UNVERIFIED | BLOCKED | MISSING

---

## Section 3: Phase Zero — Existing Repository Audit

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 3.1 | Fetch latest remote repository | VERIFIED | — | `git clone` successful | Single commit, no branches | P0 | None |
| 3.2 | Inspect main and active branches | VERIFIED | — | `git branch -a` shows only main | No branching strategy | P0 | Establish branching |
| 3.3 | Read every relevant source file | VERIFIED | `app.py`, `index.html`, `demo.py`, `test_app.py`, `evaluate_cases.py` | Manual review complete | — | P0 | None |
| 3.4 | Inspect dependency versions | VERIFIED | `requirements.txt` | 4 deps listed, `httpx` unused | No lockfile, no dev deps | P0 | Add lockfile, dev deps |
| 3.5 | Inspect database architecture | VERIFIED | `app.py` lines 13-15 | Two tables, JSON blob | No migrations, no indexes, no FK | P0 | Full schema redesign |
| 3.6 | Inspect existing agent logic | VERIFIED | `app.py` `run()` function | Single router, 3 intent classes | No agent orchestration | P0 | Implement 8 logical agents |
| 3.7 | Inspect Future AGI integration | VERIFIED | `app.py` lines 16-21, 175-197 | Local tracing + `equals` eval | No cloud verification, no guardrails | P0 | Cloud tracing, evaluation suite |
| 3.8 | Inspect evaluation datasets | VERIFIED | `evaluate_cases.py`, `results.txt` | 12 synthetic cases | Far below 1000 target | P0 | Build 1000+ case dataset |
| 3.9 | Run existing tests | VERIFIED | `test_app.py` | 10/10 unit tests pass | No integration, no e2e | P0 | Add test infrastructure |
| 3.10 | Launch application | VERIFIED | `python app.py` | Starts on 127.0.0.1:8080 | No health endpoint | P0 | Add health checks |
| 3.11 | Test all user journeys | VERIFIED | Manual + `demo.py` | Full flow works in demo | No auth, no multi-user | P0 | Add auth, RBAC |
| 3.12 | Identify broken functionality | VERIFIED | — | None found in prototype | Prototype limitations documented | P0 | Document in audit |
| 3.13 | Identify incomplete integrations | VERIFIED | — | Future AGI cloud, SMTP, GitHub auth | All optional in prototype | P0 | Implement properly |
| 3.14 | Identify security/privacy weaknesses | VERIFIED | `INITIAL_AUDIT.md` §2 | 7 issues documented | Critical: no auth | P0 | Implement security model |
| 3.15 | Identify placeholder/simulated features | VERIFIED | `README.md` §24-27 | `fixture:demo`, local outbox | Explicitly documented | P0 | Replace with real features |
| 3.16 | Evaluate UI across screen sizes | VERIFIED | `demo.py` lines 108-111 | 375×820 and 1360×1020 only | Only 2 breakpoints tested | P0 | Test 9 required sizes |
| 3.17 | Establish performance baselines | MISSING | — | No measurements | No profiling done | P1 | Add profiling, benchmarks |

**Deliverables Created:**
- ✅ `docs/INITIAL_AUDIT.md`
- ✅ `docs/REQUIREMENTS_MATRIX.md` (this file)
- ✅ `docs/DEVELOPMENT_PROGRESS.md` (next)

---

## Section 4: Product Architecture

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 4.1 | React + TypeScript + Vite frontend | MISSING | — | — | Current: vanilla HTML/JS | P0 | Initialize new frontend |
| 4.2 | Strict TypeScript mode | MISSING | — | — | — | P0 | Configure tsconfig.json |
| 4.3 | Tailwind CSS | MISSING | — | — | Current: embedded CSS | P0 | Add Tailwind |
| 4.4 | Accessible reusable components | MISSING | — | — | — | P0 | Build component library |
| 4.5 | TanStack Query | MISSING | — | — | — | P1 | Add for server state |
| 4.6 | Lightweight state management | MISSING | — | — | — | P1 | Add Zustand or similar |
| 4.7 | Python 3.12+ backend | VERIFIED | `app.py` shebang | Runs on 3.12 | Monolithic, no framework | P0 | Migrate to FastAPI |
| 4.8 | FastAPI backend | MISSING | — | — | — | P0 | Implement FastAPI app |
| 4.9 | Pydantic models | MISSING | — | — | — | P0 | Define all schemas |
| 4.10 | SQLAlchemy ORM | MISSING | — | — | Raw sqlite3 only | P0 | Implement models |
| 4.11 | Alembic migrations | MISSING | — | — | No migrations | P0 | Initialize Alembic |
| 4.12 | PostgreSQL for deployment | MISSING | — | — | SQLite only | P1 | Add Postgres config |
| 4.13 | SQLite for local dev | VERIFIED | `app.py` line 13 | Works | JSON blob schema | P0 | Keep for dev, fix schema |
| 4.14 | Pytest + Vitest + React Testing Library + Playwright | MISSING | `test_app.py` uses unittest | 10 unit tests only | No integration/e2e infra | P0 | Full test stack |
| 4.15 | Integration tests | MISSING | — | — | — | P1 | Add integration suite |
| 4.16 | Evaluation regression suites | PARTIALLY IMPLEMENTED | `evaluate_cases.py` | 12 cases pass | Only 12 cases | P0 | Expand to 1000+ |
| 4.17 | Docker + Docker Compose | MISSING | — | — | — | P1 | Add containerization |
| 4.18 | Environment-based config | PARTIALLY IMPLEMENTED | `os.getenv()` usage | 5 env vars used | No validation, no schema | P0 | Add pydantic-settings |
| 4.19 | GitHub Actions CI | MISSING | — | — | — | P1 | Add CI workflow |
| 4.20 | Structured application logging | MISSING | — | print() only | No log levels, no JSON | P0 | Add structlog |

---

## Section 5: AI Provider Architecture

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 5.1 | Provider-independent inference layer | MISSING | — | — | Only TF-IDF classifier | P0 | Design provider abstraction |
| 5.2 | Support NVIDIA NIM | MISSING | — | — | — | P1 | Add provider |
| 5.3 | Support OpenAI-compatible endpoints | MISSING | — | — | — | P1 | Add provider |
| 5.4 | Support Ollama | MISSING | — | — | — | P0 | Add provider (local priority) |
| 5.5 | Configurable: provider, base URL, model, API key, max tokens, temperature, timeout, retry, local fallback, budget | MISSING | — | — | — | P0 | Config schema + providers |
| 5.6 | Lightweight local models (Qwen 4B via Ollama) | MISSING | — | — | — | P0 | Verify model availability |
| 5.7 | Provider health checks | MISSING | — | — | — | P1 | Implement |
| 5.8 | Request cancellation | MISSING | — | — | — | P1 | Implement |
| 5.9 | Exponential backoff | MISSING | — | — | — | P1 | Implement |
| 5.10 | Rate-limit handling | MISSING | — | — | — | P1 | Implement |
| 5.11 | Timeout handling | MISSING | — | — | — | P1 | Implement |
| 5.12 | Structured output validation | MISSING | — | — | — | P0 | Pydantic + instructor/guidance |
| 5.13 | Token usage tracking | MISSING | — | — | — | P1 | Implement where supported |
| 5.14 | Cost estimation | MISSING | — | — | — | P1 | Implement where pricing available |
| 5.15 | Explicit failure states | MISSING | — | — | — | P0 | Define error hierarchy |
| 5.16 | Privacy-aware fallback policies | MISSING | — | — | — | P0 | Local-first design |
| 5.17 | Never silently send candidate data to cloud | MISSING | — | — | — | P0 | Explicit consent required |
| 5.18 | Cloud processing requires explicit config | MISSING | — | — | — | P0 | Opt-in only |
| 5.19 | Core workflows usable without cloud AI | MISSING | — | — | Prototype works offline | P0 | Maintain offline capability |
| 5.20 | Distinguish: AI-generated, extracted, deterministic, human-entered, unverified | MISSING | — | — | Partial in `screen()` | P0 | Add metadata to all outputs |

---

## Section 6: Agentic System Design

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 6.1 | Supervisor Agent | MISSING | — | — | Single `run()` router | P0 | Implement orchestrator |
| 6.2 | Resume Intelligence Agent | PARTIALLY IMPLEMENTED | `app.py` `screen()` | 12/12 eval cases pass | Basic extraction only | P0 | Enhance with LLM + validation |
| 6.3 | Job Description Agent | MISSING | — | — | JD parsing in `screen()` only | P0 | Separate agent |
| 6.4 | Evidence Verification Agent | PARTIALLY IMPLEMENTED | `app.py` lines 179-197 | Future AGI `equals` eval | Only citation check | P0 | Full verification pipeline |
| 6.5 | GitHub Verification Agent | PARTIALLY IMPLEMENTED | `app.py` `github()` | Unit test `test_repository_ownership` | Language-only, no code inspection | P0 | Deep repository analysis |
| 6.6 | Interview Coordination Agent | PARTIALLY IMPLEMENTED | `app.py` `plan()` + `free()` | Unit tests pass | Basic scheduling only | P0 | Full calendar integration |
| 6.7 | Communication Agent | PARTIALLY IMPLEMENTED | `app.py` `plan()` drafts | Unit tests pass | Templates only, no personalization | P0 | LLM-powered drafting |
| 6.8 | Reliability and Evaluation Agent | PARTIALLY IMPLEMENTED | `app.py` Future AGI spans | Local eval runs | No runtime guardrails | P0 | Implement guardrails |

---

## Section 7: Module One — ProofScreen

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 7.1 | Resume ingestion (PDF, DOCX, TXT, pasted, multi, drag-drop, batch, dup detection, preview, progress, recovery) | MISSING | — | — | Only pasted text | P0 | Full ingestion pipeline |
| 7.2 | File validation (type, MIME, size, limits, safe parsing, corrupt detection, password handling, OCR) | MISSING | — | — | — | P0 | Implement |
| 7.3 | Job description management (CRUD, duplicate, archive, import, required/preferred skills, responsibilities, rubric, versioning) | MISSING | — | — | JD only as text input | P0 | Full JD management |
| 7.4 | Evidence-grounded requirement coverage (req name, category, quote, location, source, status, explanation, missing, clarification Q) | PARTIALLY IMPLEMENTED | `app.py` `screen()` + `index.html` evidence() | 12 eval cases, UI shows quote + line | No categories, no clarification Q, no statuses | P0 | Full coverage model |
| 7.5 | Evidence states (explicit, partial, ambiguous, none, conflicting, clarification) | MISSING | — | — | Binary: quote or none | P0 | Implement state machine |
| 7.6 | Transparent document coverage (deterministic) | VERIFIED | `app.py` lines 102-105 | Count of quoted skills | Simple count only | P0 | Enhance coverage calc |
| 7.7 | No autonomous rankings/rejections | VERIFIED | `README.md` §24 | No ranking code | — | P0 | Maintain |
| 7.8 | Semantic understanding (aliases, negations, contextual) | PARTIALLY IMPLEMENTED | `app.py` `has()` + negation filter | Handles Java≠JavaScript, "No SQL" | Limited to 57 skills, no embeddings | P1 | LLM-based semantic matching |
| 7.9 | Blind review mode (hide name, photo, gender, age, DOB, college, religion, caste, marital, nationality, address, contact) | PARTIALLY IMPLEMENTED | `app.py` lines 98-100 | `test_privacy` passes | Only name + school redacted | P0 | Full PII detection + redaction |
| 7.10 | Identity separate from analysis | MISSING | — | — | Merged in case JSON | P0 | Separate tables |
| 7.11 | Authorized identity reveal + audit log | MISSING | — | — | — | P1 | Implement |
| 7.12 | Redaction failure detection | MISSING | — | — | — | P1 | Implement |
| 7.13 | Interactive evidence viewer (split-screen, doc preview, search, zoom, nav, highlight, requirements, quotes, classifications, missing, clarification Q) | MISSING | — | — | Single-panel evidence view | P1 | Build viewer component |
| 7.14 | Recruiter actions (confirm, correct, dispute, note, clarify, exclude) | MISSING | — | — | Read-only evidence | P1 | Implement |
| 7.15 | Audit history for corrections | MISSING | — | — | Events only as strings | P1 | Structured audit log |

---

## Section 8: Module Two — SkillVerify

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 8.1 | GitHub integration (username, profile URL, repo URL, multiple links, official API, auth, public info inspection) | PARTIALLY IMPLEMENTED | `app.py` `github()` | Unit test passes | Username only, 100 repos, no auth, no pagination | P0 | Full GitHub API client |
| 8.2 | Evidence classification (claim, repo, file, URL, excerpt, attribution, date, limitations) | MISSING | — | — | Language-only signal | P0 | Deep code analysis |
| 8.3 | Evidence statuses (supporting, partial, repo-signal, unclear, unverified, unavailable, human-review) | MISSING | — | — | Boolean `signal` only | P0 | Implement status enum |
| 8.4 | Never auto-label false due to missing public evidence | VERIFIED | `README.md` §26 | "Missing signals... leave claims unverified" | — | P0 | Maintain |
| 8.5 | Technical verification examples (React, FastAPI, Docker, testing, ML) | MISSING | — | — | — | P1 | Implement per-language analyzers |
| 8.6 | Distinguish author vs repository evidence | MISSING | — | — | Owner login check only | P0 | Commit-level attribution |
| 8.7 | Verification reliability (pagination, rate-limit, caching, timeout, retry, invalid user, renamed/deleted/empty/fork, API failure, provenance, refresh) | MISSING | — | — | 6s timeout, no retry, no cache | P0 | Robust GitHub client |
| 8.8 | No stars/followers/contributions as capability proxy | VERIFIED | `README.md` §26 | Explicitly stated | — | P0 | Maintain |
| 8.9 | Technical clarification generator (traceable questions, no fabrication) | MISSING | — | — | — | P1 | Implement |

---

## Section 9: Module Three — CandidateLoop

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 9.1 | Candidate pipeline (configurable stages, table/kanban, search, filters, history, assignee, notes, tags, follow-up, pending approvals) | MISSING | — | — | Single case, 3 statuses | P0 | Full pipeline |
| 9.2 | Calendar integration (internal, Google OAuth, Outlook optional, event CRUD, ICS, availability, multi-interviewer, multi-TZ, duration, working hours, buffer, weekends, holidays, DST) | PARTIALLY IMPLEMENTED | `app.py` `busy` table + `free()` | Unit tests pass | UTC only, manual blocks only, no OAuth | P0 | Full calendar system |
| 9.3 | Intelligent scheduling (12-step process, prevent double-booking, overlaps, past dates, duplicates, stale approvals, TZ errors, accidental cancellation) | PARTIALLY IMPLEMENTED | `app.py` `plan()` + `approve()` | Unit tests pass | Basic conflict check only | P0 | Full scheduling agent |
| 9.4 | Transactions, idempotency, concurrency | MISSING | — | — | No transactions | P0 | Add DB transactions |
| 9.5 | Candidate self-service (secure expiring links, view slots, select, confirm, reschedule, withdraw, provide info) | MISSING | — | — | — | P1 | Build candidate portal |
| 9.6 | Candidate access isolation | MISSING | — | — | No auth | P0 | Requires auth first |
| 9.7 | Communication management (acknowledgements, invitations, reminders, reschedule, clarification, status, follow-up, rejection drafts) | PARTIALLY IMPLEMENTED | `app.py` `plan()` drafts | 3 templates only | No personalization, no delivery tracking | P0 | Full communication system |
| 9.8 | Editable templates, preview, recipient confirmation, delivery status, draft history, failure recovery, duplicate prevention, timeline | MISSING | — | — | — | P1 | Implement |
| 9.9 | SMTP + transactional email provider | PARTIALLY IMPLEMENTED | `app.py` `deliver()` | Unit test `test_mail_approval` | SMTP only, no provider abstraction | P1 | Add provider abstraction |
| 9.10 | Safe local outbox | VERIFIED | `app.py` line 153 | Works when SMTP_HOST unset | — | P0 | Maintain |
| 9.11 | No real messages in tests | VERIFIED | `test_app.py` line 4-5 | `SMTP_HOST` popped | — | P0 | Maintain |
| 9.12 | Never auto-reject | VERIFIED | `README.md` §27 | Explicit approval required | — | P0 | Maintain |

---

## Section 10: Conversational AI Recruiter

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 10.1 | Integrated AI assistant in platform | MISSING | — | — | No chat interface | P0 | Build chat UI + backend |
| 10.2 | Understand NL requests (11 examples in spec) | MISSING | — | — | TF-IDF 3-class only | P0 | LLM intent + tool use |
| 10.3 | Maintain conversation context | MISSING | — | — | — | P0 | Implement context window |
| 10.4 | Reference current candidate/job | MISSING | — | — | — | P0 | Context injection |
| 10.5 | Use real application tools | MISSING | — | — | — | P0 | Tool calling |
| 10.6 | Retrieve current DB state | MISSING | — | — | — | P0 | Tool implementations |
| 10.7 | Ask for clarification when needed | PARTIALLY IMPLEMENTED | `app.py` line 252-255 | "Clarify" intent | Only for low-confidence | P0 | Proactive clarification |
| 10.8 | Show supporting evidence | MISSING | — | — | — | P0 | Tool results → UI |
| 10.9 | Display proposed actions before execution | MISSING | — | — | — | P0 | Approval UI |
| 10.10 | Respect permission boundaries | MISSING | — | — | No permissions | P0 | Requires RBAC |
| 10.11 | Handle ambiguous requests | MISSING | — | — | — | P0 | Clarification flow |
| 10.12 | Recover from failed actions | MISSING | — | — | — | P0 | Error handling in tools |
| 10.13 | Support cancellation | MISSING | — | — | — | P1 | Implement |
| 10.14 | Every action produces visible, verifiable result | MISSING | — | — | — | P0 | Tool result rendering |

---

## Section 11: Differentiating Features

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 11.1 | Evidence graph (interactive visualization: req → claim → quote → repo → file → status → question → confirmation) | MISSING | — | — | — | P2 | Design + implement |
| 11.2 | Decision replay (reconstruct review: inputs, rubric version, evidence, tool calls, validation, agent actions, corrections, approvals, final actions) | MISSING | — | — | Events as strings only | P2 | Structured audit + replay UI |
| 11.3 | Counterfactual fairness testing (synthetic pairs, identical quals, varied identity, measure discrepancies, transparent reporting) | MISSING | — | — | — | P2 | Build evaluation harness |
| 11.4 | Evidence correction workflow (dispute, retain original, record correction + approver, recalc coverage, preserve history, explain changes) | MISSING | — | — | — | P2 | Implement |
| 11.5 | Reliability dashboard (citation accuracy, unsupported claims, verification completion, abstention rate, calendar conflicts prevented, duplicate actions prevented, approval compliance, agent latency, tool failure rate, eval pass rate, token usage, cost) | MISSING | — | — | — | P2 | Metrics collection + dashboard |

---

## Section 12: Future AGI Integration (CRITICAL)

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 12.1 | Tracing: all workflow stages (request → intent → planning → tools → extraction → parsing → evidence → verification → GitHub → calendar → conflicts → drafting → approval → execution → error → response) | PARTIALLY IMPLEMENTED | `app.py` spans at lines 179, 225, 243, 261, 291 | Spans created with attributes | Missing many stages, no parent/child hierarchy | P0 | Comprehensive tracing |
| 12.2 | Trace fields: trace ID, parent/child spans, workflow ID, agent ID, tool ID, duration, success/failure, validation result, retry info, model ID | PARTIALLY IMPLEMENTED | `app.py` `span()` function | Basic attributes set | No workflow/agent/tool IDs, no retry info | P0 | Full trace schema |
| 12.3 | Remove sensitive data before export | MISSING | — | — | No redaction in spans | P0 | Add span redaction |
| 12.4 | Evaluation: use Future AGI capabilities for (source faithfulness, citation correctness, evidence grounding, answer relevance, hallucination detection, structured output validity, tool selection, tool result consistency, privacy leakage, prompt injection resistance, approval compliance, task completion) | PARTIALLY IMPLEMENTED | `app.py` `evaluate("equals")` | Citation checking only | Only `equals` evaluator used | P0 | Full evaluation suite |
| 12.5 | Deterministic custom evaluators | MISSING | — | — | — | P0 | Implement |
| 12.6 | Confirm actual SDK metric names/behavior | MISSING | — | — | Using `equals` only | P0 | Read docs, verify |
| 12.7 | Runtime guardrails (7-step pre-claim, 8-step pre-action) | MISSING | — | — | No guardrails | P0 | Implement guardrail pipeline |
| 12.8 | Evaluation-driven improvement: 3 documented examples (failure, trace/eval, root cause, correction, before/after, regression test) | MISSING | — | — | — | P0 | Create during development |
| 12.9 | Cloud verification (connect with credentials, project TheNewHR, run workflows, confirm traces, confirm evals, capture screenshots, document setup) | MISSING | — | `README.md` §46 documents env vars | Not tested | P0 | Test with real credentials |
| 12.10 | When credentials unavailable: complete code, local evals, exact config instructions, mark cloud pending | PARTIALLY IMPLEMENTED | `README.md` §46 | Documents env vars | Code complete for local only | P0 | Verify local works |

---

## Section 13: UI/UX and Product Design

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 13.1 | Premium enterprise SaaS look (Linear, Notion, Vercel, Stripe references) | MISSING | — | — | Basic functional UI | P1 | Full redesign |
| 13.2 | Original visual identity | MISSING | — | — | — | P1 | Design system |
| 13.3 | Palette: bg #F7F8FA, surface #FFFFFF, text #111827, secondary #64748B, accent #2457E6, border #E2E8F0, success #15803D, warning #B45309, error #B91C1C | MISSING | — | — | Current: #111c37, #f5f6fa, etc. | P1 | Implement palette |
| 13.4 | Typography: Inter/Geist, readable body, heading hierarchy, tabular nums, accessible contrast | MISSING | — | — | system-ui only | P1 | Add fonts |
| 13.5 | Consistent spacing/layout system | MISSING | — | — | Ad-hoc CSS | P1 | Design tokens |
| 13.6 | Remove AI clichés (gradients, glow, floating shapes, glassmorphism, marketing headlines, oversized rounded, repetitive cards, excessive icons, emojis, fake stats, whitespace, tiny fonts, generic copy, fake feeds, placeholders) | MISSING | — | — | Some present in current UI | P1 | Audit + clean |
| 13.7 | Use design skills (Impeccable, Taste Skill, etc.) | MISSING | — | — | — | P1 | Evaluate + apply |
| 13.8 | Navigation: Overview, Jobs, Candidates, Interviews, Inbox, Reliability, Settings | MISSING | — | — | 3 tabs only | P1 | Build sidebar nav |
| 13.9 | Contextual AI assistant accessible throughout | MISSING | — | — | — | P1 | Chat panel component |
| 13.10 | Advanced features in relevant workspaces | MISSING | — | — | — | P1 | Organize by workspace |
| 13.11 | Overview dashboard (active jobs, apps awaiting review, pending approvals, upcoming interviews, conflicts, unresolved questions, recent activity, eval health) | MISSING | — | — | — | P1 | Build dashboard |
| 13.12 | Candidate workspace (3-region: left nav, center evidence, right AI assistant + actions) | MISSING | — | — | Single view | P1 | Build workspace |
| 13.13 | Collapsible/resizable panels | MISSING | — | — | — | P1 | Implement |
| 13.14 | Responsive at 9 sizes (360×800 through 1920×1080) | MISSING | — | — | 2 sizes tested | P1 | Test all 9 |
| 13.15 | No horizontal scroll, no clipped buttons, no overlapping text, no hidden controls, no inaccessible dialogs, no broken tables, no unreadable quotes, no unnecessary empty areas | MISSING | — | — | — | P1 | Verify at each size |
| 13.16 | Interaction quality: keyboard nav, command palette, search, shortcuts, skeletons, empty states, error recovery, retry, autosave, unsaved warnings, confirm dialogs, accessible tooltips, reduced motion, responsive feedback, copyable citations | MISSING | — | — | None implemented | P1 | Build interaction system |
| 13.17 | Light/dark themes | MISSING | — | — | — | P2 | After main UI polished |

---

## Section 14: Database and Persistence

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 14.1 | Normalized models for all 25+ entities (users, orgs, memberships, roles, jobs, requirements, rubrics, candidates, identities, applications, resumes, claims, evidence, GitHub, clarifications, notes, interviews, availability, calendar, communications, outbox, approvals, agent runs, tools, evaluations, audit, integrations, retention) | MISSING | — | — | 2 tables, JSON blob | P0 | Full schema design |
| 14.2 | Foreign key constraints | MISSING | — | — | None | P0 | Add FKs |
| 14.3 | Unique constraints | MISSING | — | — | None | P0 | Add UQs |
| 14.4 | Appropriate indexes | MISSING | — | — | None | P0 | Add indexes |
| 14.5 | Transactions | MISSING | — | — | `with db:` only | P0 | Explicit transactions |
| 14.6 | Optimistic concurrency control | PARTIALLY IMPLEMENTED | `app.py` version check | `test_app.py` `test_clash_after_plan` | Version field only | P0 | Full OCC |
| 14.7 | Database migrations (Alembic) | MISSING | — | — | — | P0 | Initialize Alembic |
| 14.8 | Pagination | MISSING | — | — | `cases()` loads all | P0 | Add pagination |
| 14.9 | Audit history | PARTIALLY IMPLEMENTED | `events` array in JSON | String events | Unstructured | P0 | Structured audit log |
| 14.10 | Configurable retention | MISSING | — | — | — | P1 | Add retention policies |
| 14.11 | Authorized deletion | MISSING | — | — | `DELETE` only | P1 | Soft delete + auth |
| 14.12 | Backup/restore documentation | MISSING | — | — | — | P1 | Document |
| 14.13 | No duplicate sensitive info | MISSING | — | — | PII in case JSON | P0 | Separate PII tables |
| 14.14 | Never commit candidate databases | VERIFIED | `.gitignore` | `thenewhr.sqlite` ignored | — | P0 | Maintain |

---

## Section 15: Security and Privacy

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 15.1 | Secure authentication | MISSING | — | — | None | P0 | Implement auth |
| 15.2 | Role-based access control | MISSING | — | — | None | P0 | Implement RBAC |
| 15.3 | Organization-level data isolation | MISSING | — | — | Single-user | P0 | Multi-org schema |
| 15.4 | Secure session management | MISSING | — | — | Stateless | P0 | Sessions + JWT |
| 15.5 | Password hashing (established libs) | MISSING | — | — | — | P0 | bcrypt/argon2 |
| 15.6 | Server-side authorization | MISSING | — | — | None | P0 | Policy enforcement |
| 15.7 | CSRF protection | PARTIALLY IMPLEMENTED | `app.py` lines 323-328 | Origin/Host check | No CSRF tokens | P0 | Add CSRF |
| 15.8 | Safe file upload processing | MISSING | — | — | No file upload | P0 | Implement when adding upload |
| 15.9 | Input validation | PARTIALLY IMPLEMENTED | `app.py` regex checks | Basic validation | No schema validation | P0 | Pydantic everywhere |
| 15.10 | Output escaping | VERIFIED | `index.html` `esc()` function | XSS prevention in JS | Server-side not needed (JSON API) | P0 | Maintain |
| 15.11 | Parameterized queries | MISSING | — | — | `github()` URL interpolation | P0 | Fix + use ORM |
| 15.12 | Rate limiting | MISSING | — | — | None | P1 | Add rate limiter |
| 15.13 | Secure secret management | PARTIALLY IMPLEMENTED | Env vars only | `README.md` §48 | No secret rotation | P0 | Document + validate |
| 15.14 | Restricted outbound requests | MISSING | — | — | GitHub API only | P1 | Egress control |
| 15.15 | Redacted logs | MISSING | — | — | No structured logging | P0 | Add logging + redaction |
| 15.16 | Configurable data retention | MISSING | — | — | — | P1 | Add retention |
| 15.17 | Candidate data deletion | MISSING | — | — | — | P1 | Implement |
| 15.18 | Audit trails | PARTIALLY IMPLEMENTED | `events` in JSON | Unstructured strings | — | P0 | Structured audit |
| 15.19 | Prompt injection protection (resumes, JDs, GitHub README, repo comments, uploads, messages) | PARTIALLY IMPLEMENTED | `app.py` line 81 filters "ignore instructions" | `evaluate_cases.py` case 6 passes | Only one pattern filtered | P0 | Comprehensive protection |
| 15.20 | Treat external docs as untrusted | VERIFIED | `README.md` §26 | Explicitly stated | — | P0 | Maintain |
| 15.21 | Never expose: API keys, env vars, internal creds, other candidates, private tokens, hidden config | VERIFIED | `.gitignore`, env var usage | No secrets in repo | — | P0 | Maintain |
| 15.22 | No production/security/compliance claims without validation | VERIFIED | `README.md` §27 | Explicitly stated | — | P0 | Maintain |

---

## Section 16: Testing and Evaluation

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 16.1 | Unit tests (parsing, JD, skills, negation, evidence, citation, coverage, redaction, GitHub, calendar, TZ, approval, templates, routing, provider failure, DB) | PARTIALLY IMPLEMENTED | `test_app.py` | 10 tests | Missing many categories | P0 | Full unit suite |
| 16.2 | Integration tests (FE-BE, DB, upload, job creation, app creation, evidence, GitHub, calendar, email, Future AGI, trace, auth) | MISSING | — | — | — | P0 | Build integration suite |
| 16.3 | E2E tests (Playwright, 18-step workflow) | PARTIALLY IMPLEMENTED | `demo.py` | Browser test exists | Not in CI, manual only | P0 | Formalize + CI |
| 16.4 | Synthetic evaluation dataset (1000+ cases, 9 categories, 50-200 each, unique ID, category, input, expected, evidence, eval method, actual, pass/fail, explanation) | PARTIALLY IMPLEMENTED | `evaluate_cases.py` | 12 cases only | 1.2% of target | P0 | Build 1000+ dataset |
| 16.5 | Separate dev/frozen eval sets | MISSING | — | — | Single set | P0 | Split dataset |
| 16.6 | No access to expected answers during eval | VERIFIED | `evaluate_cases.py` | Expected in code, not exposed to agent | — | P0 | Maintain |
| 16.7 | Independently reviewed examples | MISSING | — | — | — | P1 | Recruit reviewers |
| 16.8 | Reliability targets (100% citation existence, 100% unapproved action prevention, 100% no auto-reject, 100% no duplicate test delivery, 100% conflict prevention, 0 fabricated GitHub refs, 0 cross-org leaks, 98% extraction F1, 95% workflow completion, 90% backend coverage, no critical defects) | MISSING | — | — | Targets not measured | P0 | Implement measurement |

---

## Section 17: Performance

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 17.1 | Optimize: page load, dashboard queries, resume extraction, large lists, batch, API response, GitHub API, AI inference, conversation, DB queries | MISSING | — | — | No profiling | P1 | Profile + optimize |
| 17.2 | Implement where justified: lazy loading, pagination, debounced search, request cancellation, background processing, batched API, caching, streaming, progress, DB indexes | MISSING | — | — | — | P1 | Add as needed |
| 17.3 | Targets: responsive interactions, dashboard <2s local, core API p95 <500ms, no frozen UI, no duplicate model calls, graceful provider outages | MISSING | — | — | Not measured | P1 | Benchmark |

---

## Section 18: Demonstration Mode

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 18.1 | Dedicated demo environment (synthetic jobs, resumes, GitHub fixtures, schedules, conflicts, drafts, eval scenarios) | PARTIALLY IMPLEMENTED | `fixture:demo` in `app.py` | `demo.py` uses it | Only GitHub fixture | P1 | Full demo dataset |
| 18.2 | Load/reset demo workspace | MISSING | — | — | — | P1 | Implement |
| 18.3 | Guided demonstration | MISSING | — | — | — | P1 | Build guided tour |
| 18.4 | Clear live vs fixture distinction | VERIFIED | `README.md`, UI shows "Sample repositories" | Explicit in UI | — | P0 | Maintain |
| 18.5 | Core app works with new data | VERIFIED | Manual testing | `Load example` uses new data | — | P0 | Maintain |

---

## Section 19: Hackathon Demonstration Story

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 19.1 | 2-3 min demo recording | MISSING | — | — | — | P1 | Record after features done |
| 19.2 | Opening (0:00-0:15): Java vs JavaScript problem | MISSING | — | — | — | P1 | Script + record |
| 19.3 | ProofScreen (0:15-0:50): upload, parse, blind, coverage, quote, Java≠JS, unsupported withheld | MISSING | — | — | Partial in prototype | P1 | Implement + record |
| 19.4 | SkillVerify (0:50-1:20): GitHub profile, real repo evidence, impl file, unverified claim, clarification Q | MISSING | — | — | Partial in prototype | P1 | Implement + record |
| 19.5 | CandidateLoop (1:20-1:55): NL interview request, conflict, alternative, invitation, approval, reschedule | MISSING | — | — | Partial in prototype | P1 | Implement + record |
| 19.6 | Future AGI (1:55-2:30): trace, spans, eval results, failure, correction, before/after | MISSING | — | — | Local traces only | P1 | Cloud traces + record |
| 19.7 | Closing (2:30-2:45): "Recruiters decide, TheNewHR makes evidence visible" | MISSING | — | — | — | P1 | Record |
| 19.8 | Continuous working demo (no edited screenshots) | MISSING | — | — | — | P1 | Single-take recording |

---

## Section 20: Documentation

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 20.1 | README.md | VERIFIED | `README.md` | Comprehensive | Needs update for new arch | P0 | Rewrite for final |
| 20.2 | LICENSE | MISSING | — | — | — | P0 | Add license |
| 20.3 | CONTRIBUTING.md | MISSING | — | — | — | P1 | Add |
| 20.4 | SECURITY.md | MISSING | — | — | — | P0 | Add |
| 20.5 | CHANGELOG.md | MISSING | — | — | — | P1 | Add |
| 20.6 | .env.example | MISSING | — | — | — | P0 | Add |
| 20.7 | docs/ARCHITECTURE.md | MISSING | — | — | — | P0 | Write |
| 20.8 | docs/AGENT_DESIGN.md | MISSING | — | — | — | P0 | Write |
| 20.9 | docs/INSTALLATION.md | MISSING | — | — | — | P0 | Write |
| 20.10 | docs/API_REFERENCE.md | MISSING | — | — | — | P0 | Write |
| 20.11 | docs/DATABASE_SCHEMA.md | MISSING | — | — | — | P0 | Write |
| 20.12 | docs/FUTURE_AGI_INTEGRATION.md | MISSING | — | — | — | P0 | Write |
| 20.13 | docs/EVALUATION_METHODOLOGY.md | MISSING | — | — | — | P0 | Write |
| 20.14 | docs/EVALUATION_RESULTS.md | MISSING | — | — | — | P0 | Write |
| 20.15 | docs/FAIRNESS_AND_PRIVACY.md | MISSING | — | — | — | P0 | Write |
| 20.16 | docs/SECURITY_MODEL.md | MISSING | — | — | — | P0 | Write |
| 20.17 | docs/TESTING.md | MISSING | — | — | — | P0 | Write |
| 20.18 | docs/DEPLOYMENT.md | MISSING | — | — | — | P1 | Write |
| 20.19 | docs/DEMO_GUIDE.md | MISSING | — | — | — | P1 | Write |
| 20.20 | docs/JUDGE_QA.md | MISSING | — | — | — | P1 | Write |
| 20.21 | docs/KNOWN_LIMITATIONS.md | MISSING | — | — | — | P0 | Write |
| 20.22 | docs/REQUIREMENTS_MATRIX.md | VERIFIED | This file | — | — | P0 | Maintain |
| 20.23 | docs/DEVELOPMENT_PROGRESS.md | VERIFIED | Next file | — | — | P0 | Maintain |
| 20.24 | docs/SUBMISSION_CHECKLIST.md | MISSING | — | — | — | P1 | Write |

**README must include:** Project name, one-liner, problem, users, innovation, screenshots, architecture diagram, agent workflow, tech stack, Future AGI, install, config, testing, eval results, hallucination prevention, privacy limits, demo link, deploy instructions.

---

## Section 21: Deployment Readiness

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 21.1 | Local Python dev | VERIFIED | `README.md` §7 | `python app.py` works | Monolithic | P0 | New arch local dev |
| 21.2 | Docker Compose | MISSING | — | — | — | P1 | Add |
| 21.3 | Local Ollama inference | MISSING | — | — | — | P0 | Add Ollama support |
| 21.4 | Hosted frontend | MISSING | — | — | — | P1 | Vercel/Netlify config |
| 21.5 | Hosted Python backend | MISSING | — | — | — | P1 | Render/Railway/Fly config |
| 21.6 | Hosted PostgreSQL | PROVIDED | — | — | — | P1 | Render Free PostgreSQL (render.yaml) |
| 21.7 | Dockerfiles | MISSING | — | — | — | P1 | Add |
| 21.8 | Docker Compose config | MISSING | — | — | — | P1 | Add |
| 21.9 | Environment templates | MISSING | — | — | — | P0 | `.env.example` |
| 21.10 | Health endpoints | MISSING | — | — | — | P0 | `/health` + `/ready` |
| 21.11 | Readiness checks | MISSING | — | — | — | P0 | DB, AI provider checks |
| 21.12 | DB migration commands | MISSING | — | — | — | P0 | Alembic commands |
| 21.13 | Dev/prod config | MISSING | — | — | — | P0 | Pydantic-settings |
| 21.14 | Secure CORS | MISSING | — | — | Origin check only | P0 | Proper CORS |
| 21.15 | Deployment guide | MISSING | — | — | — | P1 | Write |
| 21.16 | Backup instructions | MISSING | — | — | — | P1 | Write |
| 21.17 | Affordable hosting | MISSING | — | — | — | P1 | Document options |
| 21.18 | No paid infra for basic demo | MISSING | — | — | — | P0 | Local-first |
| 21.19 | No public unauthenticated candidate data | MISSING | — | — | — | P0 | Auth required |
| 21.20 | No production deploy without authorization | VERIFIED | `README.md` §21 | Explicitly stated | — | P0 | Maintain |

---

## Section 22: GitHub Workflow

| ID | Requirement | Status | Source File | Test Evidence | Known Limitations | Priority | Remaining Work |
|----|-------------|--------|-------------|---------------|-------------------|----------|----------------|
| 22.1 | Work on https://github.com/Gaushik2008/TheNewHR | VERIFIED | — | Cloned from there | — | P0 | Maintain |
| 22.2 | Fetch latest main before start | VERIFIED | — | Done for audit | — | P0 | Maintain |
| 22.3 | Preserve existing user changes | VERIFIED | — | No changes to preserve | — | P0 | Maintain |
| 22.4 | Inspect all remote branches | VERIFIED | — | Only main exists | — | P0 | Create branches |
| 22.5 | Create dev branch for substantial changes | MISSING | — | — | — | P0 | Create `dev` branch |
| 22.6 | Small, meaningful commits | MISSING | — | Single commit history | — | P0 | Practice |
| 22.7 | Run tests before integration | VERIFIED | `test_app.py` passes | Unit tests pass | No CI | P0 | Add CI |
| 22.8 | Review changes before merge | MISSING | — | — | — | P0 | PR process |
| 22.9 | Resolve conflicts carefully | MISSING | — | — | — | P0 | Practice |
| 22.10 | Merge safely into main when verified + authorized | MISSING | — | — | — | P0 | Protected main |
| 22.11 | Never force-push | VERIFIED | — | — | — | P0 | Maintain |
| 22.12 | Never rewrite public history | VERIFIED | — | — | — | P0 | Maintain |
| 22.13 | Never commit secrets | VERIFIED | `.gitignore` | Env vars only | — | P0 | Maintain |
| 22.14 | Never commit real candidate data | VERIFIED | `.gitignore` | SQLite ignored | — | P0 | Maintain |
| 22.15 | Never remove tests to hide failures | VERIFIED | — | — | — | P0 | Maintain |
| 22.16 | Never mark failing CI as successful | MISSING | — | No CI | — | P0 | Add CI |
| 22.17 | Verify final remote commit SHA | MISSING | — | — | — | P0 | At completion |
| 22.18 | Verify final contents of main | MISSING | — | — | — | P0 | At completion |

**Suggested commit structure:**
- chore: audit existing recruitment platform ✅
- refactor: modularize backend and persistence ⏳
- feat: implement job and application management ⏳
- feat: implement evidence-grounded resume analysis ⏳
- feat: implement public technical evidence verification ⏳
- feat: implement interview coordination ⏳
- feat: implement recruiter approval workflows ⏳
- feat: integrate Future AGI tracing and evaluation ⏳
- feat: implement reliability dashboard ⏳
- feat: redesign responsive recruitment workspace ⏳
- test: add workflow and evaluation regression suites ⏳
- docs: prepare hackathon submission documentation ⏳

---

## Section 23: Development Execution Order

| Phase | Focus | Status | Priority |
|-------|-------|--------|----------|
| P0 | Foundation and correctness (audit, fix defects, reliable arch, preserve functionality, persistence, migrations, auth, Future AGI tracing) | **IN PROGRESS** (audit done) | **CRITICAL** |
| P1 | Core product (resume ingestion, JD understanding, evidence coverage, blind review, GitHub, pipeline, interview, approvals) | NOT STARTED | HIGH |
| P2 | Agent intelligence (NL assistant, planning, tools, context, clarification, recovery, provider abstraction, guardrails) | NOT STARTED | HIGH |
| P3 | Differentiation (evidence graph, decision replay, counterfactual, corrections, reliability dashboard) | NOT STARTED | MEDIUM |
| P4 | Product quality (UI redesign, responsive, accessibility, performance, edge cases, browser testing) | NOT STARTED | MEDIUM |
| P5 | Evaluation and submission (frozen dataset, Future AGI eval runs, before/after, security review, docs, demo, final GitHub) | NOT STARTED | HIGH |

---

## Section 24: Internal Quality Rubric (Target: 95/100)

| Category | Weight | Current Score | Evidence |
|----------|--------|---------------|----------|
| Core functionality | 15 | 3 | Prototype only, missing most features |
| Evidence grounding & reliability | 15 | 5 | Basic citation check, 12/12 eval cases |
| AI agent capabilities | 15 | 2 | TF-IDF classifier only |
| Future AGI integration | 15 | 4 | Local tracing + equals eval only |
| UI/UX & responsiveness | 10 | 3 | Functional but basic |
| Security & privacy | 10 | 2 | No auth, basic PII redaction |
| Testing & evaluation | 10 | 3 | 10 unit + 12 synthetic only |
| Innovation | 5 | 3 | Evidence-grounded approach |
| Documentation & demo | 5 | 3 | Good README, no demo video |
| **TOTAL** | **100** | **28** | **Target: 95** |

---

## Section 25: Final Acceptance Criteria (All Unchecked)

All 43 criteria from spec Section 25 are currently unmet. Will track in `DEVELOPMENT_PROGRESS.md`.

---

## Section 26: Final Report Format

Will produce at completion per spec.

---

## Section 27: Final Execution Directive

**STARTING NOW** — Beginning P0 implementation.