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
| Works live | 25% | End-to-end demo script, 26-step browser suite, two-browser discussion room, Docker image verified in CI | No public URL; live model is a small CPU model (8–29 s per plan) |
| Doesn't hallucinate | 25% | See the paragraph below; 1,430-case benchmark with 0 critical violations | Technical multiple-choice answers have no independent solver |
| Agent design | 25% | Model-selected plans from a typed catalog, tools, memory, checkpoints, feedback-driven retry, human gates | Autopilot is started by a button, not by events |
| Bonus: Future AGI tracing and evals shown in the demo | +10 | Evals: local `fi.evals` checks and guard scanners run in the workflow | **Tracing screenshots need Future AGI keys (see below)** |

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

Cloud export has never been run from this repository, so step 2 may need fixes once real keys exist.
The guide also asks for "one thing you fixed because a trace or eval showed it was wrong": the benchmark
history in `docs/BENCHMARK_REPORT.md` lists several real ones (for example the "boom" error misreported
as a memory limit, and invalid plans reported as valid).
