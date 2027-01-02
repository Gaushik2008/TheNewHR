# Deployment

**Status (updated 2026-12-31): nothing is publicly deployed by the maintainer and no hosting has been bought;
there is no verified public URL. Two profiles are prepared: (A) a free managed public demo — Render Free web +
Render Free PostgreSQL, with isolated per-judge workspaces and durable quotas, coding execution disabled (the cloud
image is verified in the CI `hosted-demo` job and the new isolation/quota behaviour was verified locally over
real HTTP against PostgreSQL, but not yet on Render); and (B) the full VM stack with the isolated judge
(verified on a local Docker host and in the CI `compose` job). Use synthetic data only.**

## Profile A — free public hackathon demo: Render web + Render PostgreSQL (recommended)

The root `render.yaml` is the **public, anonymous, isolated-workspace** blueprint. Render provisions **both**
the web service and the PostgreSQL database and injects the database credentials automatically
(`THENEWHR_DB_URL` comes from the `thenewhr-demo-db` resource), so no Neon account and no manual connection
string are required. It builds the React frontend from source into `deploy/Dockerfile.cloud`, serves it from
FastAPI over HTTPS, runs `alembic upgrade head` before startup, and Render checks `/api/ready`. Verify current
free allowances before creating resources; do not upgrade or incur charges without approval.

1. Sign in at https://dashboard.render.com/, connect GitHub, choose **New → Blueprint**, select
   `Gaushik2008/TheNewHR` branch `main`. Render reads the root `render.yaml` and builds the cloud image.
2. Verify both resources (web service and `thenewhr-demo-db` database) are on the **free** plan before
   confirming creation.
3. Render injects `THENEWHR_DB_URL` automatically; `THENEWHR_JWT_SECRET` is generated. All durable quotas and
   `THENEWHR_PUBLIC_DEMO=1` are already set in the blueprint.
4. Optional secrets: `NVIDIA_NIM_API_KEY` + set `THENEWHR_LLM_PROVIDER=nvidia_nim` (deterministic rules remain
   the fallback), and `FI_API_KEY` / `FI_SECRET_KEY` for Future AGI export.
5. Deploy, wait for `/api/ready`, copy the real `https://<service>.onrender.com` URL, and open it in an
   incognito window: **Enter the demo as a recruiter** should land in a private seeded workspace. Verify a
   second incognito window cannot see the first window's campaigns.

The app serves frontend and API from the same origin; no CORS or separate frontend host is needed. The default
model is deterministic and email is simulated, so the demo works with no paid keys. Do not configure real email
providers in a public demo.

**Private HR variant:** the password-protected Render profile (Render web + Render-managed Postgres,
`PUBLIC_DEMO=0`) is preserved at `deploy/render.private.yaml`.

Limitations: the managed host cannot guarantee the user-namespace sandbox, so `THENEWHR_SANDBOX_RUNTIME=none`
disables live candidate code execution server-side; the coding UI and clearly labelled prerecorded results stay
for demonstration, and live five-language execution is available only in Profile B. Render free web sleeps after
~15 minutes idle (~1 minute cold start) and Render free PostgreSQL suspends idle compute (the app uses
`pool_pre_ping` to reconnect). Confirm Render's current free-plan limits (RAM, storage, connections, database
expiration) at https://render.com/docs before creating resources; if free Render PostgreSQL is no longer
available, obtain owner approval before selecting an alternative — do not silently select a paid plan. Validate
memory and cold starts on the real instance; this is not production-scale hosting.

Official docs: https://render.com/docs/free · https://render.com/docs/blueprint-spec.

### Verify and populate a deployment

From the local repository with dependencies installed:

```bash
python scripts/smoke_deployment.py https://YOUR-ACTUAL-URL --coding-disabled
# The script prompts privately for the password.
read -rsp 'Private HR password: ' THENEWHR_DEMO_LOGIN_PASSWORD; echo
export THENEWHR_DEMO_LOGIN_PASSWORD
PYTHONPATH=. python scripts/demo_end_to_end.py --base-url https://YOUR-ACTUAL-URL
unset THENEWHR_DEMO_LOGIN_PASSWORD
```

The second command creates and completes a campaign using synthetic résumés. It changes demo data.
Verify campaign evidence, assessment validation, human approvals, communication and agent traces.
On this managed host only the non-coding assessments are available; demonstrate the full coding worker separately on a VM or local installation if needed.

## Full deployment with the coding sandbox: Docker Compose on a VM (verified locally and in CI, not deployed)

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
| Limits | 16 MB request body at the proxy (5 MB per upload in the app), header/body/idle timeouts, 300 s for model-backed responses. Durable PostgreSQL counters enforce per-IP and per-account request rates, login throttling, global/tenant daily model-call and token budgets, model concurrency leases, and assessment/upload/active-campaign/workspace quotas (`THENEWHR_RATE_LIMIT_PER_MINUTE`, `THENEWHR_SESSION_RATE_PER_MINUTE`, `THENEWHR_LLM_DAILY_CALLS`, `THENEWHR_TENANT_DAILY_MODEL_CALLS`, `THENEWHR_MAX_CONCURRENT_MODEL`, `THENEWHR_ASSESSMENT_DAILY`, `THENEWHR_UPLOAD_DAILY`, `THENEWHR_MAX_ACTIVE_CAMPAIGNS`). |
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
| `THENEWHR_PUBLIC_DEMO` | yes | `1` for the open judge demonstration, `0` for private credentials. |
| `THENEWHR_BOOTSTRAP_ADMIN_EMAIL`, `THENEWHR_BOOTSTRAP_ADMIN_PASSWORD` | with `THENEWHR_PUBLIC_DEMO=0` | First HR administrator, created once. |
| `THENEWHR_RATE_LIMIT_PER_MINUTE` | yes in the demo | Requests per client address per minute (compose default 600; the public blueprint sets 600). |
| `THENEWHR_SESSION_RATE_PER_MINUTE` | optional | Requests per authenticated account per minute; public-demo built-in default 240. |
| `THENEWHR_LLM_DAILY_CALLS` | yes in the demo with a model key | Global hosted-model calls per day (compose default 2000); after that the rules and human review take over. |
| `THENEWHR_TENANT_DAILY_MODEL_CALLS`, `THENEWHR_GLOBAL/TENANT_DAILY_TOKENS`, `THENEWHR_MAX_CONCURRENT_MODEL` | optional | Per-workspace call/token budgets and in-flight model concurrency (public defaults 300 calls, 4 concurrent; token caps off unless set). |
| `THENEWHR_ASSESSMENT_DAILY`, `THENEWHR_UPLOAD_DAILY`, `THENEWHR_UPLOAD_BYTES_DAILY`, `THENEWHR_MAX_ACTIVE_CAMPAIGNS` | optional | Durable per-workspace resource quotas; public defaults 40 / 200 / 200 MiB / 12. |
| `THENEWHR_DEMO_WORKSPACE_TTL_HOURS`, `THENEWHR_DEMO_WORKSPACES_PER_IP_HOUR` | optional | Isolated workspace lifetime (24 h) and creation throttle per address (20/h). |
| `THENEWHR_LLM_KILL_SWITCH` | optional | `1` stops all hosted inference immediately (durable admin switch also at `POST /api/admin/llm/kill-switch`); deterministic rules continue. |
| `THENEWHR_USAGE_DAY_RESET_HOUR` | optional | UTC hour (0–23) at which daily buckets roll over. |
| `THENEWHR_LLM_PROVIDER`, `NVIDIA_NIM_API_KEY`, `NVIDIA_NIM_MODEL*`, `NVIDIA_NIM_RPM`, `THENEWHR_LLM_TIMEOUT`, `THENEWHR_LLM_RETRIES` | optional | Hosted models. Without a key the app runs on deterministic rules. |
| `FI_API_KEY`, `FI_SECRET_KEY` | optional | Future AGI trace export. |
| `SMTP_*` | real deployment only | Real email. Forbidden in the public demonstration. |
| `THENEWHR_TOKEN_TTL_HOURS` | optional | Session length (12; capped at 2 in the demonstration). |
| `THENEWHR_BIND`, `THENEWHR_EDGE_SUBNET` | optional | Listen address; Caddy's network if `172.31.250.0/24` overlaps one on the host. |

### Two ways to let people in

- **Private credentials (`THENEWHR_PUBLIC_DEMO=0`):** set `THENEWHR_BOOTSTRAP_ADMIN_PASSWORD` (16+ characters)
  before the first start; the HR administrator is created once on the empty database and you share the
  password privately. This is the same mechanism as the Render path above.
- **Open judge demonstration (`THENEWHR_PUBLIC_DEMO=1`):** no credentials to hand out; described next.

`deploy/compose.public.yml` is an older, smaller overlay on the development Compose file for the private
credentials path. It still works, but it lacks the limits, hardening, backup tooling and smoke test of
`docker-compose.prod.yml`; prefer the commands above.

### Open judge demonstration (`THENEWHR_PUBLIC_DEMO=1`)

Production still refuses `THENEWHR_DEMO_MODE` (the published password). The public demonstration is a
separate, restricted mode on its own server and database:

- The sign-in page shows one button, **Enter the demo as a recruiter**. There is no password: each workspace
  recruiter gets a random password that nobody knows, and the old published password is refused.
- **Each visitor receives a separate isolated organisation** with a compact seeded dataset. One visitor's
  campaigns, candidates, assessments, communications and traces are invisible to every other visitor (404).
  A returning browser resumes the same workspace via an httpOnly `thenewhr_demo` cookie or the
  `X-Demo-Token` header; `POST /api/demo/reset` resets only the caller's own workspace.
- The session is the `recruiter` role, never the administrator, and the JWT lasts at most two hours; the
  workspace itself has a longer TTL (default 24 h) after which it is hard-purged with all child rows.
- Closed routes: two-factor setup, sign-out-everywhere, retention purge, candidate erasure, integrations,
  the model test call, admin usage/kill-switch and mailbox polling (they would affect the host or reach outside).
- Durable quotas bound request rate, workspace creation, model spend/concurrency, assessments, uploads and
  active campaigns; an administrator kill switch stops hosted inference.
- The server refuses to start if real email settings are present, if there is no request limit, if a model
  key has no daily budget, or if the database holds a **non-synthetic** organisation (the shared template and
  all visitor workspaces are flagged synthetic).
- Email and calendar invitations stay in the simulated outbox. Human approval steps are unchanged.
- Candidate code runs only in the judge sandbox on Profile B; on Profile A execution is disabled server-side.
- Candidate side: apply to an open role from the sign-in page and use the reference shown.

Visitors can see only their own workspace; there is no shared cross-visitor dataset anymore.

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

### Hosting comparison (free tiers re-checked 2026-12-31; confirm current terms before creating resources)

**Profile A recommendation: Render Free web (750 h/mo, 512 MB, sleeps after ~15 min)
+ Render Free PostgreSQL.** Render provisions both the web service and the database and injects the
credentials automatically, so no Neon account and no manual connection string are required. Render's own
free Postgres terms (idle suspension, storage, memory, connection limits, database expiration) change; confirm
the current free allowance at https://render.com/docs before creating resources. Current alternatives: Railway
gives a $5 monthly credit on its free plan (0.5 GB/service, sleeps) and Koyeb one 512 MB instance (sleeps after
1 h) — both viable fallbacks; Cloudflare **Containers now require a paid Workers plan** and Pages/Workers cannot
run the Docker/uvicorn/Alembic app unchanged; Vercel Hobby runs ASGI as short functions, not this long-lived
process; Hugging Face **Docker Spaces now require PRO**; GitHub Pages is static-only. No account was opened and
no paid resource created.

For the complete application with the coding judge, the choice is a free/credit VM:

| | Azure for Students (recommended) | AWS free plan | Oracle Always Free |
| --- | --- | --- | --- |
| Instance | B2als_v2, 2 vCPU / 4 GB, Central India | t4g.small 2 vCPU / 2 GB ARM, or a 4 GB type on credits | Ampere A1, 2 OCPU / 12 GB ARM |
| Monthly cost | about $27 (VM $17.96 + IPv4 $3.65 + 64 GB disk $5.28) | t4g.small about $8 + IPv4 $3.65 + disk | $0 |
| Paid by | $100 student credit for 12 months, about 3.7 months of this VM | $100 to $200 new-account credit, 6 months | Always Free allowance |
| Card | none | required | required; some Indian cards are declined (unconfirmed) |
| Sandbox | full VM, works in principle | full VM | full VM, but ARM: this image is untested on ARM |
| Risks | student subscriptions can restrict regions and sizes | account closes when credit or 6 months end; 2 GB is tight | idle instances are reclaimed; capacity shortages |

Paid fallback: OVHcloud VPS-1 (2 vCPU / 4 GB), about ₹496 a month with tax. Checked and unsuitable:
Railway and Vercel (no VM, so no sandbox), Google's free e2-micro (1 GB), DigitalOcean (left the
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
| Isolated demo workspaces + durable quotas over real HTTP on PostgreSQL | yes, 21/21 smoke + 5/10/20/50 concurrent visitors (2026-12-31) | covered by pytest + postgres job | no |
| Future AGI cloud verification after the sprint | yes, 7/7 spans `verify-1798706367` | no keys in CI | no |
| Real certificate from a public issuer, `setup-server` on a fresh VM, ARM | no | no | no |

### Known limits

- One app worker is the tested topology. Request/session/login counters and model budgets are durable in
  PostgreSQL and safe across restarts; the NVIDIA per-minute pacer and in-process locks remain local, and
  background-run recovery assumes a single worker. For several replicas, put the edge rate limit in Caddy/Redis.
- Video in group discussions uses public STUN only, no TURN relay: participants behind strict NAT fall back
  to text.
- Rollback does not undo a migration; restore the backup `update` took.
- No external uptime or error monitoring is set up; `deploy/ctl.sh status` and container health checks only.

## Local development and existing CI stack

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd frontend && npm ci && npm run build && cd ..
bash scripts/run_local.sh
# Full local stack (previously verified by CI; published local demo credentials, loopback only):
docker compose up --build
```

The Compose stack has app, PostgreSQL and a separate isolated judge container. The local demo uses
synthetic data and a labelled simulated outbox. No provider credentials are required.

## Operations

- `/api/live`: process liveness. `/api/ready`: lightweight database + frontend readiness. `/api/health`:
  expanded database, sandbox and provider status (in production only for signed-in HR; anonymous callers get `{"status":"ok"}`). `/api/llm/status`: authenticated provider details.
- Prefer one app replica: durable quotas are safe across replicas, but the in-process NVIDIA pacer, keyed locks and background-run recovery are designed for a single worker.
- Before changing the release, back up the PostgreSQL database (`deploy/ctl.sh backup` on the VM stack; `update` does it for you).
- Rollback by deploying the previous compatible image/commit. Review migration compatibility first; never blindly downgrade stored data.
- On the full VM deployment, only the judge gets relaxed container isolation settings needed for bubblewrap.
  The application container retains its default security restrictions.
- Keep HTTPS enabled, keep the application private credentials and model API keys out of Git,
  rotate credentials after the hackathon, and remove or shut down the demo when no longer needed.
- Production refuses default/shared credentials, SQLite, insecure sandbox policy, or running candidate code locally.
  Hosted configuration is a synthetic demonstration, not a certification of production security or hiring accuracy.
