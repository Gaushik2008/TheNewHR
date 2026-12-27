# Stage 1: build the frontend from source, so the image never depends on a stale committed build.
FROM node:22-alpine@sha256:83d923b3c7447fd998cbada9d918d67f64efc7375a104f4ce681f0e8cd496400 AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# Stage 2: the runtime image, used for both the application and the judge worker.
FROM python:3.11-slim-bookworm@sha256:239247b4474bd06f64928957080b8b3f0e6b889288c1d1c9cbe77ad489628254

# bubblewrap isolates candidate code; the compilers and runtimes are what the coding judge runs.
RUN apt-get update && apt-get install -y --no-install-recommends \
        bubblewrap gcc g++ libc6-dev nodejs default-jdk-headless \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    THENEWHR_ENV=production \
    THENEWHR_DB=/data/thenewhr_v2.sqlite \
    THENEWHR_FRONTEND_DIST=/app/frontend/dist

WORKDIR /app

COPY requirements.txt ./
# LiteLLM comes in only as a dependency of the Future AGI evaluator SDK. The service never needs it
# (THENEWHR_FI_LOCAL_EVALS=0 path, Guard scanners and trace export work without it), so its advisories
# are kept out of the runtime image. The check fails the build if that ever stops being true.
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y litellm \
    && python -c "import importlib.util as u; assert u.find_spec('litellm') is None; import fi_instrumentation; from fi.evals.guardrails.scanners import ScannerPipeline"

COPY . .
COPY --from=frontend /build/dist ./frontend/dist
RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown -R app:app /data /app
USER app

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/api/live', timeout=3).status == 200 else 1)"
# Migrations run first. exec hands signals to uvicorn so a stop is a graceful shutdown.
CMD ["sh", "-c", "alembic upgrade head && exec python -m uvicorn thenewhr.main:app --host 0.0.0.0 --port 8080"]
