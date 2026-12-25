# Baseline audit — 2026-12-25

Audited commit: `1393e58` (latest `main` at fetch time). Host: Linux 6.8, Python 3.10.12, Node 22,
8 CPU cores, no GPU, bubblewrap available, Ollama with `qwen3.5:4b`. Docker daemon not accessible to
this user; PostgreSQL not installed. Every result below was run during this audit, not copied from
earlier documents.

## Reproduction of the reported baseline

| Reported | Observed on `1393e58` |
| --- | --- |
| 33 pytest tests passed | **41 passed, 1 failed, 2 skipped** (44 collected; suite had grown) |
| 15 legacy unit tests | 15 OK |
| 12/12 synthetic evidence evaluations | 12/12 (keyword baseline 6/12) |
| 20 applications, 98 evaluation events, 97 passed, 1 injected fault | Reproduced exactly |
| 41 messages, 3 classified replies, 3 HR notifications | Reproduced exactly |
| Frontend typecheck and build | Clean |
| Browser tests 26/26 | **25/26**, and three of the passes were vacuous (see defect 4) |

## Defects found and fixed in this pass

1. **Stale sandbox test.** `1393e58` stopped mounting host `/etc`; the test still expected
   `/etc/hostname` to be readable. Test now asserts it is hidden. (`831d337`)
2. **Java broken in the sandbox** while reported as available: `javac` resolves through
   `/etc/alternatives`. Only that symlink directory is mounted read-only now. (`831d337`)
3. **No process limit in the sandbox.** A fork bomb could exhaust host processes. `RLIMIT_NPROC`
   (default 64) is now applied inside the user namespace and tested with a bounded spawn. (`831d337`)
4. **Browser test passed without doing the work.** It authorised invitations before any paper
   existed and Playwright dismissed the app's `confirm()` dialogs, so no exam session was created
   while steps 7, 9 and 10 reported PASS. Fixed; 26/26 with a real session. (`28b0920`)
5. **Live LLM planning never succeeded on local inference.** The Supervisor asked the model to
   rewrite every task (~800 output tokens); on CPU Ollama this exceeded the 60 s timeout and the
   deterministic plan was kept. The model now selects task ids from the typed catalog and the
   validator restores core tasks and human gates. Measured: 8–29 s per plan. (`f191274`)
6. **Deterministic objective parsing** ignored "no aptitude test", "coding test only" and
   "urgently". (`f191274`)
7. **Blind retry.** A model answer rejected by validation was retried with the same prompt, then
   blocked all dependants (6 tasks skipped in the live run). The rejection reason is now fed back;
   a second failure uses the labelled deterministic fallback. Live run: 15 tasks, 0 failed. (`992d3a5`)

## Feature classification

**Implemented and verified** (executed in this audit)
- Auth, org isolation, campaign lifecycle, intake (portal, upload, CSV/ZIP, PDF/DOCX/TXT), duplicates,
  acknowledgements — pytest + demo script.
- ProofScreen citations, Java/JavaScript and negation boundaries — pytest, 12/12 legacy cases.
- SkillVerify live GitHub lookup with cache and not-found handling — `THENEWHR_TEST_GITHUB=1`.
- Aptitude generation with independent solver; generate → verify → critic → revise loop with the
  labelled answer-key fault fixture — pytest + demo (1 fault caught of 98 evaluations).
- Online exams: server timer, autosave, refresh recovery, idempotent submit, grading — pytest + browser.
- Coding sandbox: Python, JavaScript, C, C++, Java; network, filesystem, env, process, memory, time and
  output limits; fail-closed without isolation — pytest. Monaco editor Run/Submit — browser.
- Communications outbox (simulated), reply classification, one notification per reply — pytest + demo.
- Human confirmation for shortlist and final selection; openings accounting — pytest + demo.
- **Live LLM planning and task execution with local Ollama** — manual run through the API
  (plan source `llm`, model `qwen3.5:4b`, 3 model calls, 39 s end to end).
- Future AGI **local** evaluation through the official `fi.evals` SDK — pytest + demo.

**Implemented but unverified** (code exists, no test or no credentials here)
- Gmail API, Microsoft Graph, IMAP and SMTP providers and inbound webhooks: no automated tests, no
  credentials. Only the simulated provider is exercised.
- WebRTC signalling for group discussion: endpoints and UI exist; no multi-participant media test.
- Future AGI cloud Observe: needs `FI_API_KEY` / `FI_SECRET_KEY`.
- NVIDIA NIM, OpenAI-compatible, Groq, OpenRouter, Anthropic adapters: OpenAI-compatible path is
  tested against a fake server only.
- Docker image: could not be built here (no daemon access).

**Partially implemented**
- Supervisor "workspace run" executes planning tasks; operational tasks (intake, screening, exams,
  communication) are reported as `delegated` and run from HR-triggered campaign actions, not from an
  autonomous loop. HR still presses a button per stage.
- Benchmarks: `benchmarks/benchmark_results.json` holds a handful of cases, far below the 1,070 target.
- Docker image lacks bubblewrap and compilers, so the coding judge would fail closed inside it.

**Missing**
- Alembic migrations; PostgreSQL test run.
- Future AGI Guard/Protect integration.
- Held-out evaluation datasets at the target sizes; performance benchmarks at 100/1,000 applications.
- Slack/Teams notifications; speech transcripts for group discussion.
- Public deployment.

**Blocked by external dependencies**
- Future AGI cloud (keys), real email delivery (credentials and authorised recipients), NVIDIA NIM
  (key), Docker verification (daemon permission), PostgreSQL verification (not installed),
  public hosting (account).
