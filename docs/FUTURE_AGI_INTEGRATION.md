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
In the 20-application demo run: **98 local evaluations, 97 passed, 1 failed** (the intentional, labelled
fault fixture; see `docs/demo_run_output.txt`).

Local evaluation works without any API key. It requires the `ai-evaluation` and
`fi-instrumentation-otel` packages listed in `requirements.txt`.

## Cloud Observe (configured path, not tested here)

When both `FI_API_KEY` and `FI_SECRET_KEY` are set in the environment, `evaluation.observe_span` emits
sanitized spans (hashed/shortened identifiers, no raw résumé text or candidate PII) through the installed
OpenTelemetry/Future AGI instrumentation. The `/api/health` endpoint reports
`future_agi.observe_configured`.

No cloud credentials were available in this environment, so cloud export was **not** verified. Do not
assume it works until you test with your own keys. The default run is fully local and clearly labelled
as such in the UI.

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
