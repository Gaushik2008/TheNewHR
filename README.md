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
| `tests/` | pytest suite (33 tests) for the platform |
| `scripts/demo_end_to_end.py` | Drive a full 20-application synthetic campaign through the real HTTP API |
| `app.py`, `index.html`, `demo.py`, `test_app.py`, `evaluate_cases.py` | Original prototype and its tests (unchanged) |
| `docs/` | Architecture, evaluation report with real numbers, API reference, security, deployment, demo guide, audit and planning docs |

## Quick start

Use Python 3.10–3.12 and a fresh virtual environment.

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
* **Coding judge** – isolated subprocess sandbox (Python, JavaScript, C, C++, Java) with CPU, memory,
  file-size, wall-clock and output limits, custom-input runs, hidden test grading, no answer leakage.
  Network namespace isolation is attempted with `unshare -n`; when the host does not permit it the
  result says so explicitly.
* **Group discussion** – neutral groups, text room with a deterministic moderator, factual participation
  summary only (no emotion, accent or personality inference). Video/audio is not enabled.
* **Communications** – templates with required-detail validation, idempotent outbox, labelled simulated
  delivery (real SMTP when configured), deterministic reply classification with ambiguity handling,
  association by `In-Reply-To`/`References` then sender email, one HR notification per reply.
* **Agent Operations Center** – real runs, tasks, retries, tool calls, checkpoints, evaluations and
  LangGraph node history read from the database.
* **Human oversight** – no ranking, no automatic shortlist/rejection/hiring. Final selection and
  outcome emails require explicit confirmation, a written note and the openings limit.

## What is local, simulated or limited (accurate for this build)

* **AI model calls:** the default and tested mode is a deterministic local engine
  (`THENEWHR_LLM_PROVIDER=deterministic`). No external LLM is configured.
* **Future AGI:** local evaluation through the official `fi.evals` SDK is active and tested. Cloud
  Observe spans require `FI_API_KEY` and `FI_SECRET_KEY`, which are not set here, so cloud export is
  untested.
* **Email:** without `SMTP_HOST`, messages go to a clearly labelled simulated outbox. No real SMTP server
  was available for verification. Gmail/Graph/IMAP monitoring adapters are not configured; replies are
  simulated through the UI/API.
* **GitHub:** live GitHub fetching is attempted only when a handle is given and the network is available;
  in this environment handles are recorded and reported as `unavailable`. Public signals never affect
  coverage.
* **Coding sandbox:** process-level limits are active and verified. Network isolation depends on host
  privileges (`unshare -n` is not permitted in this test environment). Use a network-disabled container
  in production.
* **Group discussion:** text-only room. WebRTC media is not implemented.
* **Retention/erasure:** a retention helper exists; full legal erasure workflows are not exposed.
* **Frontend:** the code editor is a plain monospaced textarea with Tab support; Monaco is not bundled.
* **PostgreSQL:** SQLAlchemy models avoid SQLite-specific types, but only SQLite was tested.
* Use synthetic data only.

## Verification (observed on 2026-12-24, Python 3.10.12)

| Check | Result |
| --- | --- |
| `python3 -m pytest tests -q` | **33 passed, 0 failed** |
| `python3 -m unittest -v` (legacy prototype) | **15 tests OK** |
| `python3 evaluate_cases.py` (legacy extraction checks) | **12/12** (keyword baseline 6/12) |
| `frontend`: `npm run typecheck` and `npm run build` | clean, no errors |
| `scripts/demo_end_to_end.py` against live server | completed 20-application campaign; 98 evaluations (97 passed, 1 failed = the labelled fault fixture caught) |
| Browser check (local Chromium) | HR login, campaign workspace, candidate workspace, communications, agent operations, public openings, candidate apply, candidate login, exam start, autosave, group discussion page loaded without console errors |

Details, denominators and limits are in `docs/EVALUATION_REPORT.md` and `docs/TESTING.md`.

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

* `docs/ARCHITECTURE.md` – system design, agents, data flow, checkpoints
* `docs/EVALUATION_REPORT.md` – what was measured, with denominators and known limits
* `docs/TESTING.md` – test suites and how to run them
* `docs/API_REFERENCE.md` – HTTP API overview
* `docs/SECURITY_AND_PRIVACY.md` – controls and threat model
* `docs/DEPLOYMENT.md` – local, Docker and production notes
* `docs/DEMO_GUIDE.md` – judge walkthrough and Q&A
* `docs/FUTURE_AGI_INTEGRATION.md` – evaluators and Observe spans
* `docs/CODING_SANDBOX.md`, `docs/GROUP_DISCUSSION.md`, `docs/EMAIL_INTEGRATION.md`
* `docs/DEVELOPMENT_PROGRESS.md`, `docs/INITIAL_AUDIT.md`, `docs/REQUIREMENTS_MATRIX.md` – audit and planning records
