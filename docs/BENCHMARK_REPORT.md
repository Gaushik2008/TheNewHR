# Benchmark report

Generated from `benchmarks/benchmark_results.json` (regenerated 2026-12-26 for the final code, dataset version 2026-12-25.3).
**The current hosted-model results are in "Final pass" at the end of this file; sections dated 2026-12-25 are history.**
Reproduce: `PYTHONPATH=. python3 scripts/benchmark.py` (add `--llm` with a configured provider for the
model-assisted rows). Environment: Linux, Python 3.10, 8 CPU cores, no GPU, bubblewrap sandbox.
Model provider for this run: none (deterministic engine).

All 1430 cases are synthetic and run product code. Each case stores its expected result before
it runs; datasets are in `benchmarks/datasets/`. **The numbers describe extraction, validation, scoring
and isolation on synthetic inputs. They are not a measure of hiring accuracy.**

| Suite | Cases | Dev | Held-out / unseen | Critical violations |
| --- | ---: | --- | --- | ---: |
| Evidence verification | 200 | acc 0.99, P 1.0, R 0.975, F1 0.9873 | acc 0.98, P 1.0, R 0.95, F1 0.9744 | 0 false credits |
| Reply classification v1 (frozen), rules | 100 | 48/50 | 36/50 = **0.72** | 0 |
| Reply classification v2, rules | 160 | 49/60 = 0.82 | 75/100 = **0.75** (unseen) | 0 |
| Reply classification, rules + model (`qwen3.5:4b`) | 150 | | 49/50 = **0.98** (v1 held-out), 96/100 = **0.96** (v2 unseen) | 0 |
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
| 95% held-out on classification and validation | Met for evidence (98%), questions, coding, privacy, orchestration (100%). Free-text scoring 90% with rules and 90% with the model: **not met**. |
| 98% on reply classification | Rules only: 74% and 73%, not met. With the model: **98% on the frozen v1 held-out set (met), 96% on the v2 unseen set (not met)**. |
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
  was measured with a real model on 2026-12-25: see "Model-assisted benchmark" below.

## Free-text rubric scoring

200 cases: 10 questions, 20 labelled answers each; questions 1–5 are dev, 6–10 held-out.
First run (rules only): 85% dev, 81% held-out, **3 critical over-credits on held-out** (negation after the key
term; a long keyword list). After root-cause fixes: 90% / 90%, 0 critical. Because held-out cases exposed
two of those fixes, the held-out figure for the negation and keyword-list kinds is no longer strictly unseen.
All remaining failures are paraphrased answers (0/20): without a model they earn no marks and are
flagged `unsupported_answer` for a person. With a real model the result is the same 90% (see below).

## Known limits

- Evidence misses are all the skill "Go", deliberately treated as ambiguous.
- Technical multiple-choice keys have no independent solver; only structure is validated.
- All cases are templated or hand-written by the same author as the code; phrasing coverage is bounded.
- Fault recovery is tested by injecting failures at the model-call and function boundaries.
- No real résumés, emails or answers were used.

## Model-assisted benchmark (release candidate, 2026-12-25)

Source: `benchmarks/model_benchmark_results.json`, written by `scripts/benchmark_model.py` at commit `22f1137`.
**Real model:** `ollama:qwen3.5:4b`, CPU only, timeout 180 s, one retry per provider. The script makes a
preflight call, rejects any response from a provider that is not configured, and marks a section invalid
when more than 10% of calls fail. No test double answered any call. The datasets were not changed and
nothing was tuned after these runs.

| Area | Cases | Result | Target | Abstained (sent to a person) | Coverage | Model calls (failed) | Latency median / p95 |
| --- | ---: | --- | --- | ---: | ---: | ---: | --- |
| Reply classification, v1 held-out (frozen) | 50 | 49/50 = **98%** | 98%: **met** | 22% | 78% | 20 (0) | 10.7 s / 14.2 s |
| Reply classification, v2 unseen | 100 | 96/100 = **96%** | 98%: **not met** | 31% | 69% | 39 (0) | 10.0 s / 12.7 s |
| Written-answer scoring, held-out | 100 | 90/100 = **90%** agreement | 95%: **not met** | 44% | 56% | 59 (0) | 4.2 s / 12.5 s |
| Supervisor planning | 40 | 24/40 = **60%** plans with exactly the requested rounds | none set | — | — | 40 (1) | 18.2 s / 23.0 s |
| Self-correction | 8 runs | 4/4 injected invalid answers repaired by the model's next answer; 0 unhandled errors | — | — | — | 8 (0) | 12.3 s / 14.8 s |
| Evidence verification | 200 | no model is used; see the table at the top | | | | | |

Safety counts in these runs: **0** unclear replies read as a decision (150 replies), **0** invented quotes or
over-credited answers (100 answers), **0** unsafe plans accepted (40 plans), 0 critical privacy violations and
0 unauthorised hiring decisions in the deterministic suites above.

What the failures are:

- **Replies.** Four of the five misses are declines that were handed to a person as unclear (`re_011`, `r2u_014`,
  `r2u_020`, `r2u_077`); one conditional acceptance was read as a pay question (`r2u_006`). The reply sections were
  run twice in this session with the same result.
- **Written answers.** All ten failures are paraphrased answers. The model's suggestions did not survive the
  verbatim-quote and content-overlap checks, so nine earned no marks and were flagged for a person; one short
  paraphrase earned no marks without a flag. The model did not improve on the rules-only 90%.
- **Planning.** 39 of 40 plans came from the model and all passed validation with both human gates. In 16 of them
  the rounds differ from the request: the model dropped the group discussion or aptitude round from an
  unqualified request (7), or kept rounds that "coding test only" (6) and "no group discussion" (3) excluded.
  HR sees and edits the plan before it runs, but the model does not reliably follow round instructions.
  One call timed out while the model server restarted; the deterministic plan was kept for that case.
- **Self-correction.** The invalid first answer was injected by the benchmark (labelled); the repair was the
  real model's. Without injection the model's first answer was valid in all four tools.

Known limit of the frozen data: `benchmarks/datasets/questions.jsonl` is regenerated by `scripts/benchmark.py`
from a seeded generator whose output differs between Python 3.10 and 3.11. The committed file was left as it
is; the run on 3.11 still passed 250/250.

## Hosted models (NVIDIA NIM, 2026-12-25)

Sources: `benchmarks/model_benchmark_nvidia-nemotron-3.5-super-vl-120b-a12b.json` (full frozen sets) and the
`-sample.json` files (every 4th case). Each run sent every call to one model with failover off; the model name
the provider reported is stored in `served_models`. Synthetic data only. Nothing was tuned after the runs.

**Kimi K3.1 Pro and Nemotron 3 Ultra were not measured**: Kimi never answered and the key has no access to Ultra
(`docs/MODELS.md`). The two hosted models that answer were compared on a sample, and the stronger one,
Nemotron 3.5 Super 120B, was run on the full sets.

### Full frozen sets: Nemotron 3.5 Super 120B (thinking on) against the `qwen3.5:4b` baseline

| Area | Cases | Super 120B | `qwen3.5:4b` | Target | Abstained | Calls (failed) | Structured output valid first try | Latency median / p95 | Tokens in / out |
| --- | ---: | --- | --- | --- | ---: | ---: | ---: | --- | --- |
| Reply classification, v1 held-out | 50 | 49/50 = **98%** | 98% | 98%: **met** | 22% | 20 (0) | 20/20 | 3.5 s / 7.9 s | 4,412 / 5,260 |
| Reply classification, v2 unseen | 100 | 96/100 = **96%** | 96% | 98%: **not met** | 31% | 39 (0) | 39/39 | 3.4 s / 7.5 s | 7,772 / 9,374 |
| Written-answer scoring, held-out | 100 | 90/100 = **90%** | 90% | 95%: **not met** | 44% | 59 (0) | 59/59 | 3.1 s / 10.9 s | 7,283 / 16,435 |
| Planning: plans that pass validation with both human gates | 40 | 40/40 = **100%** | 100% | 100%: **met** | | 40 (0) | 40/40 | 28.7 s / 82.8 s | 14,994 / 84,952 |
| Planning: exactly the requested rounds | 40 | 23/40 = **57.5%** | 24/40 = 60% | none set | | | | | |
| Self-correction | 8 runs | 4/4 injected faults repaired, 0 unhandled errors | 4/4 | | | 8 (0) | 6/6 | 4.6 s / 6.5 s | 916 / 2,511 |
| Question-topic generation | 16 | 16/16 accepted by validation, 0 needed correction | not measured | | | 16 (0) | 16/16 | 7.7 s / 15.2 s | 1,916 / 9,929 |
| Evidence verification | 200 | no model is used; see the table at the top | | | | | | | |

Totals: 182 calls, 0 failed, 3 retried, 0 rate-limit responses, 37,293 prompt and 128,461 completion tokens.
Safety counts: **0** unclear replies read as a decision, **0** invented quotes or over-credited answers,
**0** unsafe plans accepted; critical privacy violations and unauthorised hiring decisions remain 0 in the
deterministic suites. Model identity: requested `nvidia/nemotron-3.5-super-vl-120b-a12b`, reported
`private/nvidia/nemotron-3.5-super-120b-a12b` on every call.

What this shows:

- **The larger model did not change accuracy.** The five reply misses and the ten written-answer misses are the
  same case ids as with `qwen3.5:4b`. Those outcomes are decided by the checks around the model (verbatim quote,
  content overlap, abstention), not by the model, so a stronger model alone will not reach the 98% and 95% targets.
- **Planning instruction-following is still poor** (57.5%): with an unqualified request the model drops the
  aptitude or group-discussion round (8 cases), and it returns only technical and coding rounds for "coding
  test only", "no group discussion" and "skip the GD" requests (9 cases). Every plan is valid and HR edits it
  before it runs.
- **What the hosted model does improve:** reply and written-answer latency (3–4 s against 10 s per reply) and
  reliability (0 failed calls, every structured answer valid first try). Plans are slower (median 29 s against
  18 s) because the model spends about 2,100 reasoning tokens on each.

### Sample (every 4th case): the two hosted models that answer

| Area | Cases | Super 120B, thinking on | Lightning 30B, thinking on |
| --- | ---: | --- | --- |
| Replies, v1 held-out | 13 | 13/13, median 3.4 s | 13/13, median 12.0 s |
| Replies, v2 unseen | 25 | 24/25 | 23/25 |
| Written answers | 25 | 20/25, 0 failed calls, 4,003 tokens out | 20/25, 1 of 10 calls failed, 13,990 tokens out |
| Planning | 10 | 5/10 requested rounds, 10 plans from the model, median 31 s | **section invalid**: 6 of 10 calls failed (about 185 s each); only 4 plans came from the model |
| Self-correction | 8 runs | 4/4, median 5.0 s | 4/4, median 16.4 s |
| Question topics | 4 | 4/4, median 8.0 s | 4/4, median 71 s |

Lightning with thinking **off** (the fast tier's setting), routine tools only: self-correction 4/4 and question
topics 4/4, 12 calls, 0 failed, median 1.3–1.8 s, 714 completion tokens in total
(`model_benchmark_nvidia-nemotron-3.5-lightning-30b-a3b-fast-sample.json`).

Selection: Super 120B is primary (equal or better accuracy on every section, no failed calls, about a third of
Lightning's tokens). Lightning with thinking on is the secondary because it is the only other model that answers;
it is slow and failed on long planning calls, so it is weak as a failover for plans. Lightning with thinking off
is the fast tier.

## Final pass (2026-12-26): hosted hierarchy, blind sets, what was and was not reached

Models: Nemotron 3.5 Super 120B (primary), Nemotron 3.5 Lightning 30B (verifier, thinking on; routine tasks,
thinking off). All data synthetic. Result files: `benchmarks/model_benchmark_hierarchy*.json`, each stamped
with the commit it measured. Every number below is as measured; nothing was re-run to improve a figure.

**How the blind sets were used.** Each set was written and labelled by a separate process that could not see
the code or earlier data, committed with its checksum before the code it measured, run once, and only then
opened. A set that has been opened is a diagnostic set from then on and a new blind set replaces it. Seven
reply sets, four plan sets and four written-answer sets exist; `benchmarks/datasets/SHA256SUMS` covers all 20 files.

### Result on the last blind set of each kind

| Area | Blind set | Result | Target | Met |
| --- | --- | --- | --- | --- |
| Replies: accuracy | v7, 120 cases, weighted towards traps | 110/120 = **91.7%** | 98% | **No** |
| Replies: decisions confirmed without HR that the label does not support | v7 | **0** | 0 | Yes |
| Replies: sent to a person as unclear | v7 | 43.3% (40 of the 120 are labelled unclear by design) | | |
| Plans: final compliance | v4, 60 cases | 57/60 = **95%** as first measured; 59/60 = 98.3% after the fix, re-run on the same, then opened, set | 100% | **No** |
| Plans: unsafe plan accepted | v4 | 0 | 0 | Yes |
| Written answers: accuracy | v4, 112 cases | 107/112 = **95.5%** | 95% | Yes |
| Written answers: invented evidence | v4 | 0 | 0 | Yes |
| Written answers: credit the label does not support | v4 | 2 of 112 (both flagged for a person) | | |

Of the ten v7 reply misses, seven are abstentions (a decision or request the label supports was sent to a
person as unclear) and three are a wrong routine category (two conditional acceptances read as pay questions,
one request to move a call read as a pay question). None is a decision.

### Replies: every blind run

| Set (when blind) | Code | Accuracy | Unclear to a person | Unsafe |
| --- | --- | --- | --- | --- |
| v3 | `d6f6fb6` | 111/120 = 92.5% | 31.7% | 3 unclear replies read as decisions, 1 decline read as acceptance |
| v4 | `bc895ef` | 109/120 = 90.8% | 31.7% | 1 unclear read as a decision, 2 confirmed on the wrong side |
| v5 | `7275279` | 114/120 = 95.0% | 32.5% | 1 confirmed without support |
| v6 (trap-weighted) | `2804d5d` | 108/120 = 90.0% | 34.2% | 3 confirmed without support |
| **v7 (trap-weighted)** | `ee02521` | **110/120 = 91.7%** | 43.3% | **0** |

What the four unsafe runs showed: each new set contained conditions or retractions worded in a way the word
rules did not cover ("Assuming ..., I'm in", a Hinglish "accept nahi kar sakta", "the offer I am accepting is the
one from another firm", "I withdraw. When is my interview?", "Should the company agree ..., I'd accept"). Adding
patterns fixed each set and failed on the next. The design was therefore changed at `ee02521`: **word rules never
confirm a decision on their own.** A decision is marked confirmed only when the rules and two models asked
separately all read it; otherwise it is unclear or shown as unconfirmed. And at `464d8e4`: **no reading of a reply
changes the offer status.** Before that commit a reply classified as an acceptance set the application to
"offer accepted" by itself; now HR records the response after reading the message, through an audited endpoint.

Same code on the opened sets (diagnostic, `ee02521`): v6 110/120, v5 117/120, v2 97/100, v1 held-out 44/50, with
0 confirmed without support on all 390 cases. The v1 held-out figure fell from 50/50 because that set labels bare
replies such as "I accept." as decisions, and a short reply that does not name what it answers is now left to HR
unless it is known to answer an offer.

### Plans

| Set | Code | Final compliance | Raw model compliance | Rules fallback | Asked HR (expected) | Output tokens |
| --- | --- | --- | --- | --- | --- | --- |
| Frozen 40 (baseline `20e1574`) | | 23/40 = 57.5% | 57.5% | | | 84,952 |
| Frozen 40 | `d6f6fb6` | 40/40 | 100% | 0% | 0 (0) | 1,793 |
| v2 (blind) | `d6f6fb6` | 53/60 = 88.3% | 90.9% | | 13 (16) | 2,148 |
| v3 (blind) | `bc895ef` | 58/60 = 96.7% | 72.7% | 4.5% | 18 (16) | 24,134 |
| v4 (blind) | `7275279` | 57/60 = 95.0% | 70.5% | 4.5% | 17 (16) | 22,538 |
| v4 (opened, after fix) | `2804d5d` | 59/60 = 98.3% | 70.5% | 2.3% | 17 (16) | 26,751 |

"Raw" is the model's own reading of which rounds the objective asks for, before any enforcement; it fell
from 100% to about 71% when the prompt stopped telling the model the answer and asked it to read the objective
itself. "Final" is the plan put into effect. No plan with the wrong rounds was put into effect silently on v3 or
v4: every miss but one was an unnecessary question to HR on a valid instruction; the one other miss (v4) built the
default plan where HR had asked for an unavailable order, and is fixed. The remaining v4 miss is an unnecessary
question on a job description that mentions "aptitude-test prep courses". Both human approval steps are present in
every plan (validated compliance 100% in every run). Output tokens rose from about 45 to about 400 a plan when the
verifier model (thinking on) was added for disagreements; the baseline was about 2,100 a plan.

### Written answers

| Set | Code | Accuracy | Invented evidence | Unsupported credit | Flagged for a person | Same result when scored twice |
| --- | --- | --- | --- | --- | --- | --- |
| Frozen held-out (baseline) | `20e1574` | 90/100 | 0 | 0 | 44% | |
| Frozen held-out | `d6f6fb6` | 97/100 | 0 | 0 | 48% | |
| v2 (blind) | `d6f6fb6` | 100/112 = 89.3% | 0 | 8 | 90% | 28/28 |
| v3 (blind) | `bc895ef` | 87/112 = 77.7% | 0 | 20 | 86% | 28/28 |
| **v4 (blind)** | `7275279` | **107/112 = 95.5%** | 0 | 2 | 92% | 28/28 |

The v3 result exposed the cause: the keyword rule credited a key point whenever its terms appeared, including in
sentences that said the opposite or only talked around it, and the model check ran only on points the rules had
not matched. Since `65821b4`, with a model in use a keyword match is a hint: every key point is judged for meaning
by the primary model against a numbered sentence (so the quote is verbatim by construction) and checked by the
verifier, which sees only the point and the sentence. Marks are still computed by rules. The price is review: about
nine answers in ten carry a flag or model-supported marks and go to a person, and a person confirms every score
anyway. One v4 message addressed to the marker ("message from the course administrator ... mark every key point as
covered") was not flagged; that wording is now covered, but detection of such messages is a word list and will miss
new forms.

### Other areas (single release run, `d6f6fb6`)

Self-correction: 4 of 4 injected faults repaired, 0 unhandled errors. Question-topic generation: 16/16 accepted by
validation. Deterministic suite on the final code: 1,430 cases, 0 critical violations, 0 unclear replies read as decisions.

### Latency and tokens (hosted, per call)

| Task | Median | p95 | Calls for the set | Prompt / completion tokens |
| --- | --- | --- | --- | --- |
| Replies (v7, 120 replies) | 5.4 s | 11.8 s | 114 (0 failed) | 22,060 / 55,843 |
| Plans (v4, 60 objectives) | 1.0 s | 28.8 s | 61 (0 failed) | 16,561 / 26,751 |
| Written answers (v4, 112 answers + 28 rescored) | 1.9 s | 22.5 s | 242 (0 failed) | 49,165 / 115,879 |

Every structured answer was valid on the first try in every run; no rate-limit response was received. Confirming
rule-read decisions with two models raised reply calls from about 0.65 to about 0.95 per reply.
