# Evaluation report

All results below were observed on 2026-12-24 on the development machine (Linux, Python 3.10.12,
Node 22.22.0, local SQLite). Nothing is projected or estimated. The raw demo output is committed at
`docs/demo_run_output.txt`.

## 1. Automated test suites

| Suite | Command | Result | What it covers |
| --- | --- | --- | --- |
| Platform pytest | `python3 -m pytest tests -q` | **33 passed, 0 failed** (3 warnings, 11.06 s) | Core, engine, lifecycle, security |
| Legacy prototype | `python3 -m unittest -v` | **15 tests OK** (3.07 s) | Original `app.py` behaviour and safety regressions |
| Legacy extraction checks | `python3 evaluate_cases.py` | **12 / 12**; keyword baseline **6 / 12** | Mention extraction with negative controls |

pytest breakdown by file:

| File | Tests |
| --- | --- |
| `tests/test_core.py` | 11 |
| `tests/test_engine.py` | 10 |
| `tests/test_lifecycle.py` | 6 |
| `tests/test_security.py` | 6 |
| **Total** | **33** |

The 12 legacy extraction cases are a small development set with negative controls. They measure expected
mention detection, not hiring accuracy or demographic fairness.

## 2. Frontend build

| Command | Result |
| --- | --- |
| `npm run typecheck` (`tsc --noEmit`) | No errors |
| `npm run build` (`vite build`) | Success; `dist/assets/index-*.js` ≈ 299.5 kB (85.9 kB gzip), CSS ≈ 22.5 kB (4.6 kB gzip) |

## 3. Full demo campaign through the live HTTP API

Command: `PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080`
Script exit code: **0**. Every printed number is read back from the API.

| Metric | Observed value |
| --- | --- |
| Campaign | Software Developer, 2 openings, deadline 2027-01-10, stages aptitude / group_discussion / technical / coding |
| Applications submitted (synthetic) | 20 |
| Evidence review processed | 20 applications |
| Requirement checks performed | 100 (5 requirements × 20 applications): 60 `evidence_found`, 40 `no_evidence` |
| SkillVerify statuses | 15 `not_provided`, 5 `unavailable` (5 handles given; live GitHub unavailable in this environment) |
| HR shortlist decisions (demo script) | 6 shortlisted, 14 not shortlisted |
| Aptitude fault fixture | 1 correction applied; detected by Future AGI local equals evaluation ("answer key differs from independently recalculated answer"); key changed e.g. `0 -> 1` |
| Technical paper | 8 questions (6 static + 2 coding), published |
| Accommodation | +15 minutes applied to one candidate |
| Group discussion | 2 groups created; 4 candidate messages posted; both sessions ended; factual summaries produced; non-posting participants listed |
| Assessment sessions graded | 8 sessions across 4 candidates (aptitude 10 marks, technical 12 marks; 2 candidates answered everything correctly, 1 answered incorrectly, 1 left blank; 2 candidates did not take assessments) |
| Reports compiled | 6 reports (objective totals, components, missing assessments, discussion = `human_review_required`) |
| Final decisions | 2 selected, 4 not selected; finalized with openings enforcement (remaining vacancies 0) |
| Communications | 41 messages: 38 outbound, 3 inbound; 3 HR notifications |
| Reply classifications | `offer_acceptance`, `joining_date_query`, `clarification_request` (all `ambiguous=false`) |
| Openings after replies | 2 confirmed selections, 1 accepted offer, 0 remaining vacancies |
| Agent runs | 20 |
| Agents registered | 15 |
| Agent tasks | 66 |
| Tool calls recorded | 25 |
| Evaluations | 98 total, all `mode=local`: **97 passed, 1 failed** (the labelled fault fixture) |
| Campaign end state | `completed` |

Notes and denominators:

* Scores in the run reflect a synthetic mix: candidates 1–2 answered all objective questions correctly
  and submitted reference coding solutions; candidate 3 answered incorrectly; candidate 4 answered
  nothing; candidates 5–6 did not take the assessments. The reported scores (10/10, 12/12, 0/10, 0/12)
  match that mix.
* The failed evaluation is intentional and labelled (`question_answer_key`, fixture). It shows the gate
  works; it is not a production defect rate.
* A repeated demo run against the same database first failed in the script because candidate emails were
  reused, so the candidate dashboard merged sessions from older campaigns. The script now uses unique
  emails per run and filters sessions to the current campaign; the run captured in
  `docs/demo_run_output.txt` is after that fix.

## 4. Browser verification (local Chromium)

Checked by hand against the running server on `http://127.0.0.1:8080`:

* HR login page and sign-in with the demo account.
* Overview page, campaign workspace (candidate table, configuration, openings, supervisor next step).
* Candidate workspace (Profile, human review panel, ProofScreen coverage table with statuses, citations
  and line numbers).
* Communication center (simulated outbox label, 38 outbound, 3 inbound, 3 notifications).
* Agent Operations Center (Runs 20, Evaluations 98, Passed 97, Failed 1, Future AGI SDK local, run list).
* Public openings page; Apply dialog; application submitted through the form (reference `NH-DA5C6D`).
* Candidate sign-in with email + reference; dashboard showing the application and acknowledgement message.
* Assessment briefing page; Start assessment; examination room showed the server countdown (29:54),
  question, four options, question navigator and autosave status. Selecting an option showed
  "Answer saved" and "Answered: 1 / 8", and the API returned the saved answer (`status in_progress`).
* No browser console errors were captured on these pages. No `[role=alert]` error boxes were present.

Not verified through the browser UI: submitting the exam (verified through the API tests and demo script),
the coding editor's Run/Submit buttons in the UI, the group-discussion chat in the UI, the campaign
creation modal end to end in the browser, and mobile layouts. These paths are covered by API tests, not by
visual inspection.

## 5. Security and negative tests (automated)

The 6 security tests and lifecycle negative tests cover, among others:

* Candidate and HR tokens cannot cross role or organisation boundaries (404/403).
* Candidate cannot read another candidate's session, application or group (404).
* Answer keys and hidden tests are absent from candidate responses.
* Submission is idempotent; expired sessions auto-submit; time saved server-side.
* Final selection requires confirmation, a note and respects openings; completed campaigns reject actions.
* Invalid, duplicate and ambiguous replies are handled without duplicate notifications.
* Prompt-injection lines and PII lines are redacted from analysis copies; ZIP traversal is rejected;
  oversized or malformed uploads fail safely.
* Sandbox limits: infinite loop stops at timeout; syntax/runtime errors report correctly; memory and
  output limits are enforced.

## 6. Not measured / not available

* No Future AGI cloud credentials were available: cloud Observe export and cloud evaluators were **not**
  tested. Local evaluation via the official `fi.evals` SDK was tested.
* No real SMTP server was configured: real email delivery is **not** verified; simulated outbox mode is.
* Network namespace isolation in the sandbox was unavailable on this host (`unshare -n` not permitted):
  runs report `network_isolated: false` with a note. The code path exists but was not exercised with
  successful isolation.
* GitHub API retrieval was unavailable in this environment: handles were recorded and reported as
  `unavailable`. Public signals never changed coverage in any run.
* No human usability study, demographic fairness measurement, load test or hiring-outcome study was
  done. This is a demonstration build and must not be used to make real employment decisions as-is.
