#!/usr/bin/env bash
# Start the TheNewHR platform on http://127.0.0.1:8080
set -euo pipefail
cd "$(dirname "$0")/.."

export PYTHONPATH="$PWD"

if [ ! -f frontend/dist/index.html ]; then
  echo "Frontend build not found. Build it with:"
  echo "  cd frontend && npm install && npm run build"
  echo "(The API and /api/docs will still work without the frontend build.)"
fi

exec python3 -m uvicorn thenewhr.main:app --host 127.0.0.1 --port 8080
