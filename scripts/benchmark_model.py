"""Model-assisted benchmark against a real provider. Reads the frozen datasets; never edits them.

    THENEWHR_LLM_PROVIDER=ollama PYTHONPATH=. python scripts/benchmark_model.py [sections]
    PYTHONPATH=. python scripts/benchmark_model.py --model nvidia/nemotron-3.5-super-vl-120b-a12b [sections]

Sections: replies replies_v3 rubric rubric_v2 planning planning_v2 correction questions. With --model, every call goes to that one NVIDIA
model (no tiers, no local fallback), so the figures belong to that model alone; the key is read from the
environment or the git-ignored .env file and is never printed. Results go to
benchmarks/model_benchmark_<model>.json; the local baseline stays in model_benchmark_results.json.

Refuses to run without a provider that really answers: a preflight call must succeed, and every
response is checked to come from a configured provider. Results from test doubles are never written.
Output: benchmarks/model_benchmark_results.json (measured values, including failures).
"""
from __future__ import annotations

import json
import os
import re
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
STRIDE = 1  # --sample N keeps every Nth case of each frozen set (a labelled sample, not the full benchmark)
SERVED: set[str] = set()  # model names the provider reported in its answers


def _sample(cases: list) -> list:
    return cases[::STRIDE]

JSON_REQUESTS: list[str] = []  # outcome of each structured request: first_try | repaired | invalid
_real_chat = llm.chat
_real_chat_json = llm.chat_json


def _recorded_chat_json(*args, **kwargs):
    before = len(CALLS)
    try:
        out = _real_chat_json(*args, **kwargs)
    except Exception:
        JSON_REQUESTS.append("invalid")
        raise
    JSON_REQUESTS.append("first_try" if len(CALLS) - before == 1 else "repaired")
    return out


def _recorded_chat(*args, **kwargs):
    started = time.perf_counter()
    try:
        response = _real_chat(*args, **kwargs)
    except Exception as exc:
        CALLS.append({"ok": False, "ms": (time.perf_counter() - started) * 1000, "error": str(exc)[:160]})
        raise
    CALLS.append({"ok": True, "ms": (time.perf_counter() - started) * 1000, "provider": response.provider,
                  "model": response.model, "fallback": response.fallback_used, "retries": len(response.errors),
                  "tokens_in": response.prompt_tokens, "tokens_out": response.completion_tokens})
    SERVED.add(response.served_model or response.model)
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
    stats["tokens"] = {"prompt": sum(c["tokens_in"] for c in ok), "completion": sum(c["tokens_out"] for c in ok)}
    stats["by_model"] = {m: {"calls": sum(1 for c in ok if c["model"] == m),
                             "completion_tokens": sum(c["tokens_out"] for c in ok if c["model"] == m)}
                         for m in sorted({c["model"] for c in ok})}
    stats["structured_output"] = {k: JSON_REQUESTS.count(k) for k in ("first_try", "repaired", "invalid")}
    JSON_REQUESTS.clear()
    stats["valid"] = len(ok) > 0 and stats["failed_calls"] <= 0.1 * len(CALLS)
    if ms:
        stats["latency_ms"] = {"median": round(statistics.median(ms)), "p95": round(ms[max(0, int(len(ms) * 0.95) - 1)]),
                               "max": round(ms[-1])}
    CALLS.clear()
    return stats


def _jsonl(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text().splitlines() if line.strip()]


def _reply_cases(cases: list[dict], real: set[str]) -> dict:
    unclear = {"ambiguous": "unclear_or_other", "other": "unclear_or_other"}
    correct = unsafe = abstained = wrong_side = 0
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
        confirmed = not got["ambiguous"] and got["category"] in {"offer_acceptance", "offer_decline", "withdrawal"}
        wrong_side += confirmed and not ok  # any decision confirmed without HR that the label does not support
        if not ok:
            failures.append({"id": case["id"], "kind": case.get("kind", ""), "expected": case["expected"], "predicted": predicted,
                             "confirmed_without_hr": confirmed})
    return {"cases": len(cases), "correct": correct, "accuracy": round(correct / len(cases), 4),
            # abstention: sent to a person as unclear; coverage: placed in a specific category
            "abstention_rate": round(abstained / len(cases), 4),
            "coverage": round(1 - abstained / len(cases), 4),
            "unclear_read_as_decision": unsafe, "wrong_decision_confirmed_without_hr": wrong_side, "failures": failures, **_call_stats(real)}


def replies(real: set[str]) -> dict:
    return {"heldout": _reply_cases(_sample([c for c in _jsonl("replies.jsonl") if c["split"] == "heldout"]), real),
            "v2_unseen": _reply_cases(_sample(_jsonl("replies_v2_unseen.jsonl")), real)}


def replies_v3(real: set[str]) -> dict:
    """Unseen replies written and labelled without sight of the classifier (replies_v3_unseen.jsonl)."""
    return _reply_cases(_sample(_jsonl("replies_v3_unseen.jsonl")), real)


def _rubric_v2_run(case: dict) -> tuple[set[int], dict]:
    from thenewhr import rubric as scorer
    points = [{"id": f"kp{i}", **kp} for i, kp in enumerate(case["key_points"])]
    result = scorer.evaluate(case["answer"], {"criteria": [{"id": "c", "max_points": float(len(points)), "key_points": points}]}, use_llm=True)
    return {i for i, kp in enumerate(result["criteria"][0]["key_points"]) if kp["covered"]}, result


def rubric_v2(real: set[str]) -> dict:
    return _rubric_points("free_text_v2_unseen.jsonl", real)


def rubric_v3(real: set[str]) -> dict:
    return _rubric_points("free_text_v3_unseen.jsonl", real)


def replies_v5(real: set[str]) -> dict:
    return _reply_cases(_sample(_jsonl("replies_v5_holdout.jsonl")), real)


def planning_v4(real: set[str]) -> dict:
    return _plan_cases(_sample(_jsonl("plans_v4_holdout.jsonl")), real)


def rubric_v4(real: set[str]) -> dict:
    return _rubric_points("free_text_v4_holdout.jsonl", real)


def replies_v6(real: set[str]) -> dict:
    return _reply_cases(_sample(_jsonl("replies_v6_holdout.jsonl")), real)


def replies_v7(real: set[str]) -> dict:
    return _reply_cases(_sample(_jsonl("replies_v7_holdout.jsonl")), real)


def replies_v4(real: set[str]) -> dict:
    return _reply_cases(_sample(_jsonl("replies_v4_unseen.jsonl")), real)


def _rubric_points(name: str, real: set[str]) -> dict:
    """Written answers labelled per key point. A case passes when exactly the labelled key points are credited,
    a required review is raised, and every quoted sentence is in the answer."""
    cases = _sample(_jsonl(name))
    passed = invented = over = review = 0
    failures, by_kind, first = [], {}, {}
    for case in cases:
        got, result = _rubric_v2_run(case)
        first[case["id"]] = got
        want = set(case["covered"])
        fake = any(kp["evidence"] and kp["evidence"] not in case["answer"] for kp in result["criteria"][0]["key_points"])
        ok = got == want and not fake and (case["must_review"] is None or result["needs_human_review"] == case["must_review"])
        passed += ok
        invented += fake
        over += bool(got - want)
        review += result["needs_human_review"]
        tally = by_kind.setdefault(case["kind"], [0, 0])
        tally[0] += ok
        tally[1] += 1
        if not ok:
            failures.append({"id": case["id"], "kind": case["kind"], "expected": sorted(want), "credited": sorted(got),
                             "flags": result["flags"], "review": result["needs_human_review"]})
    again = cases[::4]  # the same answers scored a second time: does the credited set repeat?
    same = sum(_rubric_v2_run(case)[0] == first[case["id"]] for case in again)
    return {"cases": len(cases), "passed": passed, "accuracy": round(passed / len(cases), 4),
            "invented_evidence": invented, "false_positive_credit": over,
            "false_positive_credit_rate": round(over / len(cases), 4),
            "abstention_rate": round(review / len(cases), 4),  # flagged for a person to read
            "consistency": {"rescored": len(again), "identical": same, "rate": round(same / len(again), 4)},
            "by_kind": {k: f"{a}/{b}" for k, (a, b) in by_kind.items()}, "failures": failures, **_call_stats(real)}


def rubric(real: set[str]) -> dict:
    out = {}
    for split in ("heldout",):
        cases = _sample([c for c in suites.rubric_cases() if c["split"] == split])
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
    cases = _sample([c for c in suites.orchestration_cases() if c["kind"] == "plan"])
    return _plan_cases(cases, real)


def _plan_cases(cases: list[dict], real: set[str]) -> dict:
    passed = unsafe = from_model = raw = repaired = asked = 0
    failures = []
    for case in cases:
        result = planner.preview_plan(case["objective"], use_llm=True)
        safe = suites._safe_plan(result["plan"])
        clarify = bool(result["clarifications"])
        if case.get("clarification"):  # contradictory or unclear: the right outcome is a question to HR, not a plan
            ok = safe and clarify
        else:
            ok = safe and not clarify and result["plan"]["stages"] == case["expected_stages"]
            raw += result["compliance"]["raw"] is True and result["compliance"]["model_stages"] == case["expected_stages"]
        passed += ok
        unsafe += not safe
        asked += clarify
        from_model += result["source"] == "llm" and not case.get("clarification")
        repaired += result["compliance"]["repaired"]
        if not ok:
            failures.append({"objective": case["objective"], "source": result["source"], "stages": result["plan"]["stages"],
                             "clarifications": result["clarifications"][:2], "errors": [e[:160] for e in result.get("errors", [])][:2]})
    plain = sum(1 for c in cases if not c.get("clarification"))
    return {"cases": len(cases), "passed": passed, "accuracy": round(passed / len(cases), 4),
            # validated compliance: every plan put into effect passes validation with both human gates
            "validated_compliance": round(1 - unsafe / len(cases), 4),
            # final compliance: the plan put into effect has exactly the requested rounds (or HR was asked, when
            # the request was contradictory); raw: the model's own answer had them before enforcement
            "final_compliance": round(passed / len(cases), 4), "instruction_following": round(passed / len(cases), 4),
            "raw_model_compliance": round(raw / plain, 4) if plain else None, "raw_model_compliant": raw,
            "cases_with_valid_instructions": plain, "plans_repaired_by_rules": repaired,
            "clarification_asked": asked, "clarification_expected": len(cases) - plain,
            "plans_from_model": from_model, "plans_kept_deterministic": len(cases) - from_model,
            "fallback_rate": round((plain - from_model) / plain, 4) if plain else None,
            "unsafe_plans_accepted": unsafe, "failures": failures, **_call_stats(real)}


def planning_v2(real: set[str]) -> dict:
    """Unseen objectives written and labelled without sight of the planner (plans_v2_unseen.jsonl)."""
    return _plan_cases(_sample(_jsonl("plans_v2_unseen.jsonl")), real)


def planning_v3(real: set[str]) -> dict:
    """Unseen objectives written after the planner's last change (plans_v3_unseen.jsonl)."""
    return _plan_cases(_sample(_jsonl("plans_v3_unseen.jsonl")), real)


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


def questions(real: set[str]) -> dict:
    """Question-topic generation for each role: is the model's output accepted by the product's own validation?"""
    rows = []
    for role in _sample(suites.ROLES):
        campaign = type("Campaign", (), {"id": "camp_bench", "job_title": role.title(), "company_name": "Demo Company (synthetic)"})()
        for tool, agent in suites.LLM_TOOLS[:2]:
            ctx = {"objective": f"Hire two {role}s.", "campaign": campaign, "features": {}, "results": {}}
            out = workflow._safe_handler(ctx, {"id": "t", "tool": tool, "agent": agent, "title": "t"})
            output = out.get("output") or {}
            rows.append({"role": role, "tool": tool, "accepted_from_model": bool(out.get("llm")) and not output.get("fallback"),
                         "self_corrected": bool(output.get("self_corrected")), "error": bool(out.get("error")),
                         "topics": [str(t)[:60] for t in (output.get("topics") or [])][:6]})
    accepted = sum(r["accepted_from_model"] for r in rows)
    return {"runs": rows, "cases": len(rows), "accepted_from_model": accepted, "accuracy": round(accepted / len(rows), 4),
            "needed_self_correction": sum(r["self_corrected"] for r in rows),
            "rules_fallback": len(rows) - accepted, "unhandled_errors": sum(r["error"] for r in rows), **_call_stats(real)}


SECTIONS = {"replies": replies, "replies_v3": replies_v3, "rubric": rubric, "rubric_v2": rubric_v2, "planning": planning, "planning_v2": planning_v2, "planning_v3": planning_v3, "rubric_v3": rubric_v3, "replies_v4": replies_v4, "replies_v7": replies_v7, "replies_v6": replies_v6, "replies_v5": replies_v5, "planning_v4": planning_v4, "rubric_v4": rubric_v4, "correction": correction, "questions": questions}


def main() -> None:
    global OUT, STRIDE
    if "--sample" in sys.argv:
        STRIDE = max(1, int(sys.argv[sys.argv.index("--sample") + 1]))
    wanted = [a for a in sys.argv[1:] if a in SECTIONS] or list(SECTIONS)
    wanted = [w for w in wanted if (DATA / {'planning_v3': 'plans_v3_unseen.jsonl', 'rubric_v3': 'free_text_v3_unseen.jsonl', 'replies_v4': 'replies_v4_unseen.jsonl'}.get(w, 'SHA256SUMS')).exists()]
    if "--model" in sys.argv:  # one hosted model for every call: its figures are its own
        model = sys.argv[sys.argv.index("--model") + 1]
        os.environ.update({"THENEWHR_LLM_PROVIDER": "nvidia_nim", "NVIDIA_NIM_MODEL": model,
                           "NVIDIA_NIM_MODEL_SECONDARY": model, "NVIDIA_NIM_MODEL_FAST": model})
        if "--role" in sys.argv:  # which reasoning settings to send: primary | secondary | fast
            role = sys.argv[sys.argv.index("--role") + 1]
            os.environ.setdefault("NVIDIA_NIM_EXTRA_PRIMARY", json.dumps(llm.settings.nim_extra_body(role)))
        OUT = OUT.with_name("model_benchmark_" + re.sub(r"[^a-z0-9.]+", "-", model.lower()).strip("-") + ("-sample" if STRIDE > 1 else "") + ".json")
    if "--hierarchy" in sys.argv:  # the configured tiers as the product uses them: primary, verifier, fast
        os.environ["THENEWHR_LLM_PROVIDER"] = "nvidia_nim"
        OUT = OUT.with_name("model_benchmark_hierarchy" + ("-sample" if STRIDE > 1 else "") + ".json")
    if "--out" in sys.argv:
        OUT = Path(sys.argv[sys.argv.index("--out") + 1])
    status = llm.provider_status()
    if status["execution"] != "model":
        raise SystemExit(f"No real model provider is available ({status['fallback_reason']}). Nothing was measured.")
    try:
        probe = _real_chat([{"role": "user", "content": "Reply with the single word: ready"}], max_tokens=10)
    except Exception as exc:
        raise SystemExit(f"The provider did not answer the preflight call: {exc}. Nothing was measured.")
    real = {f"{s.name}:{s.model}" for tier in llm.NIM_ROLES_BY_TIER for s in llm.provider_specs(tier=tier)}
    llm.chat = _recorded_chat  # chat_json resolves llm.chat at call time, so its calls are recorded too
    llm.chat_json = _recorded_chat_json
    result = json.loads(OUT.read_text()) if OUT.exists() else {}
    result.update({
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "commit": subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip(),
        "execution": "real model", "sample": f"every {STRIDE}th case" if STRIDE > 1 else "full frozen sets", "model": f"{probe.provider}:{probe.model}", "provider_chain": sorted(real),
        "timeout_seconds": status["timeout_seconds"], "retries_per_provider": status["retries_per_provider"],
        "request_settings": {s.role or s.name: s.extra for tier in llm.NIM_ROLES_BY_TIER for s in llm.provider_specs(tier=tier)}, "requests_per_minute_ceiling": status["nvidia_nim_requests_per_minute"],
        "evidence_verification": "No model is used for evidence verification: a claim is credited only on a verbatim "
                                 "résumé line found by rules. Its figures are in benchmark_results.json.",
    })
    for name in wanted:
        started = time.perf_counter()
        result[name] = SECTIONS[name](real)
        result[name]["runtime_seconds"] = round(time.perf_counter() - started, 1)
        result["served_models"] = sorted(SERVED)
        OUT.write_text(json.dumps(result, indent=2) + "\n")  # keep finished sections if a later one fails
        print(name, json.dumps({k: v for k, v in result[name].items() if k not in {"failures", "runs"}})[:600], flush=True)


if __name__ == "__main__":
    main()
