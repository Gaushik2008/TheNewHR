# Release readiness — 2026-12-25 (third pass)

**Not 10/10.** Scores are what the evidence supports.

## Weighted rubric

| Category | Weight | Before | Now | Evidence | Main gap |
| --- | ---: | ---: | ---: | --- | --- |
| Core functionality | 15% | 7.5 | 8.0 | Full lifecycle, interviews with conflicts and feedback, durable autopilot, audio/video room | Real email and calendar never used; autopilot is started by a button |
| AI intelligence and innovation | 15% | 6.5 | 7.0 | Model planning from a tool catalog, feedback retry, second-opinion reply reading, model-checked rubric evidence | Model paths rebuilt in this pass were not measured; one small local model overall |
| Assessment reliability | 15% | 7.5 | 8.0 | Independent solver, correction loop, rubric scoring with verbatim evidence, 700 assessment cases | Paraphrased free text needs a model; MCQ keys not independently solved; rubric scoring is an API, not yet a paper question type |
| Security, privacy and fairness | 15% | 7.0 | 8.0 | Judge isolated in its own worker, token revocation, TOTP, retention, production config checks, scans in CI | `litellm` advisories open; token in localStorage; no external audit |
| Testing and benchmarks | 10% | 8.0 | 8.5 | 83 pytest, 3 browser suites in CI, 1,430 benchmark cases, 6 CI jobs | Synthetic data; reply target not met |
| Future AGI integration | 10% | 6.0 | 6.5 | Evaluate and Guard in the workflow; redacted trace events; observability screen; verification script | Cloud export never run |
| UI/UX and accessibility | 10% | 6.0 | 7.5 | Redesign with before and after screenshots; 0 axe violations on 42 checks | No manual screen-reader pass; no user feedback; candidate exam and coding screens restyled only through shared components |
| Deployment and performance | 5% | 6.0 | 7.0 | Full Compose stack verified in CI incl. restart and persistence | No public URL; no load test after this pass |
| Documentation and submission | 5% | 6.5 | 7.0 | This set, screenshots, demo script | No video; no Future AGI screenshots |
| **Weighted total** | | **6.9** | **7.6** | | |

## Original rubric

| Category | Max | Start | Pass 2 | Now |
| --- | ---: | ---: | ---: | ---: |
| Genuine agentic intelligence | 2.0 | 1.4 | 1.45 | 1.5 |
| Complete recruitment operations | 2.0 | 1.4 | 1.5 | 1.65 |
| Future AGI integration | 1.5 | 0.7 | 0.9 | 1.0 |
| Assessment reliability | 1.0 | 0.7 | 0.75 | 0.8 |
| Security and privacy | 1.0 | 0.6 | 0.75 | 0.82 |
| UI/UX and accessibility | 1.0 | 0.6 | 0.65 | 0.78 |
| Testing and scalability | 0.75 | 0.4 | 0.6 | 0.65 |
| Deployment and affordability | 0.5 | 0.15 | 0.3 | 0.35 |
| Documentation and demonstration | 0.25 | 0.15 | 0.18 | 0.19 |
| **Total** | **10.0** | **6.1** | **7.1** | **7.7** |

## Official judging criteria (25% each, +10 bonus)

| Criterion | Assessment |
| --- | --- |
| Real problem, real value | Strong problem fit for Track 03. No recruiter has used it. |
| Works live | The whole flow runs end to end locally and in the Compose stack in CI. With a CPU-only local model a plan takes 8–29 s; with no model the deterministic engine runs and says so. No public URL. |
| Doesn't hallucinate | The strongest area: verbatim citations, independent solver, validated plans, quoted and second-checked model readings, guard, labelled fallbacks, 0 critical violations in 1,430 cases. |
| Agent design | Planning, tools, memory, checkpoints, retries with feedback, recovery after a crash, human approval at both decisions. |
| Bonus: Future AGI tracing and evals in the demo | Evals and Guard can be shown now. Tracing needs keys and has never been run against the cloud. |

## CI

Jobs: backend, postgres, compose, browser, dependency-scan, frontend. Check the latest run for the final
commit with `gh run list -L 1`. During this pass every job passed at least once; the dependency scan
failed on three commits (a stale exception list, then a non-existent action version) before it was fixed.

## External blockers and how to clear them

| Blocker | What is needed |
| --- | --- |
| Model-assisted benchmark rows | A free local model server, then `THENEWHR_LLM_PROVIDER=ollama PYTHONPATH=. python3 scripts/benchmark.py --llm` |
| Future AGI cloud tracing | `export FI_API_KEY=... FI_SECRET_KEY=...`, then `PYTHONPATH=. python3 scripts/verify_future_agi_cloud.py` |
| Hosted model | `export NVIDIA_NIM_API_KEY=...` and `THENEWHR_LLM_PROVIDER=nvidia_nim,ollama` |
| Real email | `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD` (or a Gmail or Graph token) and an authorised recipient |
| Real calendar | A provider implementing `CalendarProvider` in `thenewhr/interviews.py` and its credentials |
| Local Docker | `sudo usermod -aG docker $USER`, then sign out and in |
| Public URL | A hosting account; see `docs/DEPLOYMENT.md` |
| Submission | Register by 31 December; record the 2–3 minute video; submit by 7 January 2027, 11:59 PM IST |
