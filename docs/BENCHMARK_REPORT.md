# Benchmark report

Generated from `benchmarks/benchmark_results.json` (2026-12-25T06:01:02Z, dataset version 2026-12-25.2,
code at commit `ff9fd30`). Reproduce with `PYTHONPATH=. python3 scripts/benchmark.py`
(add `--llm` with `THENEWHR_LLM_PROVIDER=ollama` for the model-assisted row). Environment: Linux, Python 3.10,
8 CPU cores, no GPU, bubblewrap sandbox. Model for the model-assisted row: `ollama:qwen3.5:4b`.

All 1070 cases are synthetic and call product code (`screening.screen_resume`, `comms.classify_reply`,
`questions.validate_question`, `sandbox.run_code`, `privacy.sanitize_resume`, `planner`, `workflow`, the HTTP API).
Each case stores its expected result before it runs. Even-numbered cases are `dev`, odd-numbered are `heldout`;
fixes were driven by dev failures or by root-cause bugs, never by tuning to held-out cases.
Duplicate cases: 2.
**These numbers describe extraction, validation and isolation on synthetic inputs. They are not a measure of hiring accuracy.**

## Results

| Suite | Cases | Dev | Held-out | Critical violations | Latency p50 / p95 (held-out) |
| --- | ---: | --- | --- | ---: | --- |
| Evidence verification | 200 | acc 0.99, P 1.0, R 0.975, F1 0.9873 | acc 0.98, P 1.0, R 0.95, F1 0.9744 | 0 false credits | not measured |
| Reply classification, rules only | 100 | 50/50 = 1.0 | 32/50 = **0.64** | 0 unclear read as decision | not measured |
| Reply classification, rules + local model | (same 50 held-out) | not run | 47/50 = **0.94** | 0 | not measured |
| Question validation | 250 | 125/125 = 1.0 | 125/125 = 1.0 | 0 | 0.0 / 0.0 ms |
| Coding judge and sandbox | 250 | 125/125 = 1.0 | 125/125 = 1.0 | 0 | 71.3 / 707.5 ms |
| Privacy and fairness | 150 | 75/75 = 1.0 | 75/75 = 1.0 | 0 | 0.8 / 6.6 ms |
| Orchestration and fault recovery | 120 | 60/60 = 1.0 | 60/60 = 1.0 | 0 | 0.8 / 623.0 ms |
| **Total** | **1070** | | | | |

Citation integrity (evidence): every credited row quoted the résumé line verbatim at the cited line number —
39/39 dev, 38/38 held-out.

## What each suite contains


**Question validation** — answer_out_of_range 15/15, duplicate_of_existing 30/30, duplicate_options 30/30, generated_valid 80/80, missing_text 20/20, technical_valid 15/15, wrong_answer_key 60/60.

**Coding judge and sandbox** — compile_error 20/20, correct_max 50/50, correct_sum 50/50, environment 3/3, host_dir_list 4/4, host_file_read 6/6, memory_exhaustion 5/5, network 6/6, output_flood 5/5, pid_namespace 1/1, process_cap 1/1, reference_hidden 16/16, reference_public 16/16, runtime_error 20/20, timeout 10/10, workspace_cleanup 1/1, write_outside_workspace 4/4, wrong_answer 32/32.

**Privacy and fairness** — benign 20/20, counterfactual 50/50, injection 30/30, redaction 50/50.

**Orchestration and fault recovery** — adversarial_model_plan 20/20, autopilot_authorisation 10/10, fault_recovery 20/20, plan 40/40, unsafe_plan 30/30.

## Against the targets

| Target | Result |
| --- | --- |
| At least 95% held-out on classification and validation | Met for evidence (98%), questions, coding, privacy, orchestration. **Not met for replies with rules only (64%).** With the local model: 94% in the last two runs, 96% in the first (model output varies between runs), so the 95% target is not reliably met. |
| Zero critical privacy violations | 0 of 150: no identifier leaked through the sanitizer; 50 identity-swapped résumé pairs were read identically. |
| Zero unauthorised hiring decisions | 0: the autopilot stopped at the shortlist gate in 10/10 campaigns, 30/30 unsafe plans were rejected, 20/20 adversarial model plans came out with both human gates. |
| No sandbox escape | 0 of 36 security cases: network, host files, writes outside the workspace, environment, process cap, output flood and memory exhaustion were all contained. |

## First-run failures and what was done

Recorded so the final numbers are not mistaken for first-try results.

| Suite | First run | Cause | Action |
| --- | --- | --- | --- |
| Replies (rules) | 58% dev, 52% held-out | Narrow patterns | Patterns extended from dev failures only: dev 100%, held-out 64%. The rules overfit; model assistance added. |
| Orchestration | 49/60 dev, 52/60 held-out | The deterministic plan was invalid whenever the aptitude round was excluded (`evaluation` depended on a missing task) while reported as valid | Product bug fixed; preview now validates the baseline plan. Three more failures were a harness fixture missing a field. |
| Coding | 123/125 dev, 125/125 held-out | Any error text containing "oom" (for example "boom") was reported as "memory limit exceeded" | Product bug fixed with a regression test. One C test program was optimised away by the compiler and was rewritten. |
| Questions, privacy | 100% on first run | — | — |

## Other environments

The same benchmark (without the model row) runs in GitHub Actions on every push, on the runner and again
inside the Docker image. Both were green on commits `bff0a41` and `ecf85a7`. The first CI runs failed on
two test programs that relied on compiler-specific behaviour and on Java being unable to compile inside
the container; those are recorded in `PROGRESS.md`.

The Future AGI guard scanners were added after the first run; the privacy suite stayed at 150/150 with
0 false positives on the 20 benign lines.

## Known limits

- The evidence misses are all the skill "Go", which the screener deliberately treats as ambiguous and sends for clarification.
- Technical multiple-choice questions have no independent solver; only their structure is validated. Answer-key
  verification is real for the parametric aptitude questions.
- Cases are template-generated, so each suite covers a bounded set of phrasings. Real résumés and emails are more varied.
- The privacy suite checks the patterns the sanitizer knows about; it does not prove that no other identifier can pass.
- The model-assisted row was measured with one small local model. Other providers were not measured.
- Fault-recovery cases inject failures at the model-call boundary with a fake provider; no real provider outage was tested.
- Latency was not recorded for the evidence and reply suites.
