# Production deployment readiness (2026-12-27)

**Nothing is publicly deployed. No hosting has been bought.** What exists is a production stack that has
been built, started and tested on a local Docker host and in CI. How to run it: [DEPLOYMENT.md](DEPLOYMENT.md).

## Audit of what is in the repository

| Area | What is actually there |
| --- | --- |
| Frontend | React 18 + Vite + TypeScript in `frontend/`, built to static files and served by the backend. All API calls are relative (`/api/...`), so no URL is baked in. |
| Backend | FastAPI (`thenewhr/main.py`), one uvicorn process. |
| Database | PostgreSQL 16 in production (SQLite only in development). Three Alembic migrations in `migrations/versions/`, run at start. |
| Background work | No separate worker or queue. Autopilot runs are database-checkpointed steps inside the app process; runs left open by a crash are closed at start, not replayed. |
| Coding sandbox | `judge` container running bubblewrap (`thenewhr/sandbox.py`, `thenewhr/judge_service.py`). Needs unprivileged user namespaces, so a real VM. |
| WebRTC | Browser-to-browser video for group discussions; signalling over the normal HTTPS API (polling). Public STUN only, no TURN. HTTPS is required for camera access. |
| Authentication | HR: email, Argon2 password, optional TOTP, JWT sessions with revocation. Candidates: email and application reference. Login throttling. |
| File storage | None on disk: résumé text is extracted and stored in the database. The only file written at run time is a GitHub cache, in `/tmp`. |
| Email and calendar | SMTP, Gmail API or Microsoft Graph when configured; otherwise a simulated outbox. Interview invitations are email attachments, not calendar API calls. |
| Models | NVIDIA NIM over HTTPS from the app only, rate-paced, with timeouts, bounded retries and rule-based fallback. |
| Observability | Future AGI trace export from the app; JSON access log on stdout. |

### Blockers found and fixed in this pass

| Blocker | Fix |
| --- | --- |
| No HTTPS, no reverse proxy, app port published directly | Caddy in `docker-compose.prod.yml`; only it is public. |
| Production refused demo mode, so judges had no way in | Restricted public demonstration (`THENEWHR_PUBLIC_DEMO`), without the published password. |
| Sign-in page always showed and pre-filled the demo password | It now follows the server's mode. |
| `/api/health` showed provider and sandbox details to anyone | Details only for signed-in HR in production. |
| No request limit except on sign-in; no ceiling on hosted-model spend | Per-address request limit and a daily model-call budget. |
| Image used a floating base tag, a committed frontend build and carried LiteLLM | Digest-pinned two-stage build; LiteLLM removed from the runtime. |
| The stop signal went to a shell, not the server | `exec`, so stops are graceful. |
| Backup, restore and rollback were prose only | `deploy/ctl.sh`, exercised locally and in CI. |
| CI's "judge has no secrets / no network" checks could not fail (`!` under `set -e`) | Rewritten so they fail the job. |

Localhost-only pieces that remain are development defaults (`docker-compose.yml`, `vite.config.ts`,
`scripts/run_local.sh`); none is used by the production stack.

## Score: 8 / 10

| Criterion | Evidence | Score |
| --- | --- | --- |
| Reproducible start from a clean machine | `init` + `deploy` on a clean CI runner and locally; smoke test in the same command | 9 |
| Network exposure and HTTPS | Only Caddy public; redirect and headers checked by the smoke test. A real public certificate has not been issued yet | 8 |
| Sandbox isolation | Checked through the stack on every deploy; not yet on the chosen provider | 8 |
| Data safety | Backup, restore, reset and restart exercised with row counts; no off-server backup is set up | 8 |
| Public demonstration safety | Server-side restrictions with tests; shared data between visitors by design | 8 |
| Monitoring | Health checks, `status`, logs. No external uptime or error alerting | 6 |
| Proven on real hosting | Not done | 0 until deployed |

The score is for readiness to deploy, not for a running service. It cannot be higher until the stack has run
on the chosen provider with a real certificate.

## Remaining blockers

1. Hosting approval and a server (see the comparison in DEPLOYMENT.md).
2. A domain, or acceptance of a temporary `sslip.io` address.
3. The NVIDIA and Future AGI keys entered on the server.
4. First deploy on that server, which is where the sandbox and certificate are proven.

## Previously measured results (not re-measured in this pass)

1,430 deterministic benchmark cases with no critical violation; blind written-answer scoring 95.5%; blind
planning compliance 95%; blind reply classification 91.7% with no unsafe reading on set v7; 230 exported
Future AGI demo events. This pass re-ran the unit suite (122 passed, 2 skipped: the earlier 114 plus 8 new deployment tests)
and the browser workflow and WebRTC suites; it did not repeat the model benchmarks.
