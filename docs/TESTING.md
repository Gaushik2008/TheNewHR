# Testing

> **Update 2026-12-31:** the backend suite is now **140 passed, 2 skipped** on SQLite and **138 passed,
> 2 skipped, 2 deselected** on PostgreSQL 16 (`tests/test_usage_limits.py` and
> `tests/test_demo_isolation.py` were added). `alembic upgrade head && alembic check` is clean. The
> browser counts below (26/5/6, 42 audits) remain the CI values. The 2026-12-25 command block and its
> `88 passed` comment are historical.

All numbers below were observed on 2026-12-25 (Linux, Python 3.11.18, Node 22, 8 CPU cores, no GPU).

## Commands

```bash
python3 -m pytest tests -q --ignore=tests/browser   # 140 passed, 2 skipped (2026-12-31)
THENEWHR_TEST_OLLAMA=1 THENEWHR_TEST_GITHUB=1 python3 -m pytest tests/test_agentic.py -q   # the 2 skipped live tests
python3 -m unittest -q                               # legacy prototype: 15 OK
python3 evaluate_cases.py                            # legacy extraction: 12/12
PYTHONPATH=. python3 scripts/benchmark.py            # 1,430 cases, exits non-zero on a critical violation
cd frontend && npm run typecheck && npm run build

# Browser suites need a running server (use a scratch database):
THENEWHR_DB=/tmp/thenewhr-test.sqlite PYTHONPATH=. python3 -m uvicorn thenewhr.main:app --port 8099 &
THENEWHR_BASE_URL=http://127.0.0.1:8099 PYTHONPATH=. python3 tests/browser/test_workflows.py      # 26/26
THENEWHR_BASE_URL=http://127.0.0.1:8099 python3 tests/browser/test_webrtc.py                      # 6/6
PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8099                  # populate pages
THENEWHR_BASE_URL=http://127.0.0.1:8099 python3 tests/browser/test_accessibility.py               # 0 violations
PYTHONPATH=. python3 scripts/load_test.py --base-url http://127.0.0.1:8099 --applications 100 --concurrency 20
```

## What each suite covers

| Suite | Result | Covers |
| --- | --- | --- |
| `tests/test_core.py`, `test_engine.py`, `test_lifecycle.py` | pass | Auth, org isolation, intake, evidence, question generation and verification, exams, grading, lifecycle, autopilot gates |
| `tests/test_agentic.py` | pass (2 live tests opt-in) | Provider fallback, plan selection and validation, feedback-driven retry, sandbox isolation, reply policy |
| `tests/test_security.py` | pass | Cross-org and cross-candidate access, answer-key secrecy, login throttling, erasure, Future AGI guard, signal cursor |
| `tests/test_email_providers.py` | 7 pass | Gmail, Graph, SMTP, IMAP contracts against fake servers; fallback; webhook fails closed |
| `tests/test_judge_worker.py`, `test_durability.py`, `test_interviews.py`, `test_rubric.py`, `test_observability.py` | pass | Judge worker boundaries; crash and resume in each stage; interview conflicts and feedback; rubric scoring; trace redaction |
| `tests/test_migrations.py` | 2 pass | Alembic upgrade, downgrade, adopting an existing database without data loss |
| `tests/browser/test_workflows.py` | 26/26 | The whole HR and candidate journey in Chromium, including a 360 px pass |
| `tests/browser/test_written_answers.py` | 5/5 | HR writes a question and rubric, it is published, the candidate answers, HR confirms with the quoted evidence, the report shows it |
| `tests/browser/test_webrtc.py` | 6/6 | Two candidates in separate contexts: connected peers, live remote media, reconnect after reload, chat |
| `tests/browser/test_accessibility.py` | 0 violations on 42 page/width checks | axe-core WCAG 2.0–2.2 A/AA rules and horizontal overflow at 360, 768, 1280, 1920 px |
| `scripts/benchmark.py` | see `BENCHMARK_REPORT.md` | 1,430 synthetic cases against product code |
| `scripts/load_test.py` | see `PERFORMANCE.md` | Latency percentiles and memory at 10, 100 and 1,000 applications |

## Continuous integration

`.github/workflows/ci.yml` runs six jobs on every push: backend (lint, pytest with bubblewrap, legacy
tests, benchmark), postgres (migrate, drift check, suite), compose (the full stack end to end), browser
(workflow, WebRTC and accessibility suites in Chromium), dependency-scan (pip-audit, trivy, npm audit)
and frontend (typecheck, build).

## Not covered

- Automated accessibility rules catch only part of WCAG. No manual screen-reader pass was done.
- Real email delivery, Future AGI cloud, NVIDIA NIM and other hosted model providers: no credentials.
- WebRTC was tested on one machine over loopback, not across networks or through a TURN server.
- No fuzzing, penetration test or multi-worker concurrency test.
