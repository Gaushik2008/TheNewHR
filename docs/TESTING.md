# Testing

## How to run

From the repository root with the virtual environment active and `PYTHONPATH=.` (or after installing the
package requirements):

```bash
python3 -m pytest tests -q            # platform test suite (33 tests)
python3 -m unittest -v                # legacy prototype tests (15 tests)
python3 evaluate_cases.py             # legacy extraction checks (12 cases)

# with the server running on 127.0.0.1:8080:
PYTHONPATH=. python3 scripts/demo_end_to_end.py --base-url http://127.0.0.1:8080

# frontend
cd frontend && npm run typecheck && npm run build
```

pytest uses a temporary SQLite database set in `tests/conftest.py` before importing the app. Each test
drops and recreates tables and reseeds the synthetic demo organisation and HR accounts. The `client`
fixture uses FastAPI's `TestClient`; the `hr` fixture signs in `hr@thenewhr.local`.

## Platform suites

### `tests/test_core.py` (11 tests)
Health and auth; org isolation; document parsing and ZIP safety; privacy redaction; ProofScreen and
SkillVerify; generated aptitude papers matching blueprint and validating; independent solver catching a
wrong answer key; sandbox run/failures; reply classification and validation; template validation;
question generation and verification.

### `tests/test_engine.py` (10 tests)
Aptitude generators and solver; wrong-key detection and correction; duplicate detection; exam session
flow (shuffle, persistence, timer, idempotent submit); grading with negative marking and partial credit;
regrade history; coding evaluation with hidden tests; exam immutability and versions; evaluation
recording (Future AGI local evaluators).

### `tests/test_lifecycle.py` (6 tests)
Full recruitment lifecycle with self-correction fixture and replies; campaign validation, pause/resume,
cancel and multi-campaign isolation; bulk CSV/ZIP and email intake; idempotent acknowledgements;
checkpoint recovery after restart; reply classification categories; template validation.

### `tests/test_security.py` (6 tests)
Role and organisation boundaries; candidate isolation; answer-key and hidden-test leakage; session
tampering and expiry; upload and injection defences; sandbox resource limits.

## Legacy prototype tests

`test_app.py`, `test_safety_regressions.py`, and `evaluate_cases.py` cover the original `app.py`
extraction logic, safety regressions and the 12-case check set. These files are unchanged.

## Frontend

`npm run typecheck` runs `tsc --noEmit`; `npm run build` runs Vite. Manual browser checks are recorded in
`docs/EVALUATION_REPORT.md` section 4, including what was and was not verified visually.

## Latest observed results (2026-12-24)

* `pytest tests -q`: **33 passed, 3 warnings** (11.06 s)
* `python3 -m unittest -v`: **Ran 15 tests, OK** (3.07 s)
* `python3 evaluate_cases.py`: **TheNewHR 12 / 12; keyword baseline 6 / 12**
* `demo_end_to_end.py`: exit 0, campaign completed (see `docs/demo_run_output.txt`)
* `npm run typecheck`: clean; `npm run build`: success
