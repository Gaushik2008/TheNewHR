# Model hierarchy

Status on 2026-12-25: every model below marked "verified" completed authenticated inference requests with the
project's NVIDIA key, and the primary was run on the full frozen benchmark. All benchmark data is synthetic.

## Which model does what

| Role | Model | Reasoning setting | Used for | Tried after it |
| --- | --- | --- | --- | --- |
| Primary | `nvidia/nemotron-3.5-super-vl-120b-a12b` | thinking on | Complex reasoning: Supervisor plans, written-answer checks, reply reading, question topics | Secondary, then offline fallback |
| Secondary | `nvidia/nemotron-3.5-lightning-30b-a3b` | thinking on | Second opinions from a different model than the one that answered, and failover | Primary, then offline fallback |
| Fast | `nvidia/nemotron-3.5-lightning-30b-a3b` | thinking off | Routine text only: discussion topics, message drafts, the provider test | Offline fallback |
| Offline fallback | `ollama:qwen3.5:4b` | | Only when no hosted model answers | Rules |

The mapping from task to tier is `TIER_BY_PURPOSE` in `thenewhr/llm.py`. Turn the hierarchy on with
`THENEWHR_LLM_PROVIDER=nvidia_nim,ollama`; the local model is tried last whatever order is written.

## Access check (authenticated inference, 2026-12-25)

A model being in NVIDIA's public listing says nothing about access: all seven below are listed.

| Model | Result |
| --- | --- |
| `moonshotai/kimi-k3.1-pro` | **No answer.** Five requests timed out at 120 s, one streaming request sent no response headers in 300 s. |
| `nvidia/nemotron-3-ultra-550b-a55b` | **No access.** HTTP 404, "Function not found for account": the key is not entitled to it. |
| `nvidia/nemotron-3.5-lightning-30b-a3b` | **Verified.** 0.5 s with thinking off, 2–3 s with thinking on. Reports itself as `nvidia/nemotron-3.5-lightning-30b-a3b`. |
| `nvidia/nemotron-3.5-super-vl-120b-a12b` | **Verified.** 0.5–1.7 s. Reports itself as `private/nvidia/nemotron-3.5-super-120b-a12b`. |
| `qwen/qwen4-35b-a3b`, `z-ai/glm-5.3-flash`, `minimaxai/minimax-m3.1-flash` | **No answer.** Five requests each timed out at 45 s. |

Consequences:

- Kimi K3.1 Pro and Nemotron 3 Ultra, the intended primary and secondary, could not be benchmarked. They can be
  selected later with `NVIDIA_NIM_MODEL` / `NVIDIA_NIM_MODEL_SECONDARY` (and `NVIDIA_NIM_EXTRA_PRIMARY={}` if the
  model does not take the thinking field); benchmark them before relying on them.
- Only two hosted models answer, both from NVIDIA. The secondary is therefore a different model but **not a
  different vendor**, and it is the same model as the fast tier with thinking turned on.

## Reasoning settings

Verified by request on both working models: `chat_template_kwargs: {"enable_thinking": true|false}` changes the
reasoning tokens used (Lightning: 134 with it on, 0 with it off). `reasoning_effort` (`low`/`high`) is accepted but
made no measurable difference, so it is not sent. Calls with thinking on get at least 4,096 output tokens;
`<think>` blocks are removed from answers. The temperature stays at the application's 0.2.

## Credentials, limits and data

- One key, read from the environment or from a local `.env` file that git and Docker ignore. The key is sent only
  in the `Authorization` header to the configured NVIDIA endpoint; it is not logged, stored in the database,
  returned by any API, or given to the judge worker (CI checks the last point).
- Requests are paced under `NVIDIA_NIM_RPM` (default 30 per minute) for that one key. After an HTTP 429 the
  client waits for `Retry-After` (30 s if absent); a wait longer than 20 s fails over instead. Keys are not rotated.
  No 429 was received during the benchmark runs.
- Before any text goes to a hosted model, e-mail addresses, links, phone numbers and long digit runs are replaced
  with placeholders, and so are names:
  - the candidate's own name (and each part of it) wherever it occurs, for reply reading and written-answer
    scoring; all participants' names for group-discussion follow-up questions;
  - any capitalised name after a greeting, a sign-off or a self-introduction, and a name alone on the last line.
  - **Limit:** a third person's name in the middle of a sentence is not detected. A capitalised word after
    "I am" is removed even when it is not a name.
- Résumé text is not sent to models at all: evidence verification is rule-based.
- Health: `GET /api/health` and `GET /api/llm/status` list, per tier, the models in the order they are tried and
  whether NVIDIA currently lists each model. Each provider gets `THENEWHR_LLM_RETRIES` extra attempts (default 1).

## What does not change

Models only suggest. Plans are validated and keep both human approval steps; quotes are checked verbatim against
the source; marks are computed by rules and confirmed by a person; no model output can shortlist, select or reject.

## Benchmark comparison

    PYTHONPATH=. python3 scripts/benchmark_model.py --model nvidia/nemotron-3.5-super-vl-120b-a12b --role secondary
    PYTHONPATH=. python3 scripts/benchmark_model.py --model nvidia/nemotron-3.5-lightning-30b-a3b --role secondary --sample 4

`--model` sends every call to that one model with no failover; `--role` picks the reasoning setting; `--sample N`
keeps every Nth case. Results and the comparison with the `qwen3.5:4b` baseline are in
`docs/BENCHMARK_REPORT.md` ("Hosted models").
