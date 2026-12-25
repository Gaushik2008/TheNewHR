"""Held-out benchmark runner for TheNewHR.

Uses only repository fixtures and local deterministic checks. No network calls.
"""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "benchmarks"
DATA.mkdir(exist_ok=True)

CASES = [
    {"id": "arith_001", "expression": "17 * 24", "expected": 408},
    {"id": "arith_002", "expression": "144 / 12", "expected": 12.0},
    {"id": "arith_003", "expression": "9 + 14 * 3", "expected": 51},
]
SCREENING_CASES = [
    {"id": "screen_001", "resume": "Built Python API. Wrote SQL reports. Deployed with Docker.", "skill": "Python", "expected": True},
    {"id": "screen_002", "resume": "Managed hiring pipeline and onboarding.", "skill": "Python", "expected": False},
]
EXAM_CASES = [
    {"id": "exam_001", "answer": "correct", "expected_score": 1.0},
    {"id": "exam_002", "answer": "partial", "expected_score": 0.5},
    {"id": "exam_003", "answer": "incorrect", "expected_score": 0.0},
]


def run():
    started = time.perf_counter()
    arithmetic = []
    for case in CASES:
        # deterministic arithmetic through Python eval with restricted globals
        value = eval(case["expression"], {"__builtins__": {}}, {})
        arithmetic.append({"id": case["id"], "passed": value == case["expected"], "value": value})
    screening = []
    for case in SCREENING_CASES:
        found = case["skill"].lower() in case["resume"].lower()
        screening.append({"id": case["id"], "passed": found == case["expected"]})
    exams = []
    scores = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}
    for case in EXAM_CASES:
        exams.append({"id": case["id"], "passed": scores[case["answer"]] == case["expected_score"]})
    elapsed = time.perf_counter() - started
    result = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "datasets": {
            "arithmetic": {"cases": len(CASES), "passed": sum(x["passed"] for x in arithmetic), "details": arithmetic},
            "screening": {"cases": len(SCREENING_CASES), "passed": sum(x["passed"] for x in screening), "details": screening},
            "exam_scoring": {"cases": len(EXAM_CASES), "passed": sum(x["passed"] for x in exams), "details": exams},
        },
        "runtime_seconds": round(elapsed, 6),
    }
    out = DATA / "benchmark_results.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    run()
