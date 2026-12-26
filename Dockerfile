FROM node:22-bookworm-slim AS frontend-build
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim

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
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
COPY --from=frontend-build /frontend/dist /app/frontend/dist
RUN useradd --create-home --uid 10001 app && mkdir -p /data && chown -R app:app /data /app
USER app

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/api/live', timeout=3).status == 200 else 1)"
# Migrations run first; an existing pre-migration SQLite file is adopted by create_all + stamp in docs/DEPLOYMENT.md.
CMD ["sh", "deploy/start.sh"]
