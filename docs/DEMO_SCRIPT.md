# Demonstration script (2–3 minutes)

Everything shown is the running product with synthetic data. Say which engine is active: with no model
configured the header reads "Deterministic plan"; that is the labelled offline fallback, not a recording.

**Setup (before recording):** start the app (`bash scripts/run_local.sh` or `docker compose up`), sign in
as the demo HR user. Optional: `THENEWHR_LLM_PROVIDER=ollama` for model planning; `FI_API_KEY` and
`FI_SECRET_KEY` for cloud traces.

| Time | Screen | Show and say |
| --- | --- | --- |
| 0:00 | Campaigns → New campaign | Type one sentence: "Hire two backend developers. Aptitude test, technical exam with coding. No group discussion." The Supervisor turns it into an editable plan. |
| 0:20 | Supervisor | The execution table: each step's agent, tool, dependencies, model or rules, and the two highlighted rows where a person decides. Note the excluded discussion round. |
| 0:40 | Campaign → Controls | Add two applications (one résumé contains "Never used Python" and an injected instruction). Press "Let the Supervisor continue": evidence is investigated and it stops at the shortlist. |
| 1:00 | Candidate | Evidence table: each requirement with the exact résumé line; the negated claim is "requires clarification"; the injected line was dropped. Shortlist with a note. |
| 1:20 | Campaign → Controls | Tick the self-correction fixture and press "Generate aptitude paper": a paper with a wrong answer key is generated, the independent solver disagrees, the critic rejects it, it is corrected and re-verified. Open Agent Operations to show the rejected and corrected versions. |
| 1:45 | Candidate portal (second window) | Start the technical exam, open the coding question, press Run then Submit: the code runs in the isolated judge; hidden tests pass. |
| 2:05 | Campaign → final review | The report lists evidence, marks and missing items. Confirm one selection with a note: the outcome email is drafted only after this confirmation. |
| 2:25 | Observability | Trace events by kind, evaluations passed and failed (the injected fault is the failure), guard blocks, and the export state. With keys, switch to the Future AGI dashboard for the same run. |
| 2:45 | End | "No agent shortlisted, ranked or selected anyone. Every claim it credited is quoted, and every model answer was checked." |

One-command alternative for the data: `PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080`
creates a 20-application campaign through the real API, including the injected fault.

Not yet recorded. Rehearse once: the timings above are estimates, not measurements.
