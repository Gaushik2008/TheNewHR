# Progress

Last updated: 2026-12-31 · branch `main` · final deployment/security sprint on top of `8ebd6af`.
Previous readiness 8.1/10 original / 8.0/10 weighted; the 2026-12-31 changes raise the security,
reliability and deployment-readiness evidence (see `docs/PRODUCTION_READINESS.md` and the final report).
**Still not 10/10:** no verified public URL yet, no real-hosting proof, browser suites not re-run locally.

## Final sprint 2026-12-31 (durable protection + isolated judges)

Baseline re-verified at `8ebd6af`: 122 passed / 2 skipped, 7/7 CI jobs green. Then:

- **Durable usage protection** (`thenewhr/usage.py`, migration `41c4ada1d10e`): atomic PostgreSQL counters
  replace the in-memory request dict, login-failure dict and `_NIM_DAY` budget. Covers per-IP and per-account
  request rates, durable login throttling, global + per-tenant daily model-call/token budgets, a durable
  concurrency lease, assessment/upload/active-campaign quotas, workspace-creation throttle, configurable
  daily reset hour and a restart-safe admin kill switch. Defaults off outside the public demo; the public demo
  gets built-in ceilings.
- **Per-judge isolated demo workspaces** (`thenewhr/demo_workspace.py`): every `/api/auth/demo-login` creates
  a separate synthetic organisation with a compact seeded dataset; httpOnly cookie / `X-Demo-Token` resume;
  self-only `/api/demo/reset`; TTL expiry with a foreign-key-ordered hard purge; startup and `ctl.sh` guards
  now accept only synthetic organisations. The old shared-dataset model is replaced.
- **Tests:** +12 `tests/test_usage_limits.py` and +5 `tests/test_demo_isolation.py`; two old tests updated to
  the durable counters. Result **139 passed / 2 skipped on SQLite** and **137 passed / 2 skipped / 2
  deselected on PostgreSQL 16**; `alembic upgrade head && alembic check` clean; 15 unittest + 12/12 cases.
- **Real-HTTP + concurrency evidence:** 21/21 isolation smoke checks against Uvicorn + Postgres; 5/10/20/50
  concurrent visitors all succeeded with unique orgs, 0 errors/5xx and cross-tenant 404
  (`benchmarks/concurrency_isolation_results.json`).
- **Future AGI:** 7/7 spans re-verified live, run `verify-1798706367`.
- **Deployment:** root `render.yaml` is now the free public profile (Render web + **Neon** Postgres,
  `PUBLIC_DEMO=1`, coding disabled, all quotas set); the private Render+Render-Postgres blueprint moved to
  `deploy/render.private.yaml`; `.env.production.example` and `docker-compose.prod.yml` expose every new knob.
  Frontend demo notice corrected from "shared with other visitors" to "private isolated workspace" and `dist/` rebuilt.
- Docs reconciled to artifacts (test/CI/benchmark counts, Future AGI status, rate-limit contradiction,
  evaluation count, hosting recommendation).

## Final pass (after `20e1574`)

Hosted hierarchy unchanged (Nemotron 3.5 Super 120B, Lightning 30B, `qwen3.5:4b` offline).

| Area | Before | After (blind set, one run) | Target |
| --- | --- | --- | --- |
| Plan compliance | 57.5% | 95% (98.3% after the fix on the same set) | 100%: not met |
| Written-answer scoring | 90% | 95.5%, 0 invented quotes | 95%: met |
| Reply classification | 96% (set whose labels count bare replies as decisions) | 91.7% on a trap-weighted blind set, 0 decisions confirmed without support | 98%: not met; zero unsafe: met on the last blind set |
| Planning output tokens (40 plans) | 84,952 | 1,793 without disagreements; about 400 a plan when the verifier is called | |

What changed:

- Planner: rounds are read by rules before the model is asked and enforced after; the model reads the instruction
  independently, the verifier model breaks ties, anything unresolved is a question to HR.
- Written answers: every key point is judged for meaning by two models; keyword matches alone no longer count
  when a model is in use; marks are still computed by rules and confirmed by a person.
- Replies: word rules never confirm a decision alone; a reply never changes the offer status. HR records the
  response through an audited endpoint.
- Hosted calls: names as stand-ins, identifiers and addresses removed, sensitive disclosures never sent; tested
  at every call site.
- Security: all 24 LiteLLM advisories reviewed (proxy, enterprise or skills code that is absent or never loaded),
  `THENEWHR_FI_LOCAL_EVALS=0` keeps LiteLLM out of the process, GitHub Actions pinned to commits.
- Evaluation: 15 blind sets, each written without sight of the code, committed with a checksum, run once.

Defects found by the blind sets and fixed: a reply read as an acceptance set "offer accepted" by itself; rules
confirmed conditional, retracted and non-English replies as decisions; the keyword rule credited answers that
said the opposite; a list of terms earned half marks; messages to the marker in new wordings were not flagged.

Engineering freeze (after `9a1886a`): four narrow safeguards (HR states the message was read before an offer
response is recorded; production keeps LiteLLM out by default; text with leftover identifiers is not sent to hosted
models; regression tests), then submission material only: `docs/HACKATHON_SUBMISSION.md`, `docs/DEMO_SCRIPT.md`,
`docs/DEPLOYMENT.md`, `docs/FUTURE_AGI_INTEGRATION.md`.

Results: pytest 114 passed, 2 skipped (opt-in live tests). Browser: workflows 26/26, written answers 5/5, WebRTC
6/6, accessibility 0 violations on 42 pages. Deterministic benchmark: 1,430 cases, 0 critical violations.

Not achieved: 98% reply accuracy, 100% plan compliance, Future AGI cloud verification (no keys), public
deployment (not authorised), local Compose run (no Docker access).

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
