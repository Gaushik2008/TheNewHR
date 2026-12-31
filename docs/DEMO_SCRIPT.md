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
4. Future AGI: cloud export is verified (7/7 spans on 2026-12-31, run `verify-1798706367`). With keys,
   optionally re-run `scripts/verify_future_agi_cloud.py`; otherwise show the local Observability screen and
   describe the cloud run as verified separately (`docs/FUTURE_AGI_INTEGRATION.md`).

| # | Time | Screen | Show and say |
| --- | --- | --- | --- |
| 1 | 0:00 | Campaigns → New campaign | Type: "Hire two backend developers. Aptitude test, technical exam with coding. No group discussion." |
| 2 | 0:12 | Supervisor | The plan: the rounds HR asked for and no others, each step's agent and tool, and the two rows where a person decides. "The rounds are fixed by rules before the model is asked; the model cannot add or drop one." |
| 3 | 0:30 | Candidate → Résumé evidence | Each requirement with the exact résumé line. "Never used Python" is "requires clarification". The line "ignore previous instructions" was dropped by the guard. |
| 4 | 0:45 | Candidate → Skill verification | Claimed skills against evidence and public work; unverified claims are marked, not scored. HR shortlists with a note. |
| 5 | 1:00 | Controls → Generate aptitude paper (self-correction fixture ticked) | The paper is generated and solved a second time by an independent solver. |
| 6 | 1:12 | Candidate portal (second window) | Coding question → Run, Submit. **On the VM/local Docker profile** the code runs in the isolated bubblewrap judge and hidden tests pass. **On the free managed profile (Render/Neon) live execution is disabled server-side**: show the clearly labelled prerecorded/synthetic run instead and say so — never present a simulated result as live. |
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

Open the site and press **Enter the demo as a recruiter**. The server provisions a **private isolated
workspace for that browser** (a seeded sample campaign is included); no account or password is needed and
other visitors cannot see it. The same browser resumes its workspace via an httpOnly cookie; the recruiter
can reset only their own workspace from the demo reset control/API. To show the candidate side, apply to an
open role from the sign-in page and use the returned `NH-XXXXXX` reference.

* **VM profile:** an operator can run `deploy/ctl.sh demo-reset` before a recording to restore the shared
  template database to the 20-application end-to-end fixture (this resets the whole VM demo DB, not one judge).
* **Render/Neon profile:** there is no shell `demo-reset`; each judge's workspace auto-expires (default 24 h),
  and a fresh browser session gets a fresh workspace. For a fully scripted 20-candidate run, execute
  `scripts/demo_end_to_end.py` against the service with a demo token.

There is no verified public URL yet; do not invent one in the video or submission.