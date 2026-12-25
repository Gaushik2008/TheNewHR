# Progress

Last updated: 2026-12-25 · branch `main`

**Current phase:** Phase 0 (audit) complete; Phase 1 (agentic intelligence) in progress.

## Done in this pass (all pushed to `main`)

| Commit | Change |
| --- | --- |
| `831d337` | Sandbox: Java works again, per-sandbox process cap, stale `/etc` test fixed |
| `f191274` | Live LLM planning works on CPU-only local models; negation and urgency parsing fixed |
| `992d3a5` | Validator rejections are fed back to the model; deterministic fallback instead of blocked tasks |
| `28b0920` | Browser test order and dialog handling fixed; assertions no longer vacuous |
| `c2f4e0a` | CI workflow, unused-import cleanup, audit and readiness documents |
| `307bc2a` | Supervisor autopilot (`POST /api/campaigns/{id}/advance`); activation no longer drops plan stages |
| `eebfd30` | Real benchmark (200 evidence + 100 reply cases); model-assisted reply reading with verbatim-quote check |

## Actual test results (this machine, 2026-12-25)

- `python3 -m pytest tests --ignore=tests/browser` → 46 passed, 2 skipped (live Ollama and live GitHub;
  both pass when `THENEWHR_TEST_OLLAMA=1 THENEWHR_TEST_GITHUB=1`).
- `python3 -m unittest` → 15 OK. `python3 evaluate_cases.py` → 12/12.
- `tests/browser/test_workflows.py` against a fresh server → 26/26.
- `scripts/demo_end_to_end.py` → exit 0; 20 applications, 98 evaluations (97 passed, 1 injected fault
  caught), 41 messages, 3 replies classified, 3 HR notifications.
- `scripts/benchmark.py` → evidence: precision 1.0, recall 0.975 dev / 0.95 held-out, citations 77/77.
  Replies: rules only 100% dev / 64% held-out; with local model 96% held-out; 0 unclear replies read as a decision.
- GitHub Actions CI: green on `c2f4e0a`; failed on `307bc2a` (duplicate function name caught by lint); fixed in `eebfd30`.
- Frontend `npm run typecheck` and `npm run build` → clean.
- Live local model (`qwen3.5:4b` on CPU): plan in 8–29 s; full planning run 39 s, 15 tasks, 0 failed.

## Security findings

- Fixed: missing process limit in the coding sandbox; Java silently unavailable.
- Open: demo credentials are seeded by default (`THENEWHR_DEMO_MODE=1`); JWT kept in browser storage;
  no login rate limit; Docker image cannot run the sandbox. See `docs/RELEASE_READINESS.md`.

## Remaining work, in priority order

1. Future AGI: cloud Observe verification and Guard, once keys are available.
2. Benchmarks still missing: question validation (400), coding evaluation (100), privacy and
   counterfactual (100), scheduling (50), recovery (50), communication safety (50), end to end (20).
   Present: 300 of the 1,070 target cases.
3. Tests for IMAP/Gmail/Graph/webhook providers with fake servers; WebRTC two-participant test.
4. Alembic migrations and a PostgreSQL run.
5. Dockerfile with bubblewrap and compilers; build and run it.
6. Login rate limiting; demo mode off by default outside local runs.
7. Autopilot triggers on events (last exam submitted) instead of a button; outcome emails after the
   final human decision without a second click.
8. UI and accessibility audit, screenshots, deployment, remaining documents from the brief.

## External blockers

Future AGI keys, NVIDIA NIM key, email credentials, Docker daemon access, PostgreSQL, hosting account.

## Next development action

Item 2 above (it needs no external credentials).
