FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    THENEWHR_DB=/data/thenewhr_v2.sqlite \
    THENEWHR_DEMO_MODE=1 \
    THENEWHR_FRONTEND_DIST=/app/frontend/dist

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN mkdir -p /data

EXPOSE 8080
CMD ["python", "-m", "uvicorn", "thenewhr.main:app", "--host", "0.0.0.0", "--port", "8080"]
