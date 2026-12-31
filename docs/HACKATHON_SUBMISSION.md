# Hackathon submission — Future AGI Hacks

Source: the official page and participant guide, read on 2026-12-25.
<https://spaces.geekroom.co.in/hackathons/future-agi-hacks>

| Item | Value |
| --- | --- |
| Track | 03 · Hiring and people |
| Registration closes | 31 December 2026, 11:59 PM IST |
| **Submission deadline** | **7 January 2027, 11:59 PM IST**, from the Spaces dashboard |
| Round 1 / final | 9–10 January / 16 January 2027 |
| Team size | 1–4 |

## Judging criteria (official) and where TheNewHR stands

| Criterion | Weight | Evidence today | Gap |
| --- | ---: | --- | --- |
| Real problem, real value | 25% | Recruiters lose hours to screening, scheduling and follow-ups; the platform automates those between two human decisions | No recruiter has used it; no user interviews |
| Works live | 25% | End-to-end demo script, 26-step browser suite, two-browser discussion room, Docker image verified in CI; **per-judge isolated demo workspaces verified over real HTTP and under 5/10/20/50 concurrent visitors (0 errors, unique orgs)** | No public URL yet (Render+Neon blueprint ready); hosted model optional, deterministic engine is the default |
| Doesn't hallucinate | 25% | See the paragraph below; 1,430-case benchmark with 0 critical violations | Technical multiple-choice answers have no independent solver |
| Agent design | 25% | Model-selected plans from a typed catalog, tools, memory, checkpoints, feedback-driven retry, human gates | Autopilot is started by a button, not by events |
| Bonus: Future AGI tracing and evals shown in the demo | +10 | Evals: local `fi.evals` checks and guard scanners run in the workflow; **Observe cloud export verified with real keys (230 events 2026-12-26; 7/7 spans 2026-12-31)** | Dashboard screenshots still to capture; dashboard filtering is by run/campaign id |

## How the agent avoids hallucinating (the required paragraph)

TheNewHR never lets a model's statement stand on its own. Every résumé claim it credits carries the
exact line it came from, and the citation is checked verbatim (77 of 77 in the benchmark); a claim
without a line is reported as "no evidence found" or "requires clarification", never guessed. Generated
aptitude questions are solved a second time by an independent solver before publication, and a paper
with a wrong answer key is rejected, corrected and re-verified, which the demo shows with a labelled
injected fault. A model-written plan is only a selection from a fixed catalog of tools and is validated
before it runs; a model's reading of an email must quote the email word for word; and when a model's
answer fails validation the reason is sent back once, after which a deterministic fallback takes over
and is labelled as such. Text from candidates is screened by Future AGI guard scanners before any model
sees it. No agent can shortlist, rank, reject or select: those steps wait for a person.

## Submission checklist

- [x] Public GitHub repository with a README — <https://github.com/Gaushik2008/TheNewHR>
- [x] Setup steps another team can follow — README quick start, `docs/DEPLOYMENT.md`, CI proves them
- [ ] **2–3 minute demo video** — not recorded (needs a person; shot list in `docs/DEMO_SCRIPT.md`)
- [x] Track, stack and problem — this file and the README
- [ ] **Screenshots of Future AGI traces and evals** — product screenshots are in `docs/screenshots/after`
      (including the Observability page); Future AGI dashboard traces need keys
- [x] One paragraph on avoiding hallucination — above
- [ ] Registration on Spaces and submission from the dashboard — must be done by the team

## To earn the tracing bonus

1. Create a Future AGI account and copy the API key and secret key.
2. `export FI_API_KEY=... FI_SECRET_KEY=...`, run `PYTHONPATH=. python3 scripts/verify_future_agi_cloud.py`,
   then start the app. The Observability page shows "Cloud export is on".
3. Run `PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080`.
4. Screenshot one full run in the Future AGI dashboard and the Evaluations page in the app.

Cloud export **has now been run and verified** from this repository with the project's keys: 230/230 demo
events accepted on 2026-12-26 and the 7-span verifier passed again on 2026-12-31 (`verify-1798706367`).
Re-run step 2 with your own keys if you use a different Future AGI project.
The guide also asks for "one thing you fixed because a trace or eval showed it was wrong": the benchmark
history in `docs/BENCHMARK_REPORT.md` lists several real ones (for example the "boom" error misreported
as a memory limit, and invalid plans reported as valid). The 2026-12-31 sprint additionally fixed the
restart-sensitive in-memory usage counters and the shared public-demo workspace after the isolation review.


---

# Submission content (prepared 2026-12-26, `main` after the final pass)

All figures are measured and reproducible from this repository; sources are named. Synthetic data throughout.

## Tagline

**TheNewHR: recruitment agents that quote their evidence and leave every decision to a person.**

## Problem

Recruiters spend most of a hiring round on work that is not judgement: reading résumés against requirements,
writing tests, marking them, chasing replies. Tools that automate this with a language model tend to invent
skills, mark wrongly and decide silently. In hiring, one invented fact or one unreviewed decision harms a person.

## Solution

A Supervisor agent turns one sentence from HR into a validated plan and runs specialised agents between two
human decisions (shortlist and final selection). Every claim, mark and reading an agent produces carries the
exact text it rests on, is checked by something other than the model that produced it, and is only a suggestion
until a person confirms it.

## Technical architecture

```mermaid
flowchart TB
  subgraph Browser
    HR[HR console] --- CP[Candidate portal]
  end
  HR & CP --> API[FastAPI application]
  API --> SUP[Supervisor: plan, validate, run, checkpoint]
  SUP --> AG[Agents and tools]
  AG --> RULES[Deterministic checks: verbatim quotes, independent solver, plan validation, mark calculation]
  AG --> LLM[Model router]
  LLM -->|personal data minimised| NIM[NVIDIA NIM: Super 120B primary, Lightning 30B verifier and routine]
  LLM -.-> OLL[Ollama qwen3.5:4b, offline]
  API --> DB[(PostgreSQL or SQLite)]
  API -->|job token| JUDGE[Isolated judge: bubblewrap, no network, no database]
  API --> FAGI[Future AGI: Evaluate, Guard local; Observe export with keys]
  API --> GATE{{Human gates: shortlist, final decision, marks, offer response}}
```

## Multi-agent workflow

```mermaid
flowchart LR
  O[HR objective] --> S[Supervisor plan]
  S --> R[Requirements] --> P[Privacy screen] --> E[ProofScreen: evidence with quotes] --> SV[Skill verification]
  SV --> G1{{HR shortlist}}
  G1 --> Q[Question generation] --> V[Independent solver] --> C[Critic]
  C -->|wrong key: reject, correct, re-verify| Q
  C --> A[Aptitude, technical, coding, written answers]
  A --> EV[Evaluation: rules compute marks] --> G2{{HR confirms marks and final decision}}
  G2 --> M[Outcome messages] --> RM[Reply reading] --> G3{{HR records offer response}}
```

## Technology stack

Python 3.11, FastAPI, SQLAlchemy, Alembic, PostgreSQL 16 or SQLite, LangGraph; React, TypeScript, Vite, Monaco;
bubblewrap sandbox in a separate judge container; NVIDIA NIM (Nemotron 3.5 Super 120B, Lightning 30B), Ollama
(`qwen3.5:4b`) offline; Future AGI `ai-evaluation` (Evaluate, Guard) and OpenTelemetry instrumentation (Observe);
pytest, Playwright, axe; GitHub Actions with seven jobs; Docker Compose; durable PostgreSQL usage counters and per-tenant demo workspaces.

## What is new here

- **Rounds are law, not suggestions.** The rounds HR asks for are read by rules before the model is asked and
  enforced after; a disagreement between readers becomes a question to HR, never a guess.
- **Meaning is judged, evidence is copied.** A written answer is credited when two models agree that a numbered
  sentence states the key point; the quote is taken from the answer by number, so it cannot be invented.
- **Rules never confirm a decision alone, and a reply never changes a status.** Found the hard way: four blind
  test sets each exposed a conditional reply read as a decision.
- **Blind evaluation as a habit.** Fifteen test sets written without sight of the code, checksummed, run once,
  with every failure published.
- **Planning for a 47th of the tokens.**
- **A public demo that cannot leak between judges.** Each visitor gets a separate synthetic organisation,
  not a shared sandbox; cross-tenant access is tested to 404, workspaces expire and are purged, and durable
  atomic quotas plus a kill switch prevent one judge from flooding the service or the model bill.

## Measured results

| Measure | Result | Source |
| --- | --- | --- |
| Deterministic benchmark | 1,430 cases, 0 critical violations observed | `benchmarks/benchmark_results.json` |
| Backend tests (2026-12-31) | **140 passed, 2 skipped** on SQLite; **138 passed, 2 skipped, 2 deselected** on PostgreSQL 16 | `pytest tests` |
| CI at `8ebd6af` | **7 of 7 jobs passing** (backend, postgres, compose, browser, dependency-scan, frontend, hosted-demo) | GitHub Actions |
| Browser tests | 37 passed (workflows 26, written answers 5, two-browser discussion room 6) | `tests/browser` |
| Accessibility | 0 automated violations on 42 page×viewport audits | `tests/browser/test_accessibility.py` |
| Demo isolation smoke | 21/21 real-HTTP checks; 5/10/20/50 concurrent visitors → unique orgs, 0 errors, cross-tenant 404 | `benchmarks/concurrency_isolation_results.json` |
| Future AGI cloud | 230 events (2026-12-26); 7/7 spans `verify-1798706367` (2026-12-31) | `scripts/verify_future_agi_cloud.py` |
| Written-answer scoring, blind set | 95.5% (107/112), 0 invented quotes | `model_benchmark_hierarchy_holdout.json` |
| Plan compliance, blind set | 95% (57/60); no wrong plan put into effect silently | same file |
| Reply classification, blind set | 91.7% (110/120); 0 unsafe readings on that set | `model_benchmark_hierarchy_v7.json` |
| Planning output tokens, 40 plans | 84,952 before, 1,793 after: 97.9% fewer | `docs/BENCHMARK_REPORT.md` |

```mermaid
xychart-beta
  title "Before and after, percent (blind sets after)"
  x-axis ["Plan compliance before", "after", "Written answers before", "after"]
  y-axis "Percent" 0 --> 100
  bar [57.5, 95, 90, 95.5]
```

```mermaid
xychart-beta
  title "Unsafe reply readings found on each blind set (120 replies each)"
  x-axis ["v3", "v4", "v5", "v6", "v7 (final design)"]
  y-axis "Count" 0 --> 5
  bar [4, 3, 1, 3, 0]
```

```mermaid
xychart-beta
  title "Planning output tokens for 40 plans"
  x-axis ["Before", "After"]
  y-axis "Tokens" 0 --> 90000
  bar [84952, 1793]
```

How to read these honestly: the 97.9% figure is for plans where the readers agree; when the verifier model is
called for a disagreement a plan costs about 400 output tokens, still about a fifth of before. Reply accuracy
missed its 98% target and plan compliance its 100% target. "0 unsafe" is one blind set of 120 replies after four
sets that each found some.

## Security and privacy architecture

- **Human control:** shortlist, final decision, written-answer marks and offer responses are recorded only by an
  authenticated HR user and audited. No agent output changes a hiring status.
- **Data minimisation before hosted inference:** names become per-call stand-ins mapped back locally; e-mail,
  phone, address, identity numbers and birth dates are removed; text with health or similar disclosures, or text
  where redaction left an identifier behind, is never sent. Résumé text is never sent to a model.
- **Untrusted input:** candidate text passes Future AGI Guard scanners and prompt-injection rules before any model
  reads it; messages addressed to the marker are flagged for a person.
- **Candidate code:** runs only in a separate container with no network, no database and no secrets.
- **Access:** revocable tokens, optional TOTP, retention enforcement, tamper-evident audit trail.
- **Supply chain:** dependency, container and secret scans in CI; GitHub Actions pinned to commits; the one
  vulnerable dependency (LiteLLM, required by the Future AGI SDK) is kept out of the process by default in production.

## How it differs from typical AI hiring tools

| Typical | TheNewHR |
| --- | --- |
| A score with no source | Every credited claim shows the line it came from, checked verbatim |
| The model marks its own work | An independent solver, a second model or a rule checks every model output |
| Automation decides | Agents prepare; a person shortlists, selects, confirms marks and records offer responses |
| Accuracy claimed from the development set | Blind sets, run once, failures published |
| Candidate text sent as it is | Personal data minimised or the text stays local |

## Demo narration

See `docs/DEMO_SCRIPT.md`: ten steps in about 2 minutes 40 seconds, with three fallbacks for an outage.

## Judge Q&A

See `docs/JUDGE_QA.md`.

## Known limitations

- Reply reading is 91.7% accurate on the last blind set and sends about 4 in 10 replies to a person. It sorts an
  inbox; it does not record decisions.
- Plan compliance is 95% on a blind set, not 100%: the misses are unnecessary questions to HR.
- About 9 in 10 written answers scored with models are flagged for a person; a person confirms every score anyway.
- All evaluation data is synthetic and written by a model, not by recruiters or candidates. Non-English test
  messages were not checked by native speakers. No recruiter has used the product.
- Name and sensitive-text detection are patterns and word lists; they miss forms they have not seen.
- Future AGI cloud tracing: the collector accepts our spans (HTTP 200, verified 2026-12-26); dashboard screenshots are
  still to be taken by a signed-in person. Nothing is deployed publicly. The Docker stack is
  verified in CI only. Real e-mail and calendar providers are untested.
- This is not production-ready hiring automation and is not presented as one.

## Roadmap

1. Nest the Future AGI spans into one trace per run and add trace-driven regression alerts.
2. A pilot with recruiters on real, consented data; measure time saved and disagreement with the suggestions.
3. Replace word lists (names, sensitive text, messages to the marker) with a locally run classifier.
4. Run the Future AGI evaluators in their own container so LiteLLM never shares a process with the application.
5. Real e-mail and calendar providers; several application replicas; a public demo instance.

## Future AGI cloud tracing: verified 2026-12-26

With real keys and synthetic data, the Future AGI collector accepted every export batch (HTTP 200; a wrong key
gets 401). One demo run with the hosted models exported 230 events: 74 agent steps, 25 tool calls, 95 evaluations
(one failed: the injected wrong answer key), 8 model calls, 1 self-correction and 27 human approval checkpoints.
Only allow-listed metadata is sent; no candidate text, name, address or decision. Details, the list of
screenshots to capture and the defects the verification found: `docs/FUTURE_AGI_INTEGRATION.md`.

- [x] Authenticated export accepted by Future AGI
- [ ] **Dashboard screenshots** (a signed-in person; eight images listed in `docs/FUTURE_AGI_INTEGRATION.md`)

"One thing fixed because a trace showed it was wrong": the first verification run showed that a rejected key still
reported success, and the demo's trace had no human-approval or self-correction events. All three are fixed.

## Deployment status (2026-12-27)

Not deployed; there is no public URL yet. A production stack (Caddy HTTPS, app, PostgreSQL, sandbox worker)
and a restricted no-password judge demonstration are ready and verified locally and in CI. See
`docs/PRODUCTION_READINESS.md`. Add the URL to this file after the first deploy.