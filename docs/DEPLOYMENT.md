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
