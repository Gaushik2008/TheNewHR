# Demonstration script (2–3 minutes)

One scenario: **hire two backend developers**. Everything shown is the running product with synthetic data.

**Before recording**

1. Start the app: `bash scripts/run_local.sh` (or `docker compose up`). Sign in as the demo HR user.
2. Load the fixture: `PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080`.
   It creates a 20-application campaign through the real API: the injected answer-key fault, a written-answer
   question with a rubric, candidate answers, HR's confirmations and final decisions. Same input, same result.
3. Check the sidebar and Settings → Model status. It says which engine is active.
   - **With a model** (`THENEWHR_LLM_PROVIDER=ollama` or `nvidia_nim`): plans and paraphrase checks come from the model.
   - **Offline fallback (labelled):** with no model the header reads "Deterministic plan" and the status reads
     "rules". Say so on camera. Nothing is pre-recorded and no model output is simulated.
4. Future AGI: with `FI_API_KEY` and `FI_SECRET_KEY` set, open the Future AGI dashboard in a second tab.
   Without keys, step 10 shows the local Observability screen only; do not describe it as the cloud dashboard.

| # | Time | Screen | Show and say |
| --- | --- | --- | --- |
| 1 | 0:00 | Campaigns → New campaign | Type: "Hire two backend developers. Aptitude test, technical exam with coding. No group discussion." HR states the objective in one sentence. |
| 2 | 0:15 | Supervisor | The plan it built: each step's agent, tool and dependencies, the excluded discussion round, and the two rows where a person decides. |
| 3 | 0:30 | Campaign → Controls → Candidate | "Let the Supervisor continue": evidence is investigated and it stops at the shortlist. Each requirement shows the exact résumé line. |
| 4 | 0:50 | Candidate → Résumé evidence | "Never used Python" is "requires clarification", not a skill. The line "ignore previous instructions" was dropped. Shortlist with a note. |
| 5 | 1:05 | Campaign → Controls | Tick the self-correction fixture, "Generate aptitude paper". The paper is generated and independently verified. |
| 6 | 1:20 | Candidate portal (second window) | Technical exam → coding question → Run, Submit. The code runs in the isolated judge; hidden tests pass. |
| 7 | 1:35 | Assessments → Written answers to confirm | The written answer with marks per key point, each resting on a quoted sentence. A flagged answer cannot be confirmed without entering marks. Press "Confirm marks". |
| 8 | 1:55 | Agent Operations | The injected fault: the answer key the generator produced, the solver's disagreement, the rejected version and the corrected one. |
| 9 | 2:10 | Campaign → final review | The report: evidence, marks, written answers, missing items. Confirm one selection with a note; the outcome email is drafted only after that. |
| 10 | 2:30 | Observability (and Future AGI, with keys) | Trace events by kind, evaluations passed and failed (the injected fault is the failure), guard blocks, retries. |
|  | 2:45 | End | "No agent shortlisted, ranked or selected anyone. Every claim and every mark it suggested is quoted, and a person confirmed each decision." |

Not yet recorded. The timings are estimates; rehearse once with a stopwatch and cut step 8 first if it runs long.
