# TheNewHR

Future AGI Hacks · Track 03 · Hiring and people

TheNewHR is a multi-agent recruitment operations platform. HR creates a campaign from a natural-language
objective, collects applications, reviews résumé evidence with exact citations, runs validated online
assessments and coding problems, hosts group discussions, communicates with candidates, monitors replies
and makes every consequential decision with explicit human confirmation. Candidates have their own portal.

The repository also keeps the original localhost prototype (`app.py`, `index.html`, `demo.py`) unchanged.

## What is in this repository

| Path | Purpose |
| --- | --- |
| `thenewhr/` | FastAPI + SQLAlchemy platform, 15 agents, LangGraph assessment workflow, deterministic local engine, Future AGI local evaluators |
| `frontend/` | React + TypeScript + Vite + Tailwind UI: HR Command Center, Candidate Portal, Agent Operations Center |
| `tests/` | **142 pytest cases (140 passed, 2 skipped)** plus 15 legacy `unittest` cases and four Playwright suites (workflows, written answers, WebRTC, accessibility) |
| `scripts/benchmark.py`, `benchmarks/` | 1,430-case benchmark, datasets and results; `benchmarks/concurrency_isolation_results.json` holds the 5/10/20/50-visitor run |
| `migrations/` | Four Alembic migrations (SQLite and PostgreSQL), including durable usage counters and demo workspaces |
| `scripts/demo_end_to_end.py` | Drive a full 20-application synthetic campaign through the real HTTP API |
| `app.py`, `index.html`, `demo.py`, `test_app.py`, `evaluate_cases.py` | Original prototype and its tests (unchanged) |
| `docs/` | Architecture, evaluation report with real numbers, API reference, security, deployment, demo guide, audit and planning docs |

## Quick start

Use Python 3.11 (the version CI and the Docker image use) and a fresh virtual environment.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Optional: rebuild the frontend (a built copy is in frontend/dist)
cd frontend && npm install && npm run build && cd ..

bash scripts/run_local.sh
```

Open http://127.0.0.1:8080. API documentation is at http://127.0.0.1:8080/api/docs.

Demo accounts (synthetic organisation, seeded when `THENEWHR_DEMO_MODE=1`, the default):

* HR: `hr@thenewhr.local` / `demo1234` (also `recruiter@thenewhr.local` / `demo1234`)
* Candidates sign in with the email they applied with and the `NH-XXXXXX` reference they receive.

On first use open **Campaigns → New campaign**, describe the role in one paragraph, generate the plan with
the Supervisor Agent, review/edit it, create the campaign, activate it, and share `/#/portal/openings`.
To populate everything with synthetic data in one command:

```bash
PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080
```

The script prints only values read back from the API. A captured run is in `docs/demo_run_output.txt`.

## Architecture at a glance

```
                          Browser (React + Vite + Monaco, built into frontend/dist)
                                          |  same origin / HTTPS
                                          v
   Caddy (VM profile)  ->  FastAPI / Uvicorn (thenewhr.main)  ->  SQLAlchemy + Alembic
                                          |                         |
            +-------------+--------------+--------------+           v
            |             |              |              |     PostgreSQL (or SQLite locally)
        Agent layer   Assessments    Comms/email     Usage & tenant     - organizations (tenant boundary)
   (agents, planner,  (exams, rubric, (simulated     (durable atomic    - usage_counters / usage_leases
    workflow, LLM     coding, GD)      outbox/SMTP)   counters, leases, - demo_workspaces (isolated judges)
    hierarchy + FI)                                   kill switch)
                                          |
                                          +--> isolated judge worker (bubblewrap, no network/secrets/DB)
                                               only in the VM/Docker profile; disabled on managed hosts
```

Every business table carries `org_id`; all HR queries are scoped by the authenticated principal's organisation.

## Public hackathon demo — isolated per judge

`POST /api/auth/demo-login` (enabled only with `THENEWHR_PUBLIC_DEMO=1`) gives **each visitor a private,
isolated synthetic organisation** with its own recruiter account and a compact seeded dataset. Visitors never
share campaigns, candidates, assessments, messages or traces. A returning browser resumes the same workspace
via an httpOnly cookie or the `X-Demo-Token` header; workspaces expire and are purged, and a judge can reset
only their own workspace (`POST /api/demo/reset`). Workspace creation is throttled per address.

* **Free managed profile (A):** Render Free web service (`deploy/Dockerfile.cloud`, coding execution disabled)
  + Neon Free PostgreSQL, wired by the root [`render.yaml`](render.yaml). The original private Render +
  Render-Postgres blueprint is preserved at `deploy/render.private.yaml`.
* **Full profile (B):** one Linux VM, `docker-compose.prod.yml`, Caddy HTTPS, PostgreSQL and the isolated
  bubblewrap judge worker, via `deploy/ctl.sh`.

Never use the published local demo password on the internet. Full steps and the current free-tier comparison
are in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## What works (implemented and exercised)

* **Campaign planning and lifecycle** – natural-language objective → editable plan → draft → active →
  evidence review → assessments → final review → outcomes → completed, with pause/resume/cancel,
  audit trail, SSE updates and opening accounting.
* **Intake** – candidate portal application, manual upload, bulk CSV/ZIP, simulated email intake,
  PDF/DOCX/TXT parsing, duplicate detection, idempotent acknowledgements, accommodation requests.
* **ProofScreen** – requirement-by-requirement evidence status (`evidence_found`, `partial_evidence`,
  `ambiguous_evidence`, `no_evidence`, `requires_clarification`) with verbatim line citations checked by
  Future AGI's local `equals` evaluator. Java is not satisfied by JavaScript; negations are not credited.
* **SkillVerify** – read-only public GitHub observation with hashed handles; missing or unavailable
  public work is never penalised and never changes résumé coverage.
* **Assessment studio** – blueprints, deterministic aptitude generator with an independent solver,
  technical question bank, coding problems with hidden tests, question validation, immutable published
  papers, version history, and a LangGraph generate → verify → critic → revise → publish/reject loop
  bounded to two corrections. A labelled demo fixture injects one wrong answer key so judges can watch
  the verifier and critic catch it and the generator correct it.
* **Online examinations** – server-authoritative timer, per-candidate question and option shuffling,
  autosave, mark-for-review, idempotent submit, negative marking, partial credit, accommodation extra
  time, integrity events for human review only (never auto-disqualification), regrade history.
* **Coding judge** – Monaco editor; bubblewrap sandbox (Python, JavaScript, C, C++, Java) with network,
  filesystem, process, CPU, memory, file-size, wall-clock and output limits; custom-input runs; hidden
  test grading with no answer leakage; refuses to run when isolation cannot be verified.
* **Group discussion** – neutral groups, text room with a deterministic moderator, factual participation
  summary only (no emotion, accent or personality inference).
* **Communications** – templates with required-detail validation, idempotent outbox, labelled simulated
  delivery (real SMTP when configured), deterministic reply classification with ambiguity handling,
  association by `In-Reply-To`/`References` then sender email, one HR notification per reply.
* **Agent Operations Center** – real runs, tasks, retries, tool calls, checkpoints, evaluations and
  LangGraph node history read from the database.
* **Human oversight** – no ranking, no automatic shortlist/rejection/hiring. Final selection and
  outcome emails require explicit confirmation, a written note and the openings limit.
* **Durable usage protection** – request, session, tenant and global budgets are atomic rows in PostgreSQL
  (`thenewhr/usage.py`), so restarts, multiple workers and fresh tokens cannot reset or race past them:
  per-IP and per-account request rates, global/per-tenant daily model-call and token budgets, a durable
  concurrency lease for hosted calls, assessment/upload/active-campaign quotas, workspace-creation
  throttling, configurable daily reset hour, and a restart-safe administrator kill switch for hosted inference.
* **Isolated public demo** – one private synthetic organisation per judge (see above), with cross-tenant
  regression tests and safe TTL cleanup; the public demo forbids real email and administrator routes.

## What is local, simulated or limited (accurate on 2026-12-25)

* **AI model calls:** the default is the deterministic local engine. `THENEWHR_LLM_PROVIDER=nvidia_nim,ollama`
  turns on the model hierarchy in `docs/MODELS.md`: a primary hosted model for complex reasoning, a second
  hosted model for independent checks and failover, a fast one for routine text, and local `qwen3.5:4b` as the
  offline fallback. Other providers (`openai_compatible`, `groq`, `openrouter`, `anthropic`) still work.
  Measured live with local Ollama `qwen3.5:4b` and with NVIDIA-hosted Nemotron 3.5 Super 120B (primary) and
  Lightning 30B; Kimi K3.1 Pro and Nemotron 3 Ultra could not be reached with the project's key. Every result records which model answered,
  or that rules or a fallback did.
* **Supervisor autopilot:** "Let the Supervisor continue" runs routine stages and stops at every
  shortlist and selection decision. It is started by HR, not by events.
* **Future AGI:** Evaluate (local `fi.evals`) and Guard (the SDK's local scanners) run inside the
  workflow and are tested. Observe export is **cloud-verified with real keys**: 230 demonstration events were
  accepted on 2026-12-26 and the 7-span verification was re-run successfully on 2026-12-31
  (`verify-1798706367`, 7/7 spans accepted, guard active). See [docs/FUTURE_AGI_INTEGRATION.md](docs/FUTURE_AGI_INTEGRATION.md).
* **Email:** without credentials, mail goes to a labelled simulated outbox. The SMTP, Gmail, Microsoft
  Graph and IMAP adapters pass contract tests against fake servers; none has sent or read real mail.
* **GitHub:** live public lookup works (`THENEWHR_TEST_GITHUB=1`). Missing public work is never penalised.
* **Coding judge:** candidate code runs in a separate worker (bubblewrap, no network, no secrets, no
  database), for Python, JavaScript, C, C++ and Java. If isolation cannot be verified or the worker is
  unreachable, code is not run.
* **Group discussion:** text room, moderator and peer-to-peer audio/video. Verified with two browser
  contexts on one machine, not across networks.
* **Database:** SQLite locally; PostgreSQL with Alembic migrations passes the suite in CI.
* **Deployment:** local and Docker Compose; a free managed profile (Render + Neon, coding disabled) and a TLS-backed VM profile (full judge) are in [Deployment](docs/DEPLOYMENT.md). The managed blueprint is ready but **no public URL has been created or verified by the maintainer yet** — deployment needs the operator's Render/Neon account.
* **Interviews:** scheduling with conflict detection and time zones against a local mock calendar; no
  external calendar is contacted.
* **Written answers:** HR adds a question and a rubric in the Assessment studio; it is published in the next
  paper. Marks are suggested from the candidate's own sentences and count only after HR confirms them.
  Paraphrased answers are credited only when a model is available; otherwise they are flagged for a person.
* **Interface:** redesigned; accessible and responsive by automated checks, not tested with users.
* Use synthetic data only.

## Verification

**Final sprint re-check, 2026-12-31 (Python 3.11, this working tree):**

| Check | Result |
| --- | --- |
| `pytest tests --ignore=tests/browser` on SQLite | **140 passed, 2 skipped** (was 122; +12 durable-usage and +6 demo-isolation cases) |
| Same suite on PostgreSQL 16 (CI `postgres` profile, migrations tests deselected) | **138 passed, 2 skipped, 2 deselected**; `alembic upgrade head && alembic check` clean |
| Legacy `python -m unittest` and `python evaluate_cases.py` | **15 tests OK**; **12/12** ProofScreen cases |
| Real-HTTP public-demo smoke against PostgreSQL | **21/21 checks passed**: two judges get different orgs, cross-tenant reads 404, admin 403, cookie/header resume, self-reset, old-token invalidation |
| Concurrent judges (5/10/20/50) against one Uvicorn worker + PostgreSQL, deterministic inference, seeding off | **All sessions succeeded; 5/10/20/50 unique organisations; 0 errors and 0 5xx; cross-tenant access 404.** At 50: login p50 1.53 s / p95 2.68 s, read p50 1.03 s / p95 2.39 s (single worker, local Docker Postgres — not a production capacity claim). Raw: `benchmarks/concurrency_isolation_results.json` |
| Future AGI cloud verification | **7/7 spans accepted**, run `verify-1798706367` (2026-12-31); 230-event demo export verified 2026-12-26 |

**Earlier measured evidence (2026-12-25/27, preserved):**

| Check | Result |
| --- | --- |
| Browser: workflows / written answers / two-participant WebRTC / accessibility | **26/26** / **5/5** / **6/6** / **0 violations on 42 page×viewport audits** (CI `browser` job) |
| `scripts/benchmark.py`, 1,430 synthetic cases | **0 critical violations.** Blind held-out: planning **95% (57/60)** (post-fix open re-run 59/60), written answers **95.5% (107/112)**, reply classification **91.7% (110/120)** with **0 decisions confirmed without HR** |
| `scripts/benchmark_model.py`, real model `qwen3.5:4b` | Replies **98%** frozen / **96%** unseen; written answers **90%**; plans **24/40**; 4/4 injected faults repaired; **0** unsafe outputs |
| Docker Compose stack in CI | app, PostgreSQL and isolated judge worker: workflow, benchmark, restart/recovery, backup/restore and demo reset |
| GitHub Actions on `main` | **7 jobs**: backend, postgres, compose, browser, dependency-scan, frontend, hosted-demo — all green at `32d4d24` |

Benchmark numbers describe extraction, validation, scoring and isolation on synthetic/blind inputs, not hiring
accuracy, and the blind, post-fix and real-model sets are kept distinct in `docs/BENCHMARK_REPORT.md`.
The current weighted readiness self-assessment and its evidence are in
`docs/PRODUCTION_READINESS.md` and `docs/HACKATHON_SUBMISSION.md`; remaining gaps are listed there.
Screens before and after the redesign: `docs/screenshots/`.

## Production deployment

Prepared and verified locally and in CI; **not deployed**. One Linux VM, Docker Compose, Caddy for HTTPS:

```bash
sudo deploy/ctl.sh setup-server && deploy/ctl.sh init   # then set THENEWHR_DOMAIN in .env.production
deploy/ctl.sh deploy
```

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md), [docs/PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md)
and [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

## Hackathon

Future AGI Hacks, Track 03 (Hiring and people). Deadline, judging criteria, the submission checklist and
the "how the agent avoids hallucinating" paragraph are in `docs/HACKATHON_SUBMISSION.md`.

## Legacy prototype (`app.py`)

The original single-file prototype is preserved and still passes its tests. Its design and boundaries:

* ProofScreen extracts distinct terms from a fixed technical vocabulary in `app.py`. Use an affirmative
  requirements list. Each cited mention earns one coverage point. A zero means no eligible line. The
  scanner accepts lines beginning with supported verbs or Skills and skips common identity, contact,
  education, negative and instruction patterns. Unusual formats, aliases, ambiguous terms such as Go,
  mixed claims and negation can fool these rules. No photo processing, applicant ranking or automated selection.
* SkillVerify reads primary languages for up to 100 recently pushed, owned public GitHub repositories and
  excludes forks. An observed language cannot prove who wrote the code. Missing signals and network
  errors leave claims unverified. Handles go to GitHub. Local case records retain the signal, not the handle.
* CandidateLoop fits a TF-IDF logistic regression model on 22 short requests at startup. Low confidence
  requests trigger clarification. The model selects a draft category. Deterministic tools check 45-minute
  UTC intervals, suggest an opening, and check again on approval. Rescheduling replaces the old booking
  after approval. SQLite stores excerpts, activity, reservations and messages. Delete case releases its booking.
* Single-user localhost prototype. Anyone with local access can approve. Use synthetic data.

Reference commands for the legacy prototype: `python app.py` (serves the original `index.html`), then
`python -m unittest -v` and `python evaluate_cases.py`.

## Documentation

* `PROGRESS.md`, `docs/RELEASE_READINESS.md`, `docs/BASELINE_AUDIT.md` – status, scores and audit trail
* `docs/HACKATHON_SUBMISSION.md`, `docs/JUDGE_QA.md`, `docs/DEMO_SCRIPT.md`, `docs/DEMO_GUIDE.md` – submission and demo
* `docs/BENCHMARK_REPORT.md`, `docs/TESTING.md`, `docs/PERFORMANCE.md` – measured results
* `SECURITY.md`, `docs/PRIVACY.md`, `docs/FAIRNESS_REPORT.md` – controls, scan results and limits
* `docs/ARCHITECTURE.md`, `docs/API_REFERENCE.md`, `docs/DEPLOYMENT.md` – design, API and operations
* `docs/FUTURE_AGI_INTEGRATION.md`, `docs/CODING_SANDBOX.md`, `docs/GROUP_DISCUSSION.md`, `docs/EMAIL_INTEGRATION.md`
* Older planning records (`docs/DEVELOPMENT_PROGRESS.md`, `docs/INITIAL_AUDIT.md`, `docs/REQUIREMENTS_MATRIX.md`,
  `docs/EVALUATION_REPORT.md`, `docs/SECURITY_AND_PRIVACY.md`) predate these and are partly out of date.
