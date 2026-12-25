"""Small load test against a running server. Synthetic data only.

    PYTHONPATH=. python3 scripts/load_test.py --base-url http://127.0.0.1:8099 --applications 100 --concurrency 20

Measures latency percentiles per operation and the server's memory before and after.
Results go to benchmarks/load_test_results.json. Only what was run is reported.
"""
from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

HR = {"email": "hr@thenewhr.local", "password": "demo1234"}  # synthetic demo account


def pct(values: list[float], p: float) -> float:
    values = sorted(values)
    return round(values[min(len(values) - 1, int(len(values) * p))], 1)


def timed(samples: dict, name: str, fn):
    started = time.perf_counter()
    response = fn()
    samples.setdefault(name, []).append((time.perf_counter() - started) * 1000)
    if response.status_code >= 400:
        samples.setdefault(name + ":errors", []).append(response.status_code)
    return response


def rss_mb(port: str) -> float | None:
    try:
        pid = subprocess.run(["pgrep", "-f", f"uvicorn thenewhr.main:app.*--port {port}"],
                             capture_output=True, text=True).stdout.split()[0]
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 1)
    except (IndexError, OSError):
        return None
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8099")
    parser.add_argument("--applications", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=20)
    args = parser.parse_args()
    port = args.base_url.rsplit(":", 1)[-1]
    samples: dict[str, list] = {}
    client = httpx.Client(base_url=args.base_url, timeout=60)
    token = client.post("/api/auth/login", json=HR).json()["token"]
    H = {"Authorization": f"Bearer {token}"}
    campaign = client.post("/api/campaigns", headers=H, json={
        "source_text": "Hire 3 software developers. Conduct an aptitude test and a technical exam.",
        "required_skills": ["Python", "SQL", "Docker"]}).json()
    client.post(f"/api/campaigns/{campaign['id']}/activate", headers=H)
    memory_before = rss_mb(port)
    run_id = int(time.time())

    def apply(i: int) -> None:
        timed(samples, "submit_application", lambda: client.post("/api/portal/applications", data={
            "campaign_id": campaign["id"], "name": f"Load Person {i}", "email": f"load{run_id}-{i}@example.test",
            "resume_text": "Built a Python API for billing.\nWrote SQL reports.\nDeployed services with Docker.\n"}))

    def read(i: int) -> None:
        timed(samples, "health", lambda: client.get("/api/health"))
        timed(samples, "list_applications", lambda: client.get(f"/api/campaigns/{campaign['id']}/applications", headers=H))
        timed(samples, "campaign_overview", lambda: client.get(f"/api/campaigns/{campaign['id']}", headers=H))

    started = time.perf_counter()
    with ThreadPoolExecutor(args.concurrency) as pool:
        list(pool.map(apply, range(args.applications)))
    apply_seconds = time.perf_counter() - started
    with ThreadPoolExecutor(args.concurrency) as pool:
        list(pool.map(read, range(args.applications)))
    review = timed(samples, "evidence_review_all", lambda: client.post(f"/api/campaigns/{campaign['id']}/evidence-review", headers=H))
    stored = len(client.get(f"/api/campaigns/{campaign['id']}/applications", headers=H).json()["applications"])
    result = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "applications": args.applications, "concurrency": args.concurrency, "applications_stored": stored,
        "applications_per_second": round(args.applications / apply_seconds, 1),
        "evidence_review_status": review.status_code,
        "server_rss_mb": {"before": memory_before, "after": rss_mb(port)},
        "latency_ms": {name: {"n": len(v), "p50": round(statistics.median(v), 1), "p95": pct(v, 0.95), "p99": pct(v, 0.99),
                              "max": round(max(v), 1)} for name, v in samples.items() if not name.endswith(":errors")},
        "errors": {name: len(v) for name, v in samples.items() if name.endswith(":errors")},
    }
    out = Path(__file__).resolve().parents[1] / "benchmarks" / "load_test_results.json"
    history = json.loads(out.read_text()) if out.exists() else []
    out.write_text(json.dumps([*history, result], indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
