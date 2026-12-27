#!/bin/sh
# Validate configuration before touching the database, migrate, then run one application worker.
set -eu
cd /app
python - <<'PY'
from thenewhr.config import production_config_errors, settings
errors = production_config_errors()
if not (settings.frontend_dist / "index.html").is_file():
    errors.append("Frontend build is missing.")
if errors:
    raise SystemExit("Deployment configuration invalid: " + " ".join(errors))
PY
alembic upgrade head
exec python -m uvicorn thenewhr.main:app --host 0.0.0.0 --port "${PORT:-8080}" --workers 1
