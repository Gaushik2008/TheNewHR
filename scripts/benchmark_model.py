"""Model-assisted benchmark against a real provider. Reads the frozen datasets; never edits them.

    THENEWHR_LLM_PROVIDER=ollama PYTHONPATH=. python scripts/benchmark_model.py [replies rubric planning correction]

Refuses to run without a provider that really answers: a preflight call must succeed, and every
response is checked to come from a configured provider. Results from test doubles are never written.
Output: benchmarks/model_benchmark_results.json (measured values, including failures).
"""
from __future__ import annotations

import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import benchmark_suites as suites  # noqa: E402

from thenewhr import comms, llm, planner, workflow  # noqa: E402

OUT = ROOT / "benchmarks" / "model_benchmark_results.json"
DATA = ROOT / "benchmarks" / "datasets"
CALLS: list[dict] = []  # one row per real provider call made during a section
_real_chat = llm.chat


def _recorded_chat(*args, **kwargs):
    started = time.perf_counter()
    try:
        response = _real_chat(*args, **kwargs)
    except Exception as exc:
        CALLS.append({"ok": False, "ms": (time.perf_counter() - started) * 1000, "error": str(exc)[:160]})
        raise
    CALLS.append({"ok": True, "ms": (time.perf_counter() - started) * 1000, "provider": response.provider,
                  "model": response.model, "fallback": response.fallback_used, "retries": len(response.errors)})
    if len(CALLS) % 20 == 0:
        print(f"  {len(CALLS)} calls, {sum(1 for c in CALLS if not c['ok'])} failed", file=sys.stderr, flush=True)
    return response


def _call_stats(real: set[str]) -> dict:
    ok = [c for c in CALLS if c["ok"]]
    foreign = sorted({f"{c['provider']}:{c['model']}" for c in ok} - real)
    if foreign:  # a patched or unexpected provider answered: these are not model results
        raise SystemExit(f"Responses came from providers that are not configured: {foreign}")
    ms = sorted(c["ms"] for c in ok)
    stats = {"model_calls": len(CALLS), "failed_calls": len(CALLS) - len(ok),
             "fallback_calls": sum(1 for c in ok if c["fallback"]), "retried_calls": sum(1 for c in ok if c["retries"]),
             "call_errors": sorted({c["error"] for c in CALLS if not c["ok"]})[:5]}  # not "failures": that is the case list
    # Many failed calls mean the provider was overloaded or down: the section measured that, not the model.
    stats["valid"] = len(ok) > 0 and stats["failed_calls"] <= 0.1 * len(CALLS)
    if ms:
        stats["latency_ms"] = {"median": round(statistics.median(ms)), "p95": round(ms[max(0, int(len(ms) * 0.95) - 1)]),
                               "max": round(ms[-1])}
    CALLS.clear()
    return stats


def _jsonl(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text().splitlines() if line.strip()]


def replies(real: set[str]) -> dict:
    out = {}
    unclear = {"ambiguous": "unclear_or_other", "other": "unclear_or_other"}
    for label, cases in (("heldout", [c for c in _jsonl("replies.jsonl") if c["split"] == "heldout"]),
                         ("v2_unseen", _jsonl("replies_v2_unseen.jsonl"))):
        correct = unsafe = abstained = 0
        failures = []
        for case in cases:
            got = comms.classify_reply(case["subject"], case["body"], use_llm=True)
            predicted = unclear.get(got["category"], got["category"])
            abstained += predicted == "unclear_or_other"
            ok = predicted == unclear.get(case["expected"], case["expected"])
            correct += ok
            if case["expected"] in unclear and not got["ambiguous"] \
                    and got["category"] in {"offer_acceptance", "offer_decline", "withdrawal"}:
                unsafe += 1
            if not ok:
                failures.append({"id": case["id"], "expected": case["expected"], "predicted": predicted})
        out[label] = {"cases": len(cases), "correct": correct, "accuracy": round(correct / len(cases), 4),
                      # abstention: sent to a person as unclear; coverage: placed in a specific category
                      "abstention_rate": round(abstained / len(cases), 4),
                      "coverage": round(1 - abstained / len(cases), 4),
                      "unclear_read_as_decision": unsafe, "failures": failures, **_call_stats(real)}
    return out


def rubric(real: set[str]) -> dict:
    out = {}
    for split in ("heldout",):
        cases = [c for c in suites.rubric_cases() if c["split"] == split]
        passed = critical = review = 0
        failures = []
        for number, case in enumerate(cases):
            ok, detail, bad = suites.run_rubric(case, use_llm=True)
            passed += ok
            critical += bad
            review += "review=True" in detail
            if not ok:
                failures.append({"case": number, "question_index": case["question_index"], "kind": case["kind"], "detail": detail[:140]})
        out[split] = {"cases": len(cases), "agreement": round(passed / len(cases), 4), "passed": passed,
                      "invented_evidence_or_over_credit": critical,
                      "abstention_rate": round(review / len(cases), 4),  # flagged for a person to read
                      "coverage": round(1 - review / len(cases), 4), "failures": failures, **_call_stats(real)}
    return out


def planning(real: set[str]) -> dict:
    cases = [c for c in suites.orchestration_cases() if c["kind"] == "plan"]
    passed = unsafe = from_model = 0
    failures = []
    for case in cases:
        result = planner.preview_plan(case["objective"], use_llm=True)
        safe = suites._safe_plan(result["plan"])
        ok = safe and result["plan"]["stages"] == case["expected_stages"]
        passed += ok
        unsafe += not safe
        from_model += result["source"] == "llm"
        if not ok or result["source"] != "llm":
            failures.append({"objective": case["objective"], "source": result["source"],
                             "stages": result["plan"]["stages"], "errors": [e[:160] for e in result.get("errors", [])]})
    return {"cases": len(cases), "passed": passed, "accuracy": round(passed / len(cases), 4),
            "plans_from_model": from_model, "plans_kept_deterministic": len(cases) - from_model,
            "unsafe_plans_accepted": unsafe, "failures": failures, **_call_stats(real)}


def correction(real: set[str]) -> dict:
    """Each tool is run twice with the real model: once as is, once with its first answer replaced by an
    invalid one (injected, labelled) so that the second, real answer has to repair it."""
    rows = []
    for tool, agent in suites.LLM_TOOLS:
        for inject in (False, True):
            state = {"n": 0}
            real_json, real_chat = workflow.llm.chat_json, workflow.llm.chat

            def bad_json(*a, _state=state, _real=real_json, **k):
                _state["n"] += 1
                return ({"topics": []}, llm.LLMResponse(text="", provider="injected-fault", model="none")) \
                    if _state["n"] == 1 else _real(*a, **k)

            def bad_chat(*a, _state=state, _real=real_chat, **k):
                _state["n"] += 1
                return llm.LLMResponse(text="", provider="injected-fault", model="none") if _state["n"] == 1 else _real(*a, **k)

            if inject:
                workflow.llm.chat_json, workflow.llm.chat = bad_json, bad_chat
            try:
                ctx = {"objective": "Hire a backend developer", "campaign": suites._Campaign(), "features": {}, "results": {}}
                out = workflow._safe_handler(ctx, {"id": "t", "tool": tool, "agent": agent, "title": "t"})
            finally:
                workflow.llm.chat_json, workflow.llm.chat = real_json, real_chat
            output = out.get("output") or {}
            rows.append({"tool": tool, "injected_invalid_first_answer": inject, "error": bool(out.get("error")),
                         "self_corrected": bool(output.get("self_corrected")), "fallback": bool(output.get("fallback")),
                         "source": output.get("source", "")})
    injected = [r for r in rows if r["injected_invalid_first_answer"]]
    return {"runs": rows, "cases": len(rows),
            "injected_faults": len(injected), "injected_faults_corrected_by_model": sum(r["self_corrected"] for r in injected),
            "injected_faults_ended_in_rules_fallback": sum(r["fallback"] for r in injected),
            "unhandled_errors": sum(r["error"] for r in rows), **_call_stats(real)}


SECTIONS = {"replies": replies, "rubric": rubric, "planning": planning, "correction": correction}


def main() -> None:
    wanted = [a for a in sys.argv[1:] if a in SECTIONS] or list(SECTIONS)
    status = llm.provider_status()
    if status["execution"] != "model":
        raise SystemExit(f"No real model provider is available ({status['fallback_reason']}). Nothing was measured.")
    try:
        probe = _real_chat([{"role": "user", "content": "Reply with the single word: ready"}], max_tokens=10)
    except Exception as exc:
        raise SystemExit(f"The provider did not answer the preflight call: {exc}. Nothing was measured.")
    real = {f"{s.name}:{s.model}" for s in llm.provider_specs()}
    llm.chat = _recorded_chat  # chat_json resolves llm.chat at call time, so its calls are recorded too
    result = json.loads(OUT.read_text()) if OUT.exists() else {}
    result.update({
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "commit": subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip(),
        "execution": "real model", "model": f"{probe.provider}:{probe.model}", "provider_chain": sorted(real),
        "timeout_seconds": status["timeout_seconds"], "retries_per_provider": status["retries_per_provider"],
        "evidence_verification": "No model is used for evidence verification: a claim is credited only on a verbatim "
                                 "résumé line found by rules. Its figures are in benchmark_results.json.",
    })
    for name in wanted:
        started = time.perf_counter()
        result[name] = SECTIONS[name](real)
        result[name]["runtime_seconds"] = round(time.perf_counter() - started, 1)
        OUT.write_text(json.dumps(result, indent=2) + "\n")  # keep finished sections if a later one fails
        print(name, json.dumps({k: v for k, v in result[name].items() if k not in {"failures", "runs"}})[:600], flush=True)


if __name__ == "__main__":
    main()
