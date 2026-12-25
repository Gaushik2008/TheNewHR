# Deployment

## Local (verified)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
bash scripts/run_local.sh           # http://127.0.0.1:8080
```

Verified on Python 3.10.12 with the package versions pinned in `requirements.txt`. Node 22 was used only
to build the frontend. The built frontend is in `frontend/dist`; the server serves it at `/`.
API docs: `/api/docs`.

Environment variables are listed in `.env.example`. Important ones:

| Variable | Default | Meaning |
| --- | --- | --- |
| `THENEWHR_DB` | `thenewhr_v2.sqlite` | SQLite file path |
| `THENEWHR_DB_URL` | — | Full SQLAlchemy URL (alternative to `THENEWHR_DB`) |
| `THENEWHR_JWT_SECRET` | random, stored in `.thenewhr_secret` | Token signing secret |
| `THENEWHR_TOKEN_TTL_HOURS` | `12` | Token lifetime |
| `THENEWHR_DEMO_MODE` | `1` | Seed the synthetic demo organisation and HR users |
| `THENEWHR_FRONTEND_DIST` | `frontend/dist` | Built SPA directory |
| `THENEWHR_MAX_UPLOAD_BYTES` | `5242880` | Upload size limit |
| `THENEWHR_SANDBOX_TIMEOUT` / `_MEMORY_MB` | `5` / `256` | Sandbox limits |
| `FI_API_KEY`, `FI_SECRET_KEY` | empty | Future AGI cloud Observe (not tested here) |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | empty / 465 | Real email delivery (not tested here) |

## Rebuilding the frontend

```bash
cd frontend
npm install
npm run typecheck
npm run build
```

The default build expects the API on the same origin. For development, `npm run dev` serves on
`127.0.0.1:5173` and proxies `/api` to `127.0.0.1:8000` (adjust the port or run uvicorn on 8000).

## Docker

```bash
docker build -t thenewhr .
docker run --rm -p 127.0.0.1:8080:8080 -v thenewhr_data:/data thenewhr
# or
docker compose up --build
```

The Dockerfile uses `python:3.12-slim`, installs `requirements.txt`, copies the built `frontend/dist`,
stores the SQLite database in `/data`, and starts uvicorn on port 8080. Docker build and a container health check were verified on 2026-12-25 (image `thenewhr:readiness`; `/api/health` returned 200).

## Production notes (not fully implemented)

* **Database:** models use portable SQLAlchemy types and are intended to be PostgreSQL-compatible, but
  only SQLite was tested. There is no Alembic migration history; `create_all` creates tables at startup.
  Add migrations before relying on schema evolution or PostgreSQL.
* **Sandbox isolation:** run candidate code in a separate network-disabled worker/container. Network
  namespace isolation (`unshare -n`) is unavailable on the test host and reported as not active.
* **TLS and proxy:** terminate TLS at a reverse proxy; add rate limiting and request size limits at the
  proxy. Tokens are bearer tokens stored in browser `localStorage`.
* **Secrets:** set a strong `THENEWHR_JWT_SECRET`; disable `THENEWHR_DEMO_MODE` and remove demo accounts
  for any shared deployment. Change the demo passwords first if you keep them locally.
* **Email:** configure SMTP and verify delivery and bounces before sending real messages.
* **Data protection:** use synthetic data for demos. Review `docs/SECURITY_AND_PRIVACY.md` and complete a
  legal/privacy review before processing real applicant data. Retention/erasure workflows are incomplete.
* **Backups:** back up the SQLite file or configured database; audit events are stored in the same database.
