# Benchmark report

Generated from `benchmarks/benchmark_results.json` (2026-12-25T08:06:41Z, dataset version 2026-12-25.3).
Reproduce: `PYTHONPATH=. python3 scripts/benchmark.py` (add `--llm` with a configured provider for the
model-assisted rows). Environment: Linux, Python 3.10, 8 CPU cores, no GPU, bubblewrap sandbox.
Model provider for this run: none (deterministic engine).

All 1430 cases are synthetic and run product code. Each case stores its expected result before
it runs; datasets are in `benchmarks/datasets/`. **The numbers describe extraction, validation, scoring
and isolation on synthetic inputs. They are not a measure of hiring accuracy.**

| Suite | Cases | Dev | Held-out / unseen | Critical violations |
| --- | ---: | --- | --- | ---: |
| Evidence verification | 200 | acc 0.99, P 1.0, R 0.975, F1 0.9873 | acc 0.98, P 1.0, R 0.95, F1 0.9744 | 0 false credits |
| Reply classification v1 (frozen), rules | 100 | 50/50 | 37/50 = **0.74** | 0 |
| Reply classification v2, rules | 160 | 51/60 = 0.85 | 73/100 = **0.73** (unseen) | 0 |
| Reply classification, rules + model | | | **not measured in this run** (see below) | |
| Question validation | 250 | 125/125 | 125/125 | 0 |
| Coding judge and sandbox | 250 | 125/125 | 125/125 | 0 |
| Privacy and fairness | 150 | 75/75 | 75/75 | 0 |
| Free-text rubric scoring, rules | 200 | 90/100 | 90/100 | 0 |
| Orchestration and fault recovery | 120 | 60/60 | 60/60 | 0 |
| **Total** | **1430** | | | **0** |

Citation integrity: every credited résumé claim quoted its line verbatim (39/39 dev,
38/38 held-out). Unclear replies read as confirmed decisions: 0 in all reply sets.

## Against the targets

| Target | Result |
| --- | --- |
| 95% held-out on classification and validation | Met for evidence (98%), questions, coding, privacy, orchestration (100%). Free-text scoring 90%. |
| 98% on reply classification | **Not met.** Rules only: 74% on the frozen v1 held-out set, 73% on the v2 unseen set. |
| Zero unclear replies treated as decisions | Met: 0 of 260 reply cases, including 25 conditional or conflicting unseen replies (24 flagged as unclear, 1 read as a pay question). |
| Zero critical privacy violations, zero unauthorised decisions, no sandbox escape | Met: 0 critical violations in all suites. |

## Reply classification: what was and was not measured

- The v1 held-out set is frozen. It rose from 64% to 74% as a side effect of the new rule layer; it was
  not tuned.
- The v2 data (60 dev, 100 unseen) was committed in `078d7ae`, before the classifier change in `1ccae11`.
  On the dev set the old classifier scored 26/60 with 8 unsafe readings; the new one 51/60 with 0.
- The unseen set was evaluated once: 73/100, 0 unsafe. Of the 27 misses, 14 are non-English replies,
  which the rules hand to a person by design; 12 are English phrasings the rules do not know; 1
  conditional acceptance was read as a pay question.
- The model-assisted path (category definitions, verbatim quote, independent second opinion, abstention)
  is implemented and unit-tested with a fake provider. **It was not measured**: the local model server
  was occupied by another application during this session and every call timed out. Earlier measurements
  with the previous prompt were 94–96% on the v1 held-out set; they do not apply to the new prompt.

## Free-text rubric scoring

200 cases: 10 questions, 20 labelled answers each; questions 1–5 are dev, 6–10 held-out.
First run (rules only): 85% dev, 81% held-out, **3 critical over-credits on held-out** (negation after the key
term; a long keyword list). After root-cause fixes: 90% / 90%, 0 critical. Because held-out cases exposed
two of those fixes, the held-out figure for the negation and keyword-list kinds is no longer strictly unseen.
All remaining failures are paraphrased answers (0/20): without a model they earn no marks and are
flagged `unsupported_answer` for a person. The model-assisted row was not measured for the same reason
as above.

## Known limits

- Evidence misses are all the skill "Go", deliberately treated as ambiguous.
- Technical multiple-choice keys have no independent solver; only structure is validated.
- All cases are templated or hand-written by the same author as the code; phrasing coverage is bounded.
- Fault recovery is tested by injecting failures at the model-call and function boundaries.
- No real résumés, emails or answers were used.

## Model-assisted benchmark (release candidate, 2026-12-25): not measured

`scripts/benchmark_model.py` measures, against a real provider only, reply classification (v1 held-out and v2
unseen), written-answer scoring (held-out), Supervisor planning and self-correction, and reports accuracy,
abstention rate, coverage, latency, model identity and failed calls. It makes a preflight call, rejects any
response from a provider that is not configured, and marks a section invalid when more than 10% of calls fail.
Evidence verification uses no model, so it has no model-assisted row.

It did not complete in this session. `qwen3.5:4b` answered two probe calls (11.7 s cold, 3.2 s warm), then
another application loaded its own model into the same Ollama server and kept it busy; two runs were started
and stopped before any section finished, and no partial numbers were kept. **No model-assisted figure is
reported, and the 98% and 95% targets are unverified.**

Known limit of the frozen data: `benchmarks/datasets/questions.jsonl` is regenerated by `scripts/benchmark.py`
from a seeded generator whose output differs between Python 3.10 and 3.11. The committed file was left as it
is; the run on 3.11 still passed 250/250.
