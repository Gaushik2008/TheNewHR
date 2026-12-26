# Deployment

**Status: local and container deployment verified. There is no public URL.**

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

Not verified: the stack on this workstation (no Docker daemon access), an optional local model inside
Compose, and running several app replicas.

## Mode C: production-oriented (not deployed)

| Setting | Value |
| --- | --- |
| `THENEWHR_ENV` | `production` (demo accounts are then off unless `THENEWHR_DEMO_MODE=1`) |
| `THENEWHR_JWT_SECRET` | a long random string |
| `THENEWHR_DB_URL` | `postgresql+psycopg://user:password@host:5432/thenewhr` |
| `THENEWHR_JUDGE_URL`, `THENEWHR_JUDGE_TOKEN` | the judge worker's address and a random token of at least 32 characters |
| `THENEWHR_LLM_PROVIDER` | for example `nvidia_nim,ollama` (fallback chain); provider keys as in `.env.example` |
| `FI_API_KEY`, `FI_SECRET_KEY` | enables Future AGI Observe export |
| `EMAIL_WEBHOOK_SECRET` | required before the email webhook accepts anything |
| `SMTP_*` or `GMAIL_ACCESS_TOKEN` or `GRAPH_ACCESS_TOKEN` | real delivery; without them mail stays in the simulated outbox |

Production refuses to start with demo mode, default or short secrets, SQLite or no judge worker.
Probes: `/api/live` (liveness), `/api/health` (database, sandbox, providers). Logs: one JSON line per
request on the `thenewhr.access` logger.

## Database

```bash
alembic upgrade head                 # new database
alembic stamp head                   # adopt a database created before migrations existed (tested)
alembic revision --autogenerate -m "describe change" && alembic upgrade head
```

Backup and restore (procedures, not exercised against a production database):

```bash
# PostgreSQL
pg_dump --format=custom "$DATABASE_URL" > thenewhr-$(date +%F).dump
pg_restore --clean --dbname "$DATABASE_URL" thenewhr-2026-12-25.dump
# SQLite (safe while the app runs)
sqlite3 thenewhr_v2.sqlite ".backup 'backup.sqlite'"
```

Rollback: redeploy the previous image tag, then `alembic downgrade -1` if that release added a migration.

## Hosting

No provider was chosen and prices were not checked. Any host that runs a container with the three
security options above (or a VM) and offers PostgreSQL will do; platforms that forbid those options can
run everything except the coding judge.


## Deployment architecture for a public demo (prepared 2026-12-26, not deployed)

```mermaid
flowchart LR
  U[HR and candidates] -->|HTTPS| P[Reverse proxy with TLS]
  P --> A[app container: FastAPI + built frontend + autopilot worker threads]
  A --> D[(PostgreSQL 16)]
  A -->|job token, internal network only| J[judge container: bubblewrap sandbox]
  A -->|redacted text, HTTPS| N[NVIDIA NIM: Super 120B, Lightning 30B]
  A -->|redacted events, HTTPS| F[Future AGI Observe]
  A -.->|optional, same host| O[Ollama qwen3.5:4b]
```

- **Frontend:** built into the image and served by the app; no separate host is needed.
- **Backend:** one `app` container. Background work (autopilot runs) is done by durable, database-checkpointed
  steps inside the app process, so there is no separate worker service; run one replica (several are untested).
- **PostgreSQL:** the Compose `db` service or a managed PostgreSQL 16; migrations run when the app starts.
- **Coding judge:** the `judge` container, the only place candidate code runs. It needs user namespaces
  (`seccomp=unconfined`, `apparmor=unconfined` for that container only), so it needs a real VM or a host that
  allows those options. Platforms that run containers without them cannot host the judge.
- **NVIDIA NIM and Future AGI:** outbound HTTPS from the app only; keys from the host's secret store.

### Hosting options (check current prices and limits before choosing; none has been tried)

| Option | Fits | Notes |
| --- | --- | --- |
| One small VM (2 vCPU, 4 GB) with Docker Compose, for example a cloud free-tier ARM or x86 instance | Everything, including the judge | The only option that runs the whole stack as tested in CI. Add Caddy or nginx for TLS. Recommended |
| Container platform (Render, Railway, Fly.io) plus managed PostgreSQL (Neon, Supabase) | App and database | The judge's security options are usually not allowed; coding questions would report "sandbox unavailable" unless the judge runs on a VM |
| App on a container platform, judge on a small VM | Everything | Two places to operate; the judge address must not be public (private network or firewall to the app only) |

Resources: app 1 vCPU and 1 GB; judge up to 2 vCPU and 2 GB (capped in Compose); PostgreSQL 0.5 GB; about 2 GB
disk for images. The optional local model needs about 4 GB more and is slow on CPU; with NVIDIA NIM it is not needed.

### Commands (VM with Docker)

    git clone https://github.com/Gaushik2008/TheNewHR && cd TheNewHR
    cat > .env <<'EOF'            # git-ignored; chmod 600 .env
    THENEWHR_ENV=production       # for a judged demo with the synthetic accounts use development and THENEWHR_DEMO_MODE=1 (see below)
    THENEWHR_JWT_SECRET=<48+ random characters>
    THENEWHR_JUDGE_TOKEN=<32+ random characters>
    POSTGRES_PASSWORD=<random>
    THENEWHR_LLM_PROVIDER=nvidia_nim
    NVIDIA_NIM_API_KEY=<key>
    FI_API_KEY=<key>
    FI_SECRET_KEY=<key>
    EOF
    docker compose up -d --build
    curl -sf http://127.0.0.1:8080/api/live && curl -s http://127.0.0.1:8080/api/health

Production refuses to start with default or short secrets, SQLite, no judge, or demo mode (demo mode seeds
accounts with a published password). So there are two honest choices for a public demo: run as
`THENEWHR_ENV=development` with `THENEWHR_DEMO_MODE=1`, the strong secrets above and synthetic data only, and say
that it is a demo instance; or run as production without the demo accounts. In production the Future AGI SDK
evaluators are off by default (set `THENEWHR_FI_LOCAL_EVALS=1` to show them, accepting that LiteLLM is then loaded).

### Health checks and rollback

- Liveness: `GET /api/live`. Readiness: `GET /api/health` (database, sandbox verified through the judge,
  model providers, Future AGI configured). Models: `GET /api/llm/status`.
- After a deploy: run `python scripts/demo_end_to_end.py --base-url <url>` against a demo instance and check
  that it exits 0.
- Rollback: `git checkout <previous tag or commit> && docker compose up -d --build`; if the release added a
  migration, `docker compose exec app alembic downgrade -1` first. Back up before every deploy:
  `docker compose exec db pg_dump -U thenewhr --format=custom thenewhr > backup-$(date +%F).dump`.

**Not done:** nothing is deployed, no hosting was bought, and this stack has only run in CI.
