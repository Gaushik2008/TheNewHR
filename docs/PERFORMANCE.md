# Performance

Measured with `scripts/load_test.py` on 2026-12-25: one uvicorn worker, SQLite, 8 CPU cores, client and
server on the same machine, 20 concurrent clients. Raw results: `benchmarks/load_test_results.json`.
Only these workloads were run; nothing here is an extrapolation.

| Applications | Submit p50 / p95 / p99 (ms) | List applications p50 / p95 / p99 (ms) | Campaign overview p50 / p95 / p99 (ms) | Evidence review of all (s) | Errors |
| ---: | --- | --- | --- | ---: | ---: |
| 10 | 66 / 113 / 113 | 70 / 146 / 146 | 105 / 139 / 139 | 4.0 (includes first-use SDK import) | 0 |
| 100 | 189 / 306 / 471 | 411 / 604 / 678 | 693 / 1011 / 1177 | 0.5 | 0 |
| 1,000 | 152 / 209 / 259 | 2664 / 3617 / 4126 | 2946 / 3987 / 4356 | 5.6 | 0 |

Throughput for submissions was 84–128 applications per second. Server memory (RSS) went from 122 MB
at start to 436 MB after the first evidence review (the Future AGI SDK and its dependencies load on first
use) and 546 MB after the 1,000-application run. The climb after the first import was about 110 MB across
1,100 applications; a leak was neither confirmed nor ruled out by a longer run.

## What was fixed

Before the fix the application list ran four queries per row: p50 was 1.4 s at 100 applications and the
1,000-application run did not finish within 280 s. The list now loads in four queries in total.

## Known bottlenecks

- At 1,000 applications the list and overview take 2.7–3 s because they return every row with 20
  clients reading at once. Server-side pagination is the next step; the HR table currently filters in the
  browser.
- `/api/health` takes 0.2–0.6 s under load because it also checks model providers. `/api/live` is the
  cheap liveness probe.
- One worker and SQLite. PostgreSQL passes the test suite in CI but was not load tested.
- CPU-only local model inference: 8–29 s per plan, a few seconds per reply. Model calls are not part of
  the load test.
- Concurrent examinations and bulk communication were not load tested.
