# Release readiness — 2026-12-25 (second pass)

**Not 10/10.** Scores are what the evidence supports. Before this pass: 6.1 on the original rubric.

## Rubric from the second brief (weighted)

| Category | Weight | Score /10 | Evidence | Main gap |
| --- | ---: | ---: | --- | --- |
| Core functionality | 15% | 7.5 | Full lifecycle in the demo script and 26 browser steps; audio/video room connects between two browsers | Real email never sent; autopilot is button-driven; no calendar conflict detection or interviewer feedback |
| AI intelligence and innovation | 15% | 6.5 | Live model planning from a tool catalog, feedback-driven retry, model-assisted reply reading with verbatim quotes | One small local model tested; operational agents are mostly deterministic |
| Assessment reliability | 15% | 7.5 | Independent solver, correction loop, 250 question cases, 250 coding cases, server timer | Technical MCQ keys are not independently solved; no rubric scoring for free-text answers |
| Security, privacy and fairness | 15% | 7.0 | Sandbox verified on host and in Docker, throttling, erasure, guard, 0 critical violations in 1,070 cases | Token in localStorage, open `litellm` advisories via the SDK, no external audit |
| Testing and benchmarks | 10% | 8.0 | 61 pytest, 3 browser suites, 1,070 benchmark cases, 4 CI jobs | Browser suites not in CI; benchmarks synthetic; reply held-out below target without a model |
| Future AGI integration | 10% | 6.0 | Evaluate and Guard run locally in the workflow | Observe never run against the cloud |
| UI/UX and accessibility | 10% | 6.0 | 0 axe violations and no overflow on 38 checks | No visual redesign; no manual screen-reader pass |
| Deployment and performance | 5% | 6.0 | Docker and PostgreSQL verified in CI; load test to 1,000 applications | No public URL; compose stack not run end to end; no pagination |
| Documentation and submission | 5% | 6.5 | Documents below; official rules re-checked | No demo video, no screenshots |
| **Weighted total** | | **6.9** | | |

## Original rubric (for comparison)

| Category | Max | Before | Now |
| --- | ---: | ---: | ---: |
| Genuine agentic intelligence | 2.0 | 1.4 | 1.45 |
| Complete recruitment operations | 2.0 | 1.4 | 1.5 |
| Future AGI integration | 1.5 | 0.7 | 0.9 |
| Assessment reliability | 1.0 | 0.7 | 0.75 |
| Security and privacy | 1.0 | 0.6 | 0.75 |
| UI/UX and accessibility | 1.0 | 0.6 | 0.65 |
| Testing and scalability | 0.75 | 0.4 | 0.6 |
| Deployment and affordability | 0.5 | 0.15 | 0.3 |
| Documentation and demonstration | 0.25 | 0.15 | 0.18 |
| **Total** | **10.0** | **6.1** | **7.1** |

## Official judging criteria

See `docs/HACKATHON_SUBMISSION.md`. The largest open items there are the demo video, the Future AGI
trace screenshots (bonus points) and a public URL.

## Not done from the second brief

- Phase 2: rubric-based evaluation of free-text answers; difficulty calibration beyond the blueprint mix.
- Phase 6: calendar conflict detection; candidate reminders on a schedule.
- Phase 7: task cancellation and crash-resume of a half-finished run were not extended or tested.
- Phase 8: interview scheduling and interviewer feedback.
- Phase 9: token revocation, MFA, dependency scanning in CI, scheduled retention purge.
- Phase 10: the visual redesign. Only accessibility and responsive defects were fixed.
- Phase 11: public deployment; load tests for concurrent examinations.
- Phase 12: architecture diagrams, screenshots and the demo video.

## External blockers and how to clear them

| Blocker | What is needed |
| --- | --- |
| Future AGI cloud tracing | `export FI_API_KEY=... FI_SECRET_KEY=...` from a Future AGI account, then run the demo script |
| Hosted model | `export NVIDIA_NIM_API_KEY=...` (or another provider key) and `THENEWHR_LLM_PROVIDER=nvidia_nim,ollama` |
| Real email | `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, or `GMAIL_ACCESS_TOKEN`, or `GRAPH_ACCESS_TOKEN` + `GRAPH_SENDER`; an authorised test recipient |
| Local Docker | `sudo usermod -aG docker $USER`, then sign out and in |
| Local PostgreSQL | `sudo apt-get install -y postgresql`, or `docker compose up db` |
| Public URL | A hosting account; see `docs/DEPLOYMENT.md` |
| Submission | Register on Spaces by 31 December, record the 2–3 minute video, submit by 7 January 2027 11:59 PM IST |
