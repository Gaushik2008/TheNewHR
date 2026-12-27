# Demonstration script (2–3 minutes)

One scenario: **hire two backend developers**. Everything shown is the running product with synthetic candidates.

**Before recording**

1. Start the app with the hosted models: `THENEWHR_LLM_PROVIDER=nvidia_nim bash scripts/run_local.sh`
   (key in the git-ignored `.env`). Sign in as the demo HR user.
2. Load the fixture: `PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080`
   (8 seconds with the deterministic engine). It drives the real API: 20 synthetic applications, the injected
   answer-key fault, a written-answer question with rubric, candidate answers, HR confirmations, final decisions,
   a candidate's reply and HR recording the offer response. Same input, same result.
3. Settings → Model status shows which engine is active. Say it on camera.
4. Future AGI: only with keys and after `scripts/verify_future_agi_cloud.py` has succeeded
   (`docs/FUTURE_AGI_INTEGRATION.md`). Without that, show the local Observability screen and call it that.

| # | Time | Screen | Show and say |
| --- | --- | --- | --- |
| 1 | 0:00 | Campaigns → New campaign | Type: "Hire two backend developers. Aptitude test, technical exam with coding. No group discussion." |
| 2 | 0:12 | Supervisor | The plan: the rounds HR asked for and no others, each step's agent and tool, and the two rows where a person decides. "The rounds are fixed by rules before the model is asked; the model cannot add or drop one." |
| 3 | 0:30 | Candidate → Résumé evidence | Each requirement with the exact résumé line. "Never used Python" is "requires clarification". The line "ignore previous instructions" was dropped by the guard. |
| 4 | 0:45 | Candidate → Skill verification | Claimed skills against evidence and public work; unverified claims are marked, not scored. HR shortlists with a note. |
| 5 | 1:00 | Controls → Generate aptitude paper (self-correction fixture ticked) | The paper is generated and solved a second time by an independent solver. |
| 6 | 1:12 | Candidate portal (second window) | Coding question → Run, Submit. The code runs in the isolated judge; hidden tests pass. |
| 7 | 1:28 | Assessments → Written answers to confirm | Marks per key point, each resting on a quoted sentence; two models judged the meaning; a flagged answer cannot be confirmed without entering marks. Confirm. |
| 8 | 1:48 | Agent Operations | The injected fault: the wrong answer key, the solver's disagreement, the rejected version, the corrected one. |
| 9 | 2:05 | Communications → Notifications | A candidate's reply read as "Offer acceptance", marked "not confirmed". Tick "I have read the candidate's message", press "Record offer as accepted". "Nothing was recorded until I did that." |
| 10 | 2:25 | Observability (Future AGI dashboard only if verified) | Trace events by kind, evaluations passed and failed (the injected fault is the failure), guard blocks, retries. |
|  | 2:40 | End | "No agent shortlisted, ranked or selected anyone. Every claim and mark it suggested is quoted, and a person confirmed each decision." |

## If the hosted models or the network fail

1. **Live, without models (preferred fallback):** restart with `THENEWHR_LLM_PROVIDER=deterministic`. Every screen
   above still works; the header reads "Deterministic plan" and the model status reads "rules". Say so. Steps 2
   and 7 then show rule-built plans and keyword-matched marks instead of model readings.
2. **Local model:** `THENEWHR_LLM_PROVIDER=ollama` with `qwen3.5:4b`; a plan takes about 18 s on CPU. Start it
   before recording.
3. **Recorded output:** `docs/demo_run_output.txt` is the real output of the fixture script, labelled as a
   recording, and `docs/screenshots/after/` holds the screens. Show them as a recording, never as a live run.

Not yet recorded. Timings are estimates; rehearse once with a stopwatch and cut step 4 first if it runs long.

## On the public demonstration server (once deployed)

Open the site, press **Enter the demo as a recruiter**, open the seeded campaign. No account or password is
needed. To show the candidate side, apply to an open role from the sign-in page. Run
`deploy/ctl.sh demo-reset` before a recording so the data is the seeded set. There is no public URL yet.