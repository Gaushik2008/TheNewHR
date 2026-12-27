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
| `tests/` | pytest suite (61 tests) and three Playwright suites (workflows, WebRTC, accessibility) |
| `scripts/benchmark.py`, `benchmarks/` | 1,070-case benchmark, datasets and results |
| `migrations/` | Alembic migrations (SQLite and PostgreSQL) |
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

## Public hackathon demo

For a public synthetic demonstration, use the Render blueprint in `render.yaml` (coding execution disabled),
or the full Docker Compose VM deployment with HTTPS and an isolated judge. Initialize a private HR password;
never use the published local demo account on the internet. See [deployment steps](docs/DEPLOYMENT.md).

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
  workflow and are tested. Observe export needs `FI_API_KEY` and `FI_SECRET_KEY` and has never been run.
* **Email:** without credentials, mail goes to a labelled simulated outbox. The SMTP, Gmail, Microsoft
  Graph and IMAP adapters pass contract tests against fake servers; none has sent or read real mail.
* **GitHub:** live public lookup works (`THENEWHR_TEST_GITHUB=1`). Missing public work is never penalised.
* **Coding judge:** candidate code runs in a separate worker (bubblewrap, no network, no secrets, no
  database), for Python, JavaScript, C, C++ and Java. If isolation cannot be verified or the worker is
  unreachable, code is not run.
* **Group discussion:** text room, moderator and peer-to-peer audio/video. Verified with two browser
  contexts on one machine, not across networks.
* **Database:** SQLite locally; PostgreSQL with Alembic migrations passes the suite in CI.
* **Deployment:** local and Docker Compose; public demo configurations for Render and a TLS-backed VM are in [Deployment](docs/DEPLOYMENT.md). No public URL has been verified.
* **Interviews:** scheduling with conflict detection and time zones against a local mock calendar; no
  external calendar is contacted.
* **Written answers:** HR adds a question and a rubric in the Assessment studio; it is published in the next
  paper. Marks are suggested from the candidate's own sentences and count only after HR confirms them.
  Paraphrased answers are credited only when a model is available; otherwise they are flagged for a person.
* **Interface:** redesigned; accessible and responsive by automated checks, not tested with users.
* Use synthetic data only.

## Verification (observed on 2026-12-25, Python 3.11)

| Check | Result |
| --- | --- |
| `python3 -m pytest tests --ignore=tests/browser` | **88 passed, 2 skipped** (live Ollama and GitHub, opt-in) |
| Browser: workflows / written answers / two-participant WebRTC / accessibility | **26/26** / **5/5** / **6/6** / **0 violations on 42 checks** |
| `scripts/benchmark.py`, 1,430 synthetic cases | **0 critical violations.** Held-out: evidence 98%, questions, coding, privacy, orchestration 100%, free-text scoring 90%, replies 73–74% with rules only |
| `scripts/benchmark_model.py`, real model `qwen3.5:4b` | Replies **98%** (frozen held-out) and **96%** (unseen; target 98%); written answers **90%** (target 95%); model plans match the requested rounds in **24/40**; 4/4 injected faults repaired; **0** unsafe outputs |
| Docker Compose stack in CI | app, PostgreSQL and isolated judge worker: workflow, benchmark, restart and persistence |
| GitHub Actions | backend, postgres, compose, browser, dependency-scan, frontend |

Benchmark numbers describe extraction, validation, scoring and isolation on synthetic inputs, not hiring
accuracy. Readiness is assessed at about 7.9/10 in `docs/RELEASE_READINESS.md`, with the gaps listed.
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
* CandidateLoop fits a TF-IDF logistic regression model on 21 short requests at startup. Low confidence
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
