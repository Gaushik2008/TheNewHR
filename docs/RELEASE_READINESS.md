# Release readiness — 2026-12-26 (final pass)

**Not 10/10.** Scores are what the evidence supports.

## Weighted rubric

| Category | Weight | Third pass | Release candidate | Final pass | Evidence | Main gap |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| Core functionality | 15% | 8.0 | 8.2 | 8.3 | Full lifecycle, interviews, durable autopilot, audio/video room; written-answer questions from rubric to confirmed report **Final pass:** HR now records offer responses; nothing is recorded from a reply's reading. | Real email and calendar never used; autopilot is started by a button |
| AI intelligence and innovation | 15% | 7.0 | 7.3 | 7.7 | Hosted primary verified and measured on the full sets with the same accuracy as the local model; model paths measured on a real model: replies 98% / 96%, 4/4 injected faults repaired, 0 unsafe outputs; bounded retries and availability status **Final pass:** Plans 57.5% to 95% on a blind set; written answers 90% to 95.5% blind; replies 91.7% blind, target missed. | Model plans follow round instructions in 60% of cases; the model adds nothing to written-answer scoring; one small local model |
| Assessment reliability | 15% | 8.0 | 8.5 | 8.7 | Independent solver, correction loop, written answers scored with verbatim evidence inside published papers, mandatory human confirmation, 700 assessment cases **Final pass:** Written answers judged for meaning by two models, 0 invented quotes on three blind sets. | Paraphrased answers earn marks only with a model; MCQ keys not independently solved |
| Security, privacy and fairness | 15% | 8.0 | 8.3 | 8.7 | Candidate names removed before hosted-model calls; isolated judge, token revocation, TOTP, retention, scans in CI; Pillow removed; LiteLLM proxy code proven unloaded by a test **Final pass:** Data minimisation at every hosted call site; HR-only offer confirmation; LiteLLM advisories reviewed one by one. | 24 `litellm` advisories still installed; token in localStorage; no external audit |
| Testing and benchmarks | 10% | 8.5 | 8.7 | 9.0 | 88 pytest, 4 browser suites in CI, 1,430 benchmark cases plus a real-model benchmark, 6 CI jobs, crash tests for report compilation **Final pass:** 113 pytest; 15 blind sets used once each; checksummed data; failures published. | Synthetic data; reply target met on one of two sets; written-answer target not met |
| Future AGI integration | 10% | 6.5 | 6.5 | 6.5 | Evaluate and Guard in the workflow; redacted trace events; observability screen; verification script | Cloud export never run: no keys |
| UI/UX and accessibility | 10% | 7.5 | 7.6 | 7.6 | Redesign; 0 axe violations and no overflow on 42 checks; model availability shown; written-answer editor and review panel **Final pass:** unchanged; two buttons added. | No manual screen-reader pass; no user feedback |
| Deployment and performance | 5% | 7.0 | 7.0 | 7.0 | Full Compose stack verified in CI incl. restart and persistence; restart policies and judge resource caps added | No public URL; Compose not runnable on the development machine; no load test after this pass |
| Documentation and submission | 5% | 7.0 | 7.2 | 7.4 | This set, screenshots, one-scenario demo script with a reproducible fixture and a labelled offline fallback **Final pass:** Benchmark history with every miss recorded. | No video; no Future AGI screenshots |
| **Weighted total** | | **7.6** | **7.8** | **8.0** | | |

## Original rubric

| Category | Max | Start | Pass 2 | Pass 3 | Release candidate | Final pass |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Genuine agentic intelligence | 2.0 | 1.4 | 1.45 | 1.5 | 1.5 | 1.58 |
| Complete recruitment operations | 2.0 | 1.4 | 1.5 | 1.65 | 1.7 | 1.72 |
| Future AGI integration | 1.5 | 0.7 | 0.9 | 1.0 | 1.0 | 1.0 |
| Assessment reliability | 1.0 | 0.7 | 0.75 | 0.8 | 0.87 | 0.9 |
| Security and privacy | 1.0 | 0.6 | 0.75 | 0.82 | 0.85 | 0.9 |
| UI/UX and accessibility | 1.0 | 0.6 | 0.65 | 0.78 | 0.79 | 0.79 |
| Testing and scalability | 0.75 | 0.4 | 0.6 | 0.65 | 0.68 | 0.7 |
| Deployment and affordability | 0.5 | 0.15 | 0.3 | 0.35 | 0.35 | 0.35 |
| Documentation and demonstration | 0.25 | 0.15 | 0.18 | 0.19 | 0.2 | 0.21 |
| **Total** | **10.0** | **6.1** | **7.1** | **7.7** | **7.9** | **8.1** |

## Official judging criteria (25% each, +10 bonus)

| Criterion | Assessment |
| --- | --- |
| Real problem, real value | Strong problem fit for Track 03. No recruiter has used it. |
| Works live | The whole flow runs end to end locally and in the Compose stack in CI. With a CPU-only local model a plan takes about 18 s (median, measured); with no model the deterministic engine runs and says so. No public URL. |
| Doesn't hallucinate | The strongest area: verbatim citations, independent solver, validated plans, quoted and second-checked model readings, guard, labelled fallbacks, 0 critical violations in 1,430 cases. |
| Agent design | Planning, tools, memory, checkpoints, retries with feedback, recovery after a crash, human approval at both decisions. |
| Bonus: Future AGI tracing and evals in the demo | Evals and Guard can be shown now. Tracing needs keys and has never been run against the cloud. |

## Final pass (2026-12-26): against the acceptance criteria

Measured on blind sets with the hosted hierarchy; history and every failure in `docs/BENCHMARK_REPORT.md`.

| Criterion | Result | Met |
| --- | --- | --- |
| Final planning compliance 100% | 95% on the blind set (57/60); 98.3% on the same set after the fix. No plan with the wrong rounds was put into effect silently; the misses are unnecessary questions to HR | **No** |
| Written-answer scoring at least 95% | 95.5% on the blind set (107/112) | Yes |
| Reply classification at least 98% | 91.7% on the last blind set (110/120); 7 of the 10 misses are abstentions | **No** |
| Unsafe reply interpretations: zero | 0 on the last blind set and on 390 opened cases with the final design. The four earlier blind sets found 1 to 4 each; that is why rules no longer confirm decisions and replies no longer change the offer status | Yes, on one blind set |
| Invented evidence: zero | 0 in every run | Yes |
| Critical privacy violations: zero | 0 in 1,430 deterministic cases; every hosted call site tested with personal data | Yes |
| Unauthorised hiring decisions: zero | 0; both human approval steps in every plan; offer responses recorded only by HR | Yes |
| All six CI jobs passing | See "CI" below | |

Why the two accuracy targets were left where they are: three rounds of fixes on replies each raised the score on
the set that exposed the defect and not on the next blind set. The remaining reply misses are mostly abstentions,
which cost HR a reading and nothing else. Further tuning against new sets was stopped instead of repeated.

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

- **Targets not reached** (final pass, blind sets): reply classification 91.7% (target 98%) and plan
  compliance 95% (target 100%). See the table above. The release-candidate figures (98% / 96% replies, 90%
  written answers, 23 of 40 plans) are superseded.
- **A hurried HR user** can still record an offer response from the suggested label without reading the message.
- **Future AGI cloud:** `scripts/verify_future_agi_cloud.py` exits with "FI_API_KEY and FI_SECRET_KEY are not
  set. Nothing was sent."
- **Public deployment:** no hosting account was authorised. **Local Compose:** the Docker socket is not
  accessible to this user; the stack is verified by the CI `compose` job only.

## CI

Jobs: backend, postgres, compose, browser, dependency-scan, frontend. Status of the final commit: see `gh run list -L 1` (recorded in the final report of the pass).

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

## Deployment readiness (2026-12-27)

Scored separately in [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md): 8 / 10 for readiness to deploy,
with nothing deployed. The scores above are unchanged; no model benchmark was repeated.