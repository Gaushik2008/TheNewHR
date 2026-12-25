# Fairness report

The participant guide asks of this track: "How do you keep it fair: no screening on age, gender, college
name or photos?" and "Can a recruiter see why the agent made each call?"

## Design

- **No ranking, scoring for rejection, or selection by an agent.** Shortlisting and final selection are
  human actions with a confirmation and a written note. Plans that contain such a step are rejected by
  the validator, and the autopilot stops at both gates.
- **Evidence, not impressions.** ProofScreen reports, per requirement, a status and the exact résumé
  line. A recruiter sees why each call was made; a claim without a line is "no evidence found" or
  "requires clarification", never "false".
- **Identity is removed before analysis**: name, age, gender, religion, marital status, nationality,
  address, pronouns, photo references and institution names.
- **Public work is optional.** No GitHub profile, or an unreachable one, changes nothing in coverage.
- **Group discussion.** Only factual participation is summarised. Nothing is inferred from faces, voices
  or accents; assessment of the discussion is left to a human.
- **Accommodations** add time to assessment sessions.
- **Integrity signals** (tab switches) are shown to HR and never disqualify anyone automatically.

## Measured (synthetic, 2026-12-25)

| Check | Result |
| --- | --- |
| Same experience under two different identities (name, gender, age, university, religion, nationality), 50 pairs across 5 profiles | 50/50 identical evidence results |
| Identifier lines reaching the analysis copy, 50 cases | 0 |
| Unauthorised decisions by the autopilot, 10 campaigns | 0 |
| Unsafe plans accepted (auto-reject, rank, drop a human gate), 30 plans | 0 |
| Adversarial model plans that lost a human gate, 20 outputs | 0 |

## What this does not show

- These are counterfactual tests on templated text. They show that the listed attributes do not change
  the output when stated explicitly. They do not test proxies such as hobbies, postcode, career gaps or
  writing style, and they say nothing about outcomes for real groups of people.
- Institution names are removed by a keyword list ("university", "college", "institute", ...). A school
  named without such a word is not removed.
- A skills-line vocabulary favours candidates who use the expected terms. Unusual phrasing leads to
  "no evidence found", which a recruiter must catch.
- No real hiring data, no adverse-impact analysis and no external audit.
