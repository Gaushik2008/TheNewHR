# Progress

Last updated: 2026-12-25 · branch `main` · readiness 7.1/10 on the original rubric (was 6.1), 6.9/10 on
the weighted rubric. Details and evidence: `docs/RELEASE_READINESS.md`.

## Second pass (after `8eb7680`)

| Commit | Change |
| --- | --- |
| `de595fd` | Benchmarks grown from 300 to 1,070 cases; two product bugs fixed (invalid plans reported valid; "boom" read as out-of-memory) |
| `defe16e` | Alembic migrations; PostgreSQL and Docker CI jobs; Dockerfile with sandbox tools; login throttling; `PyJWT` and `pytest` upgrades |
| `ecba65a` | Email adapter contract tests; SMTP delivery was broken and is fixed; webhook fails closed |
| `0f7bd41` | Benchmark programs made deterministic; sandbox status reports why a probe failed |
| `9b08e0f` | Load test; application list queries batched |
| `1b78272` | Future AGI Guard (local scanners) in résumé sanitising and reply reading |
| `11f406c` | Group-discussion audio/video made to work; two-participant browser test |
| `bff0a41` | Java works in the sandbox inside Docker |
| `ecf85a7` | Candidate data erasure; structured access log |
| `ff9fd30` | Accessibility audit; session loss on refresh, mobile overflow and keyboard access fixed |
| (this commit) | Documentation set and final audit |

## Product bugs found by the new tests in this pass

1. Deterministic plans were invalid whenever the aptitude round was excluded, yet reported as valid.
2. An error message containing "oom" was reported to candidates as a memory-limit failure.
3. SMTP delivery read settings that did not exist and always failed.
4. The email webhook accepted unauthenticated events when no secret was set.
5. The application list ran four queries per row and did not finish at 1,000 applications.
6. Group-discussion audio/video could never connect (four separate signalling defects), and a second
   participant saw an empty room.
7. Java could not compile inside the Docker image.
8. A failed or aborted profile request signed the user out, so a quick refresh lost the session.
9. Most HR pages overflowed horizontally at 360 px; scrollable regions were not keyboard reachable.
10. `PyJWT 2.3.0`, which signs the session tokens, had critical known vulnerabilities.

## Results (2026-12-25)

- pytest: 61 passed, 2 skipped (live Ollama and GitHub, opt-in). Legacy: 15 OK, 12/12.
- Browser: workflows 26/26, WebRTC 6/6, accessibility 0 violations on 38 checks.
- Benchmark: 1,070 cases, 0 critical violations. Held-out: evidence 98%, questions 100%, coding 100%,
  privacy 100%, orchestration 100%, replies 64% with rules only and 94% with the local model.
- Load: 0 errors at 10, 100 and 1,000 applications; numbers in `docs/PERFORMANCE.md`.
- CI: backend, PostgreSQL, Docker and frontend green on `bff0a41` and `ecf85a7`.

## Environment note

While testing a dependency upgrade, `litellm`, `openai` and `cachetools` in the user-level Python
packages were upgraded and then restored to `1.80.0`, `1.109.1` and `6.2.6`. `pip check` afterwards
reported version mismatches among `opentelemetry-instrumentation-*` packages; whether those predate this
session is unknown.

## Remaining work

See "Not done" and "External blockers" in `docs/RELEASE_READINESS.md`, and the submission checklist in
`docs/HACKATHON_SUBMISSION.md`. Next action: obtain Future AGI keys and verify cloud tracing, because
it is both the hackathon bonus and the largest unverified integration.
