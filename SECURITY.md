# Security

Scope: the `thenewhr` platform in this repository. This is a hackathon project that has had an internal
review and automated scans, not an independent penetration test. Do not use it with real candidate data.

## Reporting

Open a private security advisory on the GitHub repository.

## Controls in place (each has a test)

| Area | Control | Evidence |
| --- | --- | --- |
| Authentication | Argon2id password hashes, HS256 JWT with expiry, per-install secret | `tests/test_core.py` |
| Brute force | 5 failed sign-ins per client and account in 5 minutes, then HTTP 429, for HR and candidates | `tests/test_security.py` |
| Authorisation | HR and candidate roles; every query scoped to the organisation or the candidate | `tests/test_security.py` |
| Consequential actions | Shortlist and selection need an HR user, explicit confirmation and a note; the autopilot stops at both | `tests/test_lifecycle.py`, 120 orchestration benchmark cases |
| Untrusted code | bubblewrap: empty network namespace, hidden host `/etc`, cleared environment, process, CPU, memory, file and output limits; refuses to run without verified isolation | `tests/test_agentic.py`, 36 sandbox security benchmark cases, Docker CI job |
| Untrusted documents | Size and type limits, safe ZIP extraction, injection lines removed by rules and by Future AGI guard scanners | `tests/test_security.py`, 150 privacy benchmark cases |
| Model output | Never trusted: plans validated, answers independently solved, quotes must be verbatim, model-only decisions flagged | `tests/test_agentic.py` |
| Email webhook | Requires a configured secret, constant-time comparison, fails closed | `tests/test_email_providers.py` |
| Secrets | `.env*`, database files and the JWT secret are git-ignored and excluded from the Docker image | `.gitignore`, `.dockerignore` |
| Data erasure | HR can erase a candidate's personal data; the action is audited | `tests/test_security.py` |
| Demo accounts | Seeded only when `THENEWHR_DEMO_MODE=1`, off by default when `THENEWHR_ENV=production` | `tests/test_security.py` |
| SQL injection | SQLAlchemy bound parameters throughout; no string-built SQL | code review, semgrep |
| CSRF | Not applicable to the API: the token is sent in the `Authorization` header, not in a cookie | design |

## Scan results (2026-12-25, `secscan`: gitleaks, semgrep, osv-scanner, trivy, ruff security rules)

- **gitleaks:** 2 findings, both false positives (a variable named `question_answer_key`, and minified
  editor code in `frontend/dist`). No secret is committed.
- **trivy** (Dockerfile, compose): clean at the time of the scan. The compose file was changed afterwards.
- **osv-scanner:** `PyJWT 2.3.0` (critical advisories) upgraded to 2.15.1; `pytest` upgraded to 9.0.3.
  **Still open:** `litellm 1.80.0` (24 advisories) and `pillow`, both pulled in by the Future AGI SDK
  `ai-evaluation 1.1.0`. The first fixed `litellm` needs `openai>=2.20` while the SDK requires
  `openai<2`, so it cannot be upgraded without dropping the SDK. This code never calls `litellm`
  directly; it uses the SDK's local evaluators and guard scanners.
- **semgrep:** warnings only: GitHub Actions pinned by tag rather than commit, two `urlopen` calls with
  fixed hosts, and four inefficient counts.
- **ruff security rules:** about 40 low-severity notes (non-cryptographic randomness for shuffling, broad
  exception handlers, subprocess use in the sandbox). Reviewed, not changed.

## Known weaknesses

- The browser stores the JWT in `localStorage`; a script-injection bug would expose it. There is no
  server-side token revocation, MFA or SSO.
- Login throttling is in process memory; it does not hold across several workers.
- The Docker image needs `seccomp=unconfined`, `apparmor=unconfined` and `systempaths=unconfined` so
  bubblewrap can build the sandbox. That weakens the outer container. For production, run the judge in a
  separate worker or a microVM.
- No rate limiting on endpoints other than sign-in. No dependency scan in CI.
- Erasure anonymises rows rather than deleting them, and does not reach database backups.
