# Progress

Last updated: 2026-12-25 · branch `main` · readiness 7.9/10 on the original rubric (was 7.7), 7.8/10 on
the weighted rubric (was 7.6). **Not 10/10.** Evidence and gaps: `docs/RELEASE_READINESS.md`.

## Release candidate (after `19c136a`)

- Written-answer questions in published papers, with rubric, verbatim evidence, mandatory HR confirmation
  and the confirmed marks in the candidate report. API, HR screens, candidate screens, demo fixture.
- Model providers: bounded retries, timeout, availability and "model or rules" status; a real-model
  benchmark script that refuses test doubles.
- Crash recovery for report compilation: two defects found and fixed (duplicate report entry on retry;
  one candidate left "assessed" after a failed compilation).
- Pillow removed; LiteLLM re-examined (no compatible fixed version; proxy code proven unloaded).
- Compose: restart policies and judge resource caps. Demo script rewritten around one scenario.

Results: pytest 88 passed, 2 skipped (Python 3.11). Browser: workflows 26/26, written answers 5/5, WebRTC 6/6,
accessibility 0 violations and no overflow on 42 checks. Benchmark: 1430 cases, 0 critical violations.

Real-model benchmark (`qwen3.5:4b`, `benchmarks/model_benchmark_results.json`): replies 98% on the frozen
held-out set and 96% on the unseen set; written answers 90%; plans with the requested rounds 24/40; injected
faults repaired 4/4; 0 unsafe outputs.

Not achieved: the 98% reply target on the unseen set, the 95% written-answer target, Future AGI
cloud verification (no keys), public deployment (no authorised hosting), local Compose run (no Docker access).

## Third pass (after `7737ef1`)

| Commit | Change |
| --- | --- |
| `227a7aa` | Coding judge moved to a dedicated worker; full-stack Compose CI job; production configuration checks |
| `078d7ae`, `1ccae11` | Reply data v2 committed before the classifier was changed; quoted-history stripping, negation, conditions, conflicts |
| `99fc0e2` | Rubric-based free-text assessment with a 200-case benchmark |
| `80e71a0` | Durable autopilot: restart recovery, per-step commits, lock, time budget, no-progress guard |
| `5f9e4e1` | Interview management with conflict detection, time zones, rescheduling, reminders, structured feedback |
| `905f721` | Token revocation, sign out everywhere, optional TOTP, retention enforcement, dependency scan, trace events |
| `4e66f92` | Interface redesign; Interviews and Observability screens; before and after screenshots |
| `141a37e`, `8c0206b` | Browser suites in CI; benchmark at 1430 cases |

## Defects found in this pass

1. "I accept if ..." was recorded as a confirmed acceptance; "won't be accepting" as an acceptance; the
   quoted HR email under a reply changed the result (8 unsafe readings on the new dev set, now 0).
2. Text blocked by the guard could still be classified as a decision by the rules.
3. The free-text scorer credited "X does not ..." statements and long keyword lists (found on held-out).
4. A run interrupted after the first paper could not resume: the second paper was never generated.
5. Two autopilot runs could work on one campaign at the same time.
6. Sign-out only cleared the browser; the token stayed valid on the server.
7. Stored résumé text was never purged although a retention period was configured.

## Results of the third pass (2026-12-25)

- pytest: 83 passed, 2 skipped (opt-in live tests), on Python 3.10 and 3.11.
- Browser: workflows 26/26, WebRTC 6/6, accessibility 0 violations and no overflow on 42 checks.
- Benchmark: 1430 cases, 0 critical violations, 0 unclear replies read as decisions.
- CI jobs: backend, PostgreSQL, Compose (full stack), browser, dependency scan, frontend. Status of the
  final commit is recorded in `docs/RELEASE_READINESS.md`.

## Not achieved in the third pass

- Reply classification target of 98%: the unseen set scores 73% with rules only. The model-assisted path
  was rebuilt but could not be measured, because the local model server was occupied by another
  application for the whole session.
- Free-text scoring credits paraphrased answers only with a model; with rules they score 0 and are
  flagged for a person (90% dev and held-out).
- Future AGI cloud tracing, real email, real calendar, hosted model and public deployment: no credentials.
- No demo video. No user testing.

## Next action

With Future AGI keys: `PYTHONPATH=. python3 scripts/verify_future_agi_cloud.py`. Then record the demo video.
Worth doing next: make model plans honour "only" and "no" round instructions, and credit paraphrased answers.
