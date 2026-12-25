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
