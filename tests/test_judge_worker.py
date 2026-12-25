"""The dedicated judge worker: authenticated jobs, no application code, fail-closed dispatch."""
from __future__ import annotations

import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from thenewhr import judge_service, sandbox

TOKEN = "test-judge-token-0123456789"


@pytest.fixture()
def worker(monkeypatch):
    """Route the application's HTTP calls to the worker app in-process."""
    monkeypatch.setattr(judge_service, "TOKEN", TOKEN)
    client = TestClient(judge_service.app)

    class Http:
        @staticmethod
        def get(url, **kw):
            return client.get(url.replace("http://judge", ""), headers=kw.get("headers"))

        @staticmethod
        def post(url, **kw):
            return client.post(url.replace("http://judge", ""), headers=kw.get("headers"), json=kw.get("json"))

    monkeypatch.setattr(sandbox, "httpx", Http)
    monkeypatch.setenv("THENEWHR_JUDGE_URL", "http://judge")
    monkeypatch.setenv("THENEWHR_JUDGE_TOKEN", TOKEN)
    sandbox._remote_cache.update(at=0.0, status=None)
    yield client
    sandbox._remote_cache.update(at=0.0, status=None)


def test_worker_rejects_unauthenticated_and_tokenless_jobs(worker, monkeypatch):
    job = {"language": "python", "code": "print(1)"}
    assert worker.post("/run", json=job).status_code == 401
    assert worker.post("/run", json=job, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert worker.get("/status").status_code == 401
    monkeypatch.setattr(judge_service, "TOKEN", "")  # a worker started without a token accepts nothing
    assert worker.post("/run", json=job, headers={"Authorization": "Bearer "}).status_code == 401
    assert worker.get("/live").status_code == 200


def test_application_runs_all_languages_through_the_worker(worker, monkeypatch):
    called = []
    monkeypatch.setattr(sandbox, "_bwrap_prefix", lambda w, real=sandbox._bwrap_prefix: called.append(1) or real(w))
    status = sandbox.isolation_status()
    assert status["mode"] == "remote_worker:bwrap" and status["available"] and status["network_isolated"]
    programs = {
        "python": "print(int(input()) * 2)",
        "javascript": "console.log(parseInt(require('fs').readFileSync(0, 'utf8')) * 2)",
        "c": "#include <stdio.h>\nint main(){int n;scanf(\"%d\",&n);printf(\"%d\\n\",n*2);return 0;}",
        "cpp": "#include <iostream>\nint main(){int n;std::cin>>n;std::cout<<n*2<<\"\\n\";}",
        "java": "import java.util.*;public class Main{public static void main(String[] a){System.out.println(new Scanner(System.in).nextInt()*2);}}",
    }
    for language, code in programs.items():
        if not sandbox.available_languages()[language]:
            continue
        result = sandbox.run_code(language, code, stdin="21\n", timeout=8)
        assert (result.status, result.stdout.strip()) == ("ok", "42"), (language, result)
        assert result.network_isolated and result.filesystem_isolated
    assert called  # the work really happened in the worker's sandbox


def test_unreachable_worker_fails_closed(monkeypatch):
    monkeypatch.setenv("THENEWHR_JUDGE_URL", "http://127.0.0.1:9")  # nothing listens here
    monkeypatch.setenv("THENEWHR_JUDGE_TOKEN", TOKEN)
    sandbox._remote_cache.update(at=0.0, status=None)
    ran_locally = []
    monkeypatch.setattr(sandbox, "_run_local", lambda *a, **k: ran_locally.append(1))
    result = sandbox.run_code("python", "print('must not run')")
    assert result.status == "unavailable" and "No insecure fallback" in result.error and not ran_locally
    assert sandbox.isolation_status()["available"] is False
    assert not any(sandbox.available_languages().values())
    sandbox._remote_cache.update(at=0.0, status=None)


def test_worker_process_loads_no_database_or_application_modules():
    code = ("import sys, thenewhr.judge_service\n"
            "bad = [m for m in sys.modules if m.startswith('sqlalchemy') or m in "
            "('thenewhr.db', 'thenewhr.models', 'thenewhr.main', 'thenewhr.security')]\n"
            "print(bad)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "[]", out.stdout + out.stderr
