# TheNewHR

Future AGI Hacks · Track 03 · Hiring and people

A recruiter can check which technical requirements have a cited résumé line, investigate public repository signals and approve a follow-up in one workspace. Candidates with private work keep the same résumé coverage. The recruiter makes every hiring decision.

## Run on Linux

Use Python 3.12 and a fresh virtual environment. The first evaluation can take several seconds while the SDK loads.

```bash
git clone https://github.com/Gaushik2008/TheNewHR.git
cd TheNewHR
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

Open http://127.0.0.1:8080 exactly. Use Load example, then Review evidence. Expect three cited requirements out of four. JavaScript does not satisfy Java. Try sample exercises a fixture. Check GitHub uses a public username. In Interview, block a future UTC slot, try to book it, then use the suggested time. Approve the invitation into the local outbox. Try “reschedule please” with a different time. Try “reject application” and check Activity before approving.

## Design and boundaries

* ProofScreen extracts distinct terms from a fixed technical vocabulary in app.py. Use an affirmative requirements list. Each cited mention earns one coverage point. A zero means no eligible line. The scanner accepts lines beginning with supported verbs or Skills and skips common identity, contact, education, negative and instruction patterns. Provide exact name and institution in the separate fields. Review and anonymize text manually first. Unusual formats, aliases, ambiguous terms such as Go, mixed claims and negation can fool these rules. No photo processing, applicant ranking or automated selection.
* SkillVerify reads primary languages for up to 100 recently pushed, owned public GitHub repositories and excludes forks. An observed language cannot prove who wrote the code. Missing signals and network errors leave claims unverified. Handles go to GitHub. Local case records retain the signal, not the handle.
* CandidateLoop fits a TF-IDF logistic regression model on 21 short requests at startup. Low confidence requests trigger clarification. The model selects a draft category. Deterministic tools check 45-minute UTC intervals, suggest an opening, and check again on approval. Rescheduling replaces the old booking after approval. The calendar covers local cases and manually blocked times only. SQLite stores excerpts, activity, reservations and messages in thenewhr.sqlite. Delete case releases its booking.
* Single-user localhost prototype. Anyone with local access can approve. Use synthetic data. No access roles, encrypted storage, independent approval identity, external calendar sync or transactional email retry. A crash after SMTP acceptance can leave delivery uncertain. Check the mailbox before retrying.

## How the agent catches mistakes

Future AGI's local equals evaluator checks proposed citations against the original source line. A second case-sensitive comparison rejects changed text. The check verifies copying, not truth or competence. A naive substring baseline credited JavaScript for Java and counted negated claims. Word boundaries and line filters address those cases. Public signals never change coverage. Only an explicit recruiter action can release a draft, and a version check rejects stale approvals.

## Reproduce the checks

```bash
python -m unittest -v
python evaluate_cases.py
```

The 12 synthetic checks in results.txt measure expected mention detection, including negative controls. The baseline passed 6 and TheNewHR passed 12. This small development set does not measure hiring accuracy or demographic fairness. Workflow tests use test doubles for external services.

For the optional browser test, stop the server, install Playwright with python -m pip install playwright and run python -m playwright install chromium followed by python demo.py. Set CHROME to an installed Chromium executable if needed. The script uses a temporary database, disables SMTP, exercises the UI, checks narrow-screen overflow and prints the frame directory. Use the frames and local evaluation results to prepare a captioned walkthrough.

## Optional services

Export FI_API_KEY and FI_SECRET_KEY in the server shell for Future AGI Observe. Restart, run the example, then check project TheNewHR for screening, repository, intent, calendar and approval spans. The application adds counts and action labels to spans. Use only synthetic inputs for cloud testing. Verify dashboard receipt before claiming tracing. Local evaluations work without keys.

For outbound mail set SMTP_HOST, SMTP_USER, SMTP_PASSWORD and optionally SMTP_PORT (default 465, implicit TLS). Use a test mailbox first. When configured, approval sends real mail to the entered recipient. Leave SMTP_HOST unset for local-only drafts. Keep all credentials outside the repository.

## Submission

[Event](https://spaces.geekroom.co.in/hackathons/future-agi-hacks) · [Participant guide](https://spaces.geekroom.co.in/images/programs/future-agi-hacks/participant-guide.pdf)

Submit this public repository with a 2–3 minute TheNewHR demo and the description above. For bonus evidence capture an actual Future AGI dashboard trace, local evaluation scores and the Java regression example. Registration closes 31 December 2026. Submit through Spaces by 7 January 2027 at 11:59 PM IST.
