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
| (this commit) | CI workflow, unused-import cleanup, audit and readiness documents |

## Actual test results (this machine, 2026-12-25)

- `python3 -m pytest tests --ignore=tests/browser` → 44 passed, 2 skipped (live Ollama and live GitHub;
  both pass when `THENEWHR_TEST_OLLAMA=1 THENEWHR_TEST_GITHUB=1`).
- `python3 -m unittest` → 15 OK. `python3 evaluate_cases.py` → 12/12.
- `tests/browser/test_workflows.py` against a fresh server → 26/26.
- `scripts/demo_end_to_end.py` → exit 0; 20 applications, 98 evaluations (97 passed, 1 injected fault
  caught), 41 messages, 3 replies classified, 3 HR notifications.
- Frontend `npm run typecheck` and `npm run build` → clean.
- Live local model (`qwen3.5:4b` on CPU): plan in 8–29 s; full planning run 39 s, 15 tasks, 0 failed.

## Security findings

- Fixed: missing process limit in the coding sandbox; Java silently unavailable.
- Open: demo credentials are seeded by default (`THENEWHR_DEMO_MODE=1`); JWT kept in browser storage;
  no login rate limit; Docker image cannot run the sandbox. See `docs/RELEASE_READINESS.md`.

## Remaining work, in priority order

1. Autonomous campaign loop: let the Supervisor advance operational stages between human gates
   instead of one HR click per stage.
2. Future AGI: cloud Observe verification and Guard, once keys are available.
3. Evaluation datasets at target size (start with the 200 evidence cases and 100 reply cases).
4. Tests for IMAP/Gmail/Graph/webhook providers with fake servers; WebRTC two-participant test.
5. Alembic migrations and a PostgreSQL run.
6. Dockerfile with bubblewrap and compilers; build and run it.
7. Login rate limiting; demo mode off by default outside local runs.
8. README refresh (several "limited" notes are now out of date), screenshots, deployment.

## External blockers

Future AGI keys, NVIDIA NIM key, email credentials, Docker daemon access, PostgreSQL, hosting account.

## Next development action

Item 1 above.
