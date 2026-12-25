# Release readiness — 2026-12-25 (release candidate)

**Not 10/10.** Scores are what the evidence supports.

## Weighted rubric

| Category | Weight | Third pass | Now | Evidence | Main gap |
| --- | ---: | ---: | ---: | --- | --- |
| Core functionality | 15% | 8.0 | 8.2 | Full lifecycle, interviews, durable autopilot, audio/video room; written-answer questions from rubric to confirmed report | Real email and calendar never used; autopilot is started by a button |
| AI intelligence and innovation | 15% | 7.0 | 7.3 | Hosted primary verified and measured on the full sets with the same accuracy as the local model; model paths measured on a real model: replies 98% / 96%, 4/4 injected faults repaired, 0 unsafe outputs; bounded retries and availability status | Model plans follow round instructions in 60% of cases; the model adds nothing to written-answer scoring; one small local model |
| Assessment reliability | 15% | 8.0 | 8.5 | Independent solver, correction loop, written answers scored with verbatim evidence inside published papers, mandatory human confirmation, 700 assessment cases | Paraphrased answers earn marks only with a model; MCQ keys not independently solved |
| Security, privacy and fairness | 15% | 8.0 | 8.3 | Candidate names removed before hosted-model calls; isolated judge, token revocation, TOTP, retention, scans in CI; Pillow removed; LiteLLM proxy code proven unloaded by a test | 24 `litellm` advisories still installed; token in localStorage; no external audit |
| Testing and benchmarks | 10% | 8.5 | 8.7 | 88 pytest, 4 browser suites in CI, 1,430 benchmark cases plus a real-model benchmark, 6 CI jobs, crash tests for report compilation | Synthetic data; reply target met on one of two sets; written-answer target not met |
| Future AGI integration | 10% | 6.5 | 6.5 | Evaluate and Guard in the workflow; redacted trace events; observability screen; verification script | Cloud export never run: no keys |
| UI/UX and accessibility | 10% | 7.5 | 7.6 | Redesign; 0 axe violations and no overflow on 42 checks; model availability shown; written-answer editor and review panel | No manual screen-reader pass; no user feedback |
| Deployment and performance | 5% | 7.0 | 7.0 | Full Compose stack verified in CI incl. restart and persistence; restart policies and judge resource caps added | No public URL; Compose not runnable on the development machine; no load test after this pass |
| Documentation and submission | 5% | 7.0 | 7.2 | This set, screenshots, one-scenario demo script with a reproducible fixture and a labelled offline fallback | No video; no Future AGI screenshots |
| **Weighted total** | | **7.6** | **7.8** | | |

## Original rubric

| Category | Max | Start | Pass 2 | Pass 3 | Now |
| --- | ---: | ---: | ---: | ---: | ---: |
| Genuine agentic intelligence | 2.0 | 1.4 | 1.45 | 1.5 | 1.5 |
| Complete recruitment operations | 2.0 | 1.4 | 1.5 | 1.65 | 1.7 |
| Future AGI integration | 1.5 | 0.7 | 0.9 | 1.0 | 1.0 |
| Assessment reliability | 1.0 | 0.7 | 0.75 | 0.8 | 0.87 |
| Security and privacy | 1.0 | 0.6 | 0.75 | 0.82 | 0.85 |
| UI/UX and accessibility | 1.0 | 0.6 | 0.65 | 0.78 | 0.79 |
| Testing and scalability | 0.75 | 0.4 | 0.6 | 0.65 | 0.68 |
| Deployment and affordability | 0.5 | 0.15 | 0.3 | 0.35 | 0.35 |
| Documentation and demonstration | 0.25 | 0.15 | 0.18 | 0.19 | 0.2 |
| **Total** | **10.0** | **6.1** | **7.1** | **7.7** | **7.9** |

## Official judging criteria (25% each, +10 bonus)

| Criterion | Assessment |
| --- | --- |
| Real problem, real value | Strong problem fit for Track 03. No recruiter has used it. |
| Works live | The whole flow runs end to end locally and in the Compose stack in CI. With a CPU-only local model a plan takes about 18 s (median, measured); with no model the deterministic engine runs and says so. No public URL. |
| Doesn't hallucinate | The strongest area: verbatim citations, independent solver, validated plans, quoted and second-checked model readings, guard, labelled fallbacks, 0 critical violations in 1,430 cases. |
| Agent design | Planning, tools, memory, checkpoints, retries with feedback, recovery after a crash, human approval at both decisions. |
| Bonus: Future AGI tracing and evals in the demo | Evals and Guard can be shown now. Tracing needs keys and has never been run against the cloud. |

## What changed in the release candidate

- Written-answer questions are a paper question type: HR writes the question and rubric, it is published, the
  candidate answers, marks are suggested with quoted sentences, HR confirms, the report shows it.
  Unconfirmed marks are hidden from the candidate and block final outcomes.
- Two defects found by new crash tests: a retried report compilation listed a candidate twice, and a failed
  compilation left one candidate marked "assessed". Both fixed.
- Model providers: bounded retries, configurable timeout, per-provider availability with the reason, and
  an explicit "model" or "rules" execution state. `scripts/benchmark_model.py` refuses to run without a
  provider that really answers.
- Pillow removed (PDF text through `pdfminer.six`). LiteLLM: no compatible fixed version exists; see `SECURITY.md`.
- Python 3.11 is the one supported version.

## Not done, and why

- **Targets not reached, measured with a real model** (`qwen3.5:4b`; details in `docs/BENCHMARK_REPORT.md`):
  reply classification is 98% on the frozen held-out set but 96% on the unseen set (target 98%);
  written-answer scoring is 90% (target 95%), because paraphrased answers still earn no marks;
  model plans match the requested rounds in only 24 of 40 cases. Safety counts are all zero.
  The hosted primary (Nemotron 3.5 Super 120B on NVIDIA NIM) gives the same three figures (98% / 96%, 90%,
  23 of 40) with 0 failed calls and 3 s replies: the misses come from the checks around the model, not its size.
  Kimi K3.1 Pro (no answer) and Nemotron 3 Ultra (no access for the key) were not measured; the secondary is
  the same vendor as the primary. Candidate names are now removed before text reaches a hosted model, except a
  third person's name in the middle of a sentence.
- **Future AGI cloud:** `scripts/verify_future_agi_cloud.py` exits with "FI_API_KEY and FI_SECRET_KEY are not
  set. Nothing was sent."
- **Public deployment:** no hosting account was authorised. **Local Compose:** the Docker socket is not
  accessible to this user; the stack is verified by the CI `compose` job only.

## CI

Jobs: backend, postgres, compose, browser, dependency-scan, frontend. Check the latest run for the final
commit with `gh run list -L 1`.

## External blockers and how to clear them

| Blocker | What is needed |
| --- | --- |
| Re-running the model benchmark, or trying a larger model | A free local model server or a NIM key, then `THENEWHR_LLM_PROVIDER=ollama THENEWHR_LLM_TIMEOUT=180 PYTHONPATH=. python3 scripts/benchmark_model.py` (writes `benchmarks/model_benchmark_results.json`) |
| Future AGI cloud tracing | `export FI_API_KEY=... FI_SECRET_KEY=...`, then `PYTHONPATH=. python3 scripts/verify_future_agi_cloud.py` |
| Hosted model | `export NVIDIA_NIM_API_KEY=...` and `THENEWHR_LLM_PROVIDER=nvidia_nim,ollama` |
| Real email | `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` (or a Gmail or Graph token) and an authorised recipient |
| Real calendar | A provider implementing `CalendarProvider` in `thenewhr/interviews.py` and its credentials |
| Local Docker | `sudo usermod -aG docker $USER`, then sign out and in |
| Public URL | A hosting account; see `docs/DEPLOYMENT.md` |
| Submission | Register by 31 December; record the 2–3 minute video; submit by 7 January 2027, 11:59 PM IST |
