# Future AGI integration

TheNewHR uses Future AGI's official evaluation SDK (`ai-evaluation`, imported as `fi.evals`) in both the
platform and the legacy prototype.

## Local evaluation (active, tested)

`thenewhr/evaluation.py` wraps `fi.evals` local evaluators:

* `future_agi.local.equals` – used for:
  * citation verification: each ProofScreen quote must equal the original source line;
  * answer-key verification against the independent solver's result;
  * detecting the labelled fault in the self-correction demo fixture;
  * template validity checks (no unresolved placeholders, required details present).
* `future_agi.local.contains` – used for requirement/evidence checks and reply/classification validation.

Every evaluation is stored in `evaluation_results` with `mode="local"`, evaluator name, score, pass/fail
flag, subject type/id and detail. The Agent Operations Center shows them, including failed evaluations.
In the captured deterministic 20-application run (`docs/demo_run_output.txt`, regenerated 2026-12-26):
**97 local evaluations, 96 passed, 1 failed** (the intentional, labelled fault fixture). The separate
hosted-model cloud run recorded **95 evaluation events (94 passed, 1 failed)** — see the table below; the
two runs are different configurations and their counts should not be mixed.

Local evaluation works without any API key. It requires the `ai-evaluation` and
`fi-instrumentation-otel` packages listed in `requirements.txt`.

## Cloud Observe (verified with real keys)

When both `FI_API_KEY` and `FI_SECRET_KEY` are set in the environment, `evaluation.observe_span` emits
sanitized spans (hashed/shortened identifiers, no raw résumé text or candidate PII) through the installed
OpenTelemetry/Future AGI instrumentation. The `/api/health` endpoint reports
`future_agi.observe_configured`.

Cloud export was first verified on 2026-12-26 (230/230 demo events and 7/7 verification spans) and
**re-verified on 2026-12-31 after the durable-usage and isolated-workspace changes: 7 of 7 spans accepted,
run id `verify-1798706367`, guard block active, exit 0**. The default deployment still runs fully local and
is labelled as such; set the two keys to enable export. Dashboard filtering and known limitations are below.

## Why the fixture is explicit

The self-correction demo (`"demo_fault": true` on aptitude generation) deliberately changes one answer
key before verification. The verifier recomputes the answer; the critic evaluates the difference through
Future AGI `equals`; the generator corrects the key; the second verification passes and the paper is
published. The correction log marks `fixture: true`, and the UI labels it "labelled fixture" so nobody
confuses it with a real failure of generated questions. Clean runs (`demo_fault` false or absent) show
zero corrections. Defective papers that cannot be corrected within two attempts are rejected and recorded.


## Update 2026-12-25

* **Guard:** `evaluation.guard_scan` runs the SDK's local scanners (`fi.evals.guardrails.scanners`:
  jailbreak, invisible characters, secrets) on every résumé line and on inbound email before a model
  reads it. No key or network is needed. Blocked résumé lines are counted as `future_agi_guard`.
* **Evaluate:** unchanged; local `fi.evals` checks gate questions, citations and reply evidence.
* **Observe:** still unverified against the cloud. Steps to enable it are in `HACKATHON_SUBMISSION.md`.


## Audit and cloud verification plan (2026-12-26)

**What exists and is tested locally**

| Capability | Where | State |
| --- | --- | --- |
| Evaluate (local `fi.evals`: equals, contains, JSON) | `thenewhr/evaluation.py`; results stored per check and shown in Agent Operations | Works without keys. Off by default when `THENEWHR_ENV=production` (it loads LiteLLM, see `SECURITY.md`); set `THENEWHR_FI_LOCAL_EVALS=1` to use it there. The same checks then run on built-in evaluators |
| Guard (local scanners: jailbreak, invisible characters, secrets) | `evaluation.guard_scan`, on résumé lines, inbound replies and written answers | Works without keys, in every mode |
| Trace events (agent, tool, llm, retry, self_correction, evaluation, guardrail, human gate) | `thenewhr/observability.py`; redacted before storage and export | Stored and shown on the Observability screen |
| Cloud export of those events (Observe) | `observability._provider`, enabled by the two keys | **Never run against the cloud. Not verified.** |

**Configure the keys (never commit them)**

1. Create a Future AGI account and a project. Copy the API key and the secret key from the dashboard.
2. Put them in the git-ignored `.env` in the repository root (`.gitignore` and `.dockerignore` exclude it), or
   export them in the shell that starts the app:

       FI_API_KEY=<api key>
       FI_SECRET_KEY=<secret key>

   Do not paste them into a chat, a commit, a screenshot or a CI log. For CI or hosting, use the platform's
   secret store. Rotate them in the Future AGI dashboard if they are ever exposed.
3. Check that the app sees them: `GET /api/health` reports `future_agi.observe_configured: true`, and the
   Observability screen says "Cloud export is on".

**Verify, in this order**

    PYTHONPATH=. python3 scripts/verify_future_agi_cloud.py          # sends one synthetic event of each kind
    THENEWHR_FI_LOCAL_EVALS=1 bash scripts/run_local.sh              # start the app with the keys in the environment
    PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080

| To verify in the dashboard | What should appear | Produced by |
| --- | --- | --- |
| Agent execution traces | spans `thenewhr.agent.*` for the Supervisor and each agent, with the run id the script prints | verify script, then the demo run |
| Multi-agent execution visibility | one run with spans from several agents and their tools in order | demo run |
| Evaluation scores | evaluation events with evaluator name, pass or fail and score | verify script (one `equals`), demo run (about 100) |
| Hallucination detection | the failed evaluation for the injected wrong answer key; citation checks | demo run (labelled fixture) |
| Guard validation | a guardrail event for the blocked test input | verify script |
| Failed-response detection and self-correction | `retry` and `self_correction` events for `generate_topics` and the aptitude paper | verify script, demo run |
| Human approval checkpoints | the shortlist and final-decision gates as events with the acting user's id, no candidate data | demo run |

A person has to look at the dashboard: the script can only confirm that spans were handed to the exporter. Take
screenshots only after the spans are visible, save them under `docs/screenshots/future_agi/`, and then tick the
item in `docs/HACKATHON_SUBMISSION.md`. If a step fails, the script prints `NOT VERIFIED` with the reason; the
first run with real keys may need fixes, since this path has never been exercised.


## Cloud verification results (2026-12-26, real keys, synthetic data)

**Verified from this repository**

| Check | Result |
| --- | --- |
| Authenticated connectivity | `POST https://api.futureagi.com/tracer/v1/traces` answered **HTTP 200** with the configured keys and **HTTP 401 Unauthorized** with a deliberately wrong key |
| `scripts/verify_future_agi_cloud.py` | 7 of 7 spans accepted (agent, tool, llm, retry, self-correction, human gate, evaluation), guard blocked the test input, exit 0. Runs: `verify-1798268117` (2026-12-26) and **`verify-1798706367` (2026-12-31)** |
| Synthetic demo, hosted models (`THENEWHR_LLM_PROVIDER=nvidia_nim`) | 230 events, 230 exported, 10 export batches, all HTTP 200, 0 failed. Campaign `camp_44a43d388e3f400dbbdc` |
| Synthetic demo, rules only, SDK evaluators on | 223 events exported, all batches HTTP 200 |
| Synthetic demo, rules only, SDK evaluators off (`THENEWHR_FI_LOCAL_EVALS=0`, the production default) | 223 events exported, all batches HTTP 200; no LiteLLM module loaded |

Events in the hosted-model demo run, by kind: agent 74, tool 25, evaluation 95 (94 passed, **1 failed: the injected
wrong answer key, which is the hallucination-detection example**), llm 8, self-correction 1 (the corrected paper),
human gate 27 (shortlist, final decision and offer response recorded by HR), guardrail 0, retry 0. That demo run
contains no blocked input and no retry; the verify script sends one guard block and one retry so that both kinds
are present in the project.

**Not verified from here: that the spans are visible in the dashboard.** The collector accepted them; only a
signed-in person can see the dashboard. Until someone has looked, `cloud_verified` stays false
(set `THENEWHR_FI_CLOUD_VERIFIED=1` afterwards if you want the status endpoint to say so).

**What is and is not uploaded.** Each event is one span named `thenewhr.<kind>.<name>` with attributes from a
fixed allow-list: agent, tool, task type, attempt, status, campaign id, run id, workflow id, evaluator, mode, passed,
score, subject type, blocked-by, provider, model, purpose, latency, token counts, cost, fallback flag, error type.
Checked by capturing the spans in memory with marked test text and by listing the demo's events: no résumé text,
message body, candidate name, e-mail address, decision or key was attached, and 0 attributes had to be dropped.
Human-gate events say that a person decided at a stage, never who or what. Both tracing paths now use the same
allow-list (one of them previously accepted any short scalar). All data in these runs is synthetic.

**Production evaluator configuration.** With `THENEWHR_ENV=production` the SDK's `fi.evals.evaluate` is off by
default, so LiteLLM is not loaded. Tracing does not depend on it: the same number of events is exported, evaluation
events are still sent (the evaluator name is then `deterministic.equals` or `deterministic.contains` in place of
`future_agi.local.*`), and Guard keeps running because its scanners do not need LiteLLM. To show Future AGI's own
evaluator names in a demo, start with `THENEWHR_FI_LOCAL_EVALS=1`.

**Defects found and fixed during verification**

- The verify script reported success with a wrong key: the exporter logs a refused batch instead of raising. It
  now fails with "the collector refused the spans" (exit 6).
- Human approval steps were not trace events. They are now (`human_gate`), with no candidate data.
- The answer-key correction in the paper pipeline and injection lines blocked by the rule (before the SDK scanner)
  produced no trace event. They do now.
- The older span helper used a looser attribute filter than the event path. It uses the same allow-list now.

**Known limit and parent-child investigation (2026-12-31).** Every event is currently its own single-span
trace; spans are not nested into one trace per run. They are grouped in the dashboard by the attributes
`thenewhr.run_id` and `thenewhr.campaign_id`.

We investigated using standard OpenTelemetry parent-child context to make the trace a tree (one root
`thenewhr.run` span, with agent → task → tool/llm/evaluation children). The exporter is the Future AGI
OpenTelemetry HTTP trace exporter and the event helper (`thenewhr/observability.py`) emits one span per event
with an allow-listed attribute set, so the change is technically possible by starting a root span at run
start, attaching its context to the run's tasks, and ending it at run finish. We deliberately did **not**
change the flat structure in the final sprint because (a) the flat export is the format verified live with real
keys (230 events and 7/7 spans) and re-verified on 2026-12-31, and destabilising a verified integration
without a dashboard to re-check would risk losing the working export; (b) the Future AGI dashboard's
attribute filtering already returns HTTP 400 for some queries (below), so nested traces may not render as a
tree even if exported correctly; and (c) the run/campaign attributes already provide the grouping judges need.
Recommended safe follow-up: implement the tree behind a feature flag, run
`scripts/verify_future_agi_cloud.py` plus one `demo_end_to_end.py` run with keys, confirm the nested trace in
the dashboard, and only then make it the default. Do not fabricate native dashboard metrics: custom model
metrics are exported as span attributes/events, not as Future AGI dashboard metric cards.

### Screenshots to capture (signed in to Future AGI, project `TheNewHR`, type Observe)

Open the Future AGI web app, choose the project **TheNewHR** under Observe / Tracing, set the time range to today,
and save the images under `docs/screenshots/future_agi/`:

1. `01-project-traces.png`: the trace list of the project, showing the span names `thenewhr.agent.*`,
   `thenewhr.tool.*`, `thenewhr.evaluation.*`.
2. `02-run.png`: the list filtered by attribute `thenewhr.campaign_id = camp_44a43d388e3f400dbbdc`: one recruitment run with
   several agents (multi-agent visibility).
3. `03-failed-evaluation.png`: one `thenewhr.evaluation.*` span with `thenewhr.passed = false` (the wrong
   answer key that was caught).
4. `04-self-correction.png`: the `thenewhr.self_correction.question_paper` span.
5. `05-human-gate.png`: a `thenewhr.human_gate.final_decision` span and a `thenewhr.human_gate.offer_response`
   span, open, showing that the attributes hold no candidate data.
6. `06-guard.png`: the `thenewhr.guardrail.blocked` span from the verify run (`thenewhr.blocked_by = jailbreak`).
7. `07-llm.png`: a `thenewhr.llm.*` span with model, latency and token counts.
8. `08-app-observability.png`: the application's own Observability screen showing "Cloud export is on" and the
   counts by kind.

If the project or the spans are not there, say so: the collector's HTTP 200 is then the only evidence, and the
bonus claim must not be made.

## Production stack (2026-12-27)

- The production image does not contain LiteLLM, so the SDK's local evaluators are off there
  (`THENEWHR_FI_LOCAL_EVALS=0`); the built-in evaluators run the same checks. Guard scanners and trace export
  work: from inside the production stack `scripts/verify_future_agi_cloud.py` had 7 of 7 spans accepted
  (run id `verify-1798334888`), and Guard blocked the test input.
- Keys go in `.env.production` (`FI_API_KEY`, `FI_SECRET_KEY`), which is git-ignored and mode 600.
- The attribute allow-list is unchanged. Export errors are caught and never stop a recruitment step.
- Dashboard: the owner confirmed the spans are visible in project `TheNewHR`. Filtering by
  `thenewhr.campaign_id` through the dashboard's assistant returned HTTP 400 on Future AGI's side; that is
  not an application defect. Each event is its own single-span trace, so find a run by time range and span
  name instead.