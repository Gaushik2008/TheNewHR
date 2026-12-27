# Deployment

**Status (2026-12-27): the production stack is built and verified on a local Docker host and in CI. Nothing is publicly deployed and no hosting has been bought. There is no public URL.**

## Mode A: local (verified)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
sudo apt-get install -y bubblewrap gcc g++ nodejs default-jdk-headless   # coding judge; optional
bash scripts/run_local.sh                                                # http://127.0.0.1:8080
```

SQLite, the deterministic engine, a simulated outbox and synthetic demo accounts. For local model
reasoning: `THENEWHR_LLM_PROVIDER=ollama` with Ollama running (tested with `qwen3.5:4b` on CPU).

## Mode B: Docker Compose (verified in CI)

```bash
docker compose up --build        # app on http://127.0.0.1:8080
```

Three services: `app` (API and built frontend, default container security), `db` (PostgreSQL 16) and
`judge` (the only service that runs candidate code). The judge is on an internal network with no route to
the database or the internet and holds only the shared job token. Migrations run when the app starts.

The CI `compose` job starts this stack, asserts that isolation is verified through the worker for all five
languages, that the app container has no relaxed security options, that the judge has no database or
secret settings and cannot reach the database or the internet, runs the 20-application workflow and the
benchmark through the stack, restarts all services and checks that the data is still there.

Not verified: an optional local model inside Compose, and running several app replicas.

## Mode C: production on one Linux VM (verified locally and in CI, not deployed)

```mermaid
flowchart LR
  U[HR, candidates, judges] -->|HTTPS 443, HTTP 80 redirects| C[caddy]
  C -->|edge network| A[app: FastAPI + built frontend]
  A -->|backend network, internal| D[(db: PostgreSQL 16, volume thenewhr_pg)]
  A -->|judge_net, internal, job token| J[judge: bubblewrap sandbox]
  A -->|redacted text, HTTPS| N[NVIDIA NIM]
  A -->|allow-listed metadata, HTTPS| F[Future AGI Observe]
```

Files: `Dockerfile` (two stages: frontend build, then runtime), `docker-compose.prod.yml`,
`deploy/Caddyfile`, `.env.production.example`, `deploy/ctl.sh`. Development keeps `docker-compose.yml`.

| Property | How |
| --- | --- |
| Only Caddy is public | It is the only service with published ports (80, 443). `db` and `judge` are on internal networks with no route out. |
| HTTPS | Caddy obtains and renews the certificate for `THENEWHR_DOMAIN` and redirects HTTP to HTTPS. |
| Headers | HSTS, `nosniff`, frame denial, referrer policy, permissions policy (camera and microphone for this origin only), content security policy. |
| Limits | 16 MB request body at the proxy (5 MB per upload in the app), header/body/idle timeouts, 300 s for model-backed responses, per-address request limit in the app (`THENEWHR_RATE_LIMIT_PER_MINUTE`), daily hosted-model budget (`THENEWHR_LLM_DAILY_CALLS`). |
| Client addresses | The app trusts `X-Forwarded-For` only from Caddy's network (`FORWARDED_ALLOW_IPS`). |
| CORS | None is configured: the browser talks to one origin, so cross-origin requests are refused by default. |
| Containers | App: non-root, read-only filesystem, all capabilities dropped, `no-new-privileges`. Images pinned by digest. Memory, CPU and process limits, log rotation (5 × 10 MB per service), `restart: unless-stopped`, health checks, start order by health. |
| Migrations | `alembic upgrade head` runs before the app starts; a stop is a graceful uvicorn shutdown. |
| LiteLLM | Removed from the runtime image; the build fails if the Guard scanners or trace export stop working without it. |
| Diagnostics | `/api/health` returns `{"status":"ok"}` to anonymous callers in production and details only to signed-in HR. `/api/docs` is not reachable through Caddy. |

### Commands

```bash
# Once, on a fresh Ubuntu 24.04 or Debian 12 server (as root): Docker, firewall, sandbox kernel setting, swap.
git clone https://github.com/Gaushik2008/TheNewHR.git && cd TheNewHR
sudo deploy/ctl.sh setup-server

deploy/ctl.sh init        # writes .env.production with fresh random secrets (never overwrites)
nano .env.production      # set THENEWHR_DOMAIN; optionally NVIDIA_NIM_API_KEY, FI_API_KEY, FI_SECRET_KEY
deploy/ctl.sh deploy      # the single start command: build, start, wait for health, smoke test
deploy/ctl.sh demo-seed   # public demonstration only: one synthetic campaign with 20 synthetic candidates
```

| Command | What it does |
| --- | --- |
| `deploy/ctl.sh status` | Containers, database, sandbox, model providers, Future AGI export configured, memory, disk (warns above 85%). |
| `deploy/ctl.sh smoke` | Production settings valid, database answers, candidate code runs without network, judge has no secrets and no route to the database or internet, HTTPS answers, HTTP redirects, headers set, API docs not public. |
| `deploy/ctl.sh update` | `git pull --ff-only`, backup, rebuild, restart, smoke test. Nothing deploys on a push. |
| `deploy/ctl.sh rollback` | Puts the previous image back. The database is not changed. |
| `deploy/ctl.sh backup` | `pg_dump` custom-format file in `backups/` (mode 600, git-ignored). |
| `deploy/ctl.sh restore <file>` | Asks for the word RESTORE, backs up the current database, then restores in one transaction. |
| `deploy/ctl.sh demo-reset` | Public demonstration only. Asks for RESET, backs up, empties the database, seeds it again. Refuses if the settings or the running app are not the public demonstration, or if a non-demo organisation exists. |
| `deploy/ctl.sh logs [service]`, `stop` | Recent logs; stop containers (data stays). |

Schedule backups and resets with cron if wanted, for example
`0 3 * * * cd /home/USER/TheNewHR && deploy/ctl.sh backup` and
`0 */6 * * * cd /home/USER/TheNewHR && THENEWHR_CONFIRM=RESET deploy/ctl.sh demo-reset`. Copy `backups/` off the
server; a backup on the same disk does not survive losing the server.

### Domain and HTTPS

- **Custom domain:** create an A record for the name pointing at the server's IPv4, set
  `THENEWHR_DOMAIN=hr.example.com`, run `deploy/ctl.sh deploy`. Ports 80 and 443 must be open in the cloud
  firewall as well as on the server.
- **Temporary hackathon address, no domain:** use the IPv4 with dashes plus `.sslip.io`, for example
  `THENEWHR_DOMAIN=203-0-113-10.sslip.io`. It resolves to that address and Caddy can get a certificate for it.
  Not tested here (it needs a public address); the issuer's shared rate limit for `sslip.io` can delay issuance.
- **Local trial:** `THENEWHR_DOMAIN=localhost` and `THENEWHR_BIND=127.0.0.1` give a locally signed certificate.

### Environment variables (`.env.production`)

| Variable | Needed | Meaning |
| --- | --- | --- |
| `THENEWHR_DOMAIN` | yes | Public host name. |
| `POSTGRES_PASSWORD`, `THENEWHR_JWT_SECRET`, `THENEWHR_JUDGE_TOKEN` | yes | Generated by `init`. |
| `THENEWHR_PUBLIC_DEMO` | yes | `1` for the judge demonstration, `0` for a real deployment. |
| `THENEWHR_RATE_LIMIT_PER_MINUTE` | yes in the demo | Requests per client address per minute (default 600). |
| `THENEWHR_LLM_DAILY_CALLS` | yes in the demo with a model key | Hosted-model calls per day (default 2000); after that the rules and human review take over. |
| `THENEWHR_LLM_PROVIDER`, `NVIDIA_NIM_API_KEY`, `NVIDIA_NIM_MODEL*`, `NVIDIA_NIM_RPM`, `THENEWHR_LLM_TIMEOUT`, `THENEWHR_LLM_RETRIES` | optional | Hosted models. Without a key the app runs on deterministic rules. |
| `FI_API_KEY`, `FI_SECRET_KEY` | optional | Future AGI trace export. |
| `SMTP_*` | real deployment only | Real email. Forbidden in the public demonstration. |
| `THENEWHR_TOKEN_TTL_HOURS` | optional | Session length (12; capped at 2 in the demonstration). |
| `THENEWHR_BIND`, `THENEWHR_EDGE_SUBNET` | optional | Listen address; Caddy's network if `172.31.250.0/24` overlaps one on the host. |

### Public demonstration for judges (`THENEWHR_PUBLIC_DEMO=1`)

Production still refuses `THENEWHR_DEMO_MODE` (the published password). The public demonstration is a
separate, restricted mode on its own server and database:

- The sign-in page shows one button, **Enter the demo as a recruiter**. There is no password: the demo
  accounts get a random password at start that nobody knows, and the old published password is refused.
- The session is the `recruiter` role, never the administrator, and lasts at most two hours.
- Closed routes: two-factor setup, sign-out-everywhere, retention purge, candidate erasure, integrations,
  the model test call and mailbox polling (they would lock other visitors out, delete data or reach outside).
- The server refuses to start if real email settings are present, if there is no request limit, if a model
  key has no daily budget, or if the database holds any organisation other than the synthetic one.
- Email and calendar invitations stay in the simulated outbox. Human approval steps are unchanged.
- Candidate code runs only in the judge sandbox, with the same limits as everywhere else.
- Candidate side: apply to an open role from the sign-in page and use the reference shown.

Everything visitors type is visible to other visitors until the next reset; the page says so.

### Measured resources (2026-12-27, x86-64, 8 cores, Docker 29.9, rules-only models)

| | caddy | app | db | judge | total |
| --- | --- | --- | --- | --- | --- |
| Idle memory | 59 MiB | 111 MiB | 62 MiB | 44 MiB | 276 MiB |
| Peak during the 20-candidate workflow | 59 MiB | 198 MiB | 78 MiB | 55 MiB | 390 MiB |

Image 3.75 GB (compilers and a JDK for the judge), database volume 70 MB after seeding, first build about
7 minutes, the seeded workflow 13 s. Building the frontend on the server is the heaviest step.

**Minimum:** 2 vCPU, 2 GB RAM plus 2 GB swap (`setup-server` adds it), 20 GB disk. **Recommended:** 2 vCPU,
4 GB RAM, 30 GB disk. Not measured: many simultaneous visitors, and ARM (the image has only been built on
x86-64). Ollama is not part of this stack: a 4 GB VM cannot hold `qwen3.5:4b` beside it at useful speed, so
when NVIDIA is unreachable the app falls back to its rules and human review.

### Hosting comparison (prices looked up 2026-12-26; confirm before buying)

| | Azure for Students (recommended) | AWS free plan | Oracle Always Free |
| --- | --- | --- | --- |
| Instance | B2als_v2, 2 vCPU / 4 GB, Central India | t4g.small 2 vCPU / 2 GB ARM, or a 4 GB type on credits | Ampere A1, 2 OCPU / 12 GB ARM |
| Monthly cost | about $27 (VM $17.96 + IPv4 $3.65 + 64 GB disk $5.28) | t4g.small about $8 + IPv4 $3.65 + disk | $0 |
| Paid by | $100 student credit for 12 months, about 3.7 months of this VM | $100 to $200 new-account credit, 6 months | Always Free allowance |
| Card | none | required | required; some Indian cards are declined (unconfirmed) |
| Sandbox | full VM, works in principle | full VM | full VM, but ARM: this image is untested on ARM |
| Risks | student subscriptions can restrict regions and sizes | account closes when credit or 6 months end; 2 GB is tight | idle instances are reclaimed; capacity shortages |

Paid fallback: OVHcloud VPS-1 (2 vCPU / 4 GB), about ₹496 a month with tax. Checked and unsuitable:
Railway, Render and Vercel (no VM, so no sandbox), Google's free e2-micro (1 GB), DigitalOcean (left the
student pack), Hetzner (smallest plans unavailable at the time). Fly.io runs microVMs but the sandbox there
is unverified. No account was opened and the sandbox was not run on any of these providers: the first thing
to do on a new server is `deploy/ctl.sh deploy`, whose smoke test fails if isolation is not real. If it
fails, the judge reports itself unavailable and coding questions go to human review; code is never run
without isolation.

### What is verified where

| | Local Docker host | CI (`compose` job) | Public server |
| --- | --- | --- | --- |
| Image build, start, migrations on an empty PostgreSQL | yes | yes | no |
| Smoke test (settings, sandbox isolation, judge boundaries, HTTPS, redirect, headers) | yes | yes | no |
| Full synthetic workflow in the stack | yes | yes | no |
| Backup, restore, demo reset, data after restart | yes | yes | no |
| Graceful stop and automatic restart of the app | yes | no | no |
| Browser suites through Caddy with the security headers (workflows 26/26, WebRTC 6/6) | yes, with the demo password enabled for the test | no | no |
| Hosted models and Future AGI export from inside the stack | yes (one reply, 7 of 7 spans) | no (no keys in CI) | no |
| Real certificate from a public issuer, `setup-server` on a fresh VM, ARM | no | no | no |

### Known limits

- One app process; the request limit and the daily model budget are counted in memory and reset on restart.
- Video in group discussions uses public STUN only, no TURN relay: participants behind strict NAT fall back
  to text.
- Rollback does not undo a migration; restore the backup `update` took.
- No external uptime or error monitoring is set up; `deploy/ctl.sh status` and container health checks only.

## Database

```bash
alembic upgrade head                 # new database
alembic stamp head                   # adopt a database created before migrations existed (tested)
alembic revision --autogenerate -m "describe change" && alembic upgrade head
```

