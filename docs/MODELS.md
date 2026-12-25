# Model hierarchy

Status on 2026-12-25: implemented and unit-tested against a local stand-in server. **No call has been made to
the hosted models yet**, because no NVIDIA API key was available; the comparison table at the end is empty
until `scripts/benchmark_model.py` is run with a key.

## Which model does what

| Role | Model | Used for | Tried after it |
| --- | --- | --- | --- |
| Primary | `moonshotai/kimi-k3.1-pro` | Complex reasoning: Supervisor plans, written-answer checks, reply reading, question topics | Secondary, then offline fallback |
| Secondary | `nvidia/nemotron-3-ultra-550b-a55b` | Independent second opinions (a different model from the one that answered), and failover | Primary, then offline fallback |
| Fast | `nvidia/nemotron-3.5-lightning-30b-a3b` | Routine text only: discussion topics, message drafts, the provider test | Secondary, then offline fallback |
| Offline fallback | `ollama:qwen3.5:4b` | Only when no hosted model answers | Rules |

All three identifiers were confirmed in NVIDIA's public model listing (`GET https://integrate.api.nvidia.com/v1/models`)
on 2026-12-25. The mapping from task to tier is `TIER_BY_PURPOSE` in `thenewhr/llm.py`. Turn it on with
`THENEWHR_LLM_PROVIDER=nvidia_nim,ollama`; the local model is tried last whatever order is written.

## Reasoning settings

Only fields NVIDIA documents for a model are sent.

- **Nemotron 3 Ultra:** `chat_template_kwargs: {"enable_thinking": true}` (its documented default effort is high).
- **Nemotron 3.5 Lightning:** `chat_template_kwargs: {"enable_thinking": false}`, because it handles routine text.
- **Kimi K3.1 Pro:** NVIDIA's documentation page for this model returned 404, so no reasoning field is sent by
  default. Set `NVIDIA_NIM_EXTRA_PRIMARY` (JSON) once the supported field is known.
- The two reasoning models get at least 4,096 output tokens so that thinking does not crowd out the answer.
  `<think>` blocks are removed from answers. The temperature stays at the application's 0.2.

## Credentials, limits and data

- One key, read from the environment or from a local `.env` file that git and Docker ignore. The key is sent only
  in the `Authorization` header to the configured NVIDIA endpoint; it is not logged, stored in the database,
  returned by any API, or given to the judge worker (CI checks the last point).
- Requests are paced under `NVIDIA_NIM_RPM` (default 30 per minute) for that one key. After an HTTP 429 the
  client waits for `Retry-After` (30 s if absent); a wait longer than 20 s fails over instead. Keys are not rotated.
  NVIDIA's pages state no numeric limit; check the limit of your own account and set `NVIDIA_NIM_RPM` to it.
- Before any text goes to a hosted model, e-mail addresses, links, phone numbers and long digit runs are replaced
  with placeholders. Names are not removed. Résumé text is not sent to models at all: evidence verification is
  rule-based. The benchmark data is synthetic.
- Health: `GET /api/health` and `GET /api/llm/status` list, per tier, the models in the order they are tried and
  whether NVIDIA currently lists each model. Each provider gets `THENEWHR_LLM_RETRIES` extra attempts (default 1).

## What does not change

Models only suggest. Plans are validated and keep both human approval steps; quotes are checked verbatim against
the source; marks are computed by rules and confirmed by a person; no model output can shortlist, select or reject.

## Benchmark comparison

    PYTHONPATH=. python3 scripts/benchmark_model.py --model moonshotai/kimi-k3.1-pro
    PYTHONPATH=. python3 scripts/benchmark_model.py --model nvidia/nemotron-3-ultra-550b-a55b --role secondary

Each run sends every call to that one model, on the same frozen datasets as the `qwen3.5:4b` baseline in
`benchmarks/model_benchmark_results.json`. The primary model is to be chosen from these results.
