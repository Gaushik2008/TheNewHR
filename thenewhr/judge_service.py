"""Judge worker: the only process that executes candidate code.

It imports nothing but the sandbox. It has no database URL, no application secrets and, in the
Compose stack, no route to the database or the internet. Every job must carry the shared token.

    THENEWHR_JUDGE_TOKEN=... uvicorn thenewhr.judge_service:app --host 0.0.0.0 --port 8090
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import asdict

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from . import sandbox

app = FastAPI(title="TheNewHR judge worker", docs_url=None, redoc_url=None, openapi_url=None)
log = logging.getLogger("thenewhr.judge")
TOKEN = os.getenv("THENEWHR_JUDGE_TOKEN", "")


class Job(BaseModel):
    language: str = Field(max_length=20)
    code: str = Field(max_length=sandbox.MAX_CODE_CHARS)
    stdin: str = Field(default="", max_length=100_000)
    timeout: float | None = Field(default=None, gt=0, le=10)
    memory_mb: int | None = Field(default=None, ge=16, le=512)


def authorised(authorization: str = Header(default="")) -> None:
    # Fail closed: a worker started without a token accepts nothing.
    if len(TOKEN) < 16 or not hmac.compare_digest(authorization.encode(), f"Bearer {TOKEN}".encode()):
        raise HTTPException(status_code=401, detail="Invalid judge token.")


@app.get("/live")
def live() -> dict:
    return {"status": "alive"}


@app.get("/status", dependencies=[Depends(authorised)])
def status() -> dict:
    return sandbox.local_summary()


@app.post("/run", dependencies=[Depends(authorised)])
def run(job: Job) -> dict:
    started = time.perf_counter()
    result = sandbox._run_local(job.language, job.code, stdin=job.stdin, timeout=job.timeout, memory_mb=job.memory_mb)
    # Audit line: what ran and how it ended, never the code or its output.
    log.info(json.dumps({
        "job": hashlib.sha256(job.code.encode()).hexdigest()[:16], "language": job.language, "status": result.status,
        "exit_code": result.exit_code, "runtime_ms": result.runtime_ms, "isolation": result.isolation,
        "wall_ms": round((time.perf_counter() - started) * 1000, 1),
    }))
    return asdict(result)
