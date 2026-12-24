# Demo guide

The platform demonstrates an end-to-end recruitment operation with 15 agents, deterministic local
intelligence, Future AGI local evaluations and explicit human decisions. All demo data is synthetic.

## Start the app

```bash
bash scripts/run_local.sh        # serves http://127.0.0.1:8080
```

Open http://127.0.0.1:8080. The seeded accounts are `hr@thenewhr.local` / `demo1234` (and
`recruiter@thenewhr.local` / `demo1234`). Candidate accounts are created through applications.

## Option A: one-command populated demo (fastest for judges)

```bash
PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080
```

This creates a fresh campaign, submits 20 synthetic applications, runs evidence review, shortlists 6,
generates and validates an aptitude paper with the labelled self-correction fixture and a technical paper,
creates group discussions, sends invitations, has 4 candidates take assessments, posts GD messages, ends
both groups, compiles 6 reports, records 2 selections and 4 closures, finalizes outcomes and classifies
3 replies. It prints only values read back from the API and finishes by completing the campaign. The
printed HR URL looks like `http://127.0.0.1:8080/#/hr/campaigns/<campaign_id>`.

## Option B: drive it yourself in the UI

1. **Sign in** as HR at `/#/login`.
2. **Campaigns → New campaign**. Paste: "Launch a recruitment campaign for 2 software developers. Collect
   applications until January 10, 2027. Conduct a 45-minute aptitude test, a 20-minute group discussion
   and a 90-minute technical examination." Press **Generate plan with Supervisor Agent**, check the
   extracted title, openings, deadline, stages and durations, adjust skills/weights if you like, then
   **Create draft campaign**.
3. In the campaign workspace, press **Activate campaign** (Workspace or Controls tab). Share
   `/#/portal/openings` (open incognito or sign out) to let a candidate apply; or use **Controls & intake**
   to add résumé text/files directly.
4. **Run ProofScreen + SkillVerify evidence review**. Open a candidate: each requirement shows status,
   verbatim quote, line/page and clarification; the stats show exact coverage. Java does not match
   JavaScript; "No SQL experience" is not credited.
5. In the candidate workspace, record a human shortlist decision (shortlist/hold/not shortlisted) with a
   note. Open **Exceptions** to see clarification and unverified-public-work items.
6. Back in the campaign, **Generate aptitude paper** with the self-correction fixture ticked: the paper
   publishes after one correction; the correction log shows the detected issue (Future AGI equals
   evaluation), the old and new answer key, and that it was a labelled fixture. Generate the technical
   paper. Open **Assessment studio** to inspect questions, keys, validation and blueprints.
7. **Create GD groups & send invitations**, then **Authorize assessment invitations** (confirmation
   required; run twice to see idempotency: 0 sent, N skipped).
8. Sign in as a shortlisted candidate on `/#/login` using their email and reference (from the candidate
   workspace or the outbox acknowledgement). On the dashboard start an assessment: the server timer runs,
   answers autosave, objective questions can be answered, coding problems can be run with custom input
   and submitted for hidden tests. Join the group discussion text room and post a message.
9. As HR, **Finalize** the group discussion (end session, factual summary). Press **Compile reports &
   open final review**. Reports show components, weights, objective total and missing assessments;
   discussion is "human_review_required".
10. In each candidate workspace record the final decision (selection needs the confirmation checkbox and
    a note; openings are enforced). Then **Finalize selection & send authorized outcomes** and confirm.
11. Open **Communications**: confirmed outcomes in the simulated outbox; simulate replies (acceptance,
    joining date query, clarification request, or an ambiguous reply) and see the category, confidence,
    ambiguity flag and HR notification. Opening counts update on acceptance.
12. Open **Agent Operations**: live SSE indicator, runs, tasks, retries, tool calls, LangGraph nodes
    (including verify → revise → verify → critic → publish), checkpoints, and evaluation results with the
    one failed evaluation from the fixture. Nothing there is decorative; it is read from the database.
13. **Complete campaign** in campaign controls.

## Key points to explain

* **Human oversight:** the system never ranks candidates and never automatically shortlists, rejects or
  hires. It summarises evidence and assessment results; HR decides with notes and confirmation.
* **ProofScreen evidence:** statuses and exact citations, verified by Future AGI's local equals
  evaluator. Missing evidence is a question for a human, not a rejection.
* **Self-correction:** the verifier solves aptitude questions independently; the critic gates on Future
  AGI evaluations; the generator corrects; bounded to 2 attempts, then rejects. The demo fixture is
  labelled and not hidden.
* **SkillVerify:** missing public work is never penalised and never changes résumé coverage.
* **Coding judge:** bounded sandbox; hidden tests stay hidden.
* **Group discussion:** text-only, deterministic moderator, factual summary only; no emotion/personality
  inference.
* **Exams:** server timer, autosave, idempotent submit, shuffled per candidate, accommodation minutes.
* **Replies:** association by headers then sender; ambiguity yields a follow-up instruction and an HR
  notification; duplicate events are ignored.

## Honest limitations to state when asked

* Deterministic local engine; no external LLM is configured in this build.
* Future AGI cloud Observe is unconfigured and untested; local evaluation is tested (98 evaluations:
  97 passed, 1 intentional failure).
* Email uses a clearly labelled simulated outbox; real SMTP is untested.
* Live GitHub retrieval was unavailable in this environment; handles are recorded and reported as
  unavailable.
* Sandbox network isolation is not active on this host (`unshare -n` not permitted); results report it.
* Group discussion has no audio/video. Code editor is a plain textarea, not Monaco.
* SQLite only tested; no migration history; retention/erasure incomplete; single-tenant demo accounts.
