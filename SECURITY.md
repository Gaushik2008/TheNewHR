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

## Added in the third pass

| Area | Control | Evidence |
| --- | --- | --- |
| Untrusted code | Runs only in the judge worker: shared-token jobs, no database URL or application secret, internal network with no route to the database or the internet. The application container keeps default container security and refuses to run code if the worker is unreachable | `tests/test_judge_worker.py`, Compose CI job |
| Sessions | Sign-out revokes the token on the server; "sign out everywhere" and candidate erasure invalidate earlier tokens | `tests/test_security.py` |
| MFA | Optional TOTP for HR users; a wrong code counts towards the sign-in throttle | `tests/test_security.py` (RFC 6238 vector) |
| Production configuration | Refuses to start with demo mode, default or short secrets, SQLite, or no judge worker | `tests/test_security.py` |
| Retention | Résumé text older than `THENEWHR_RETENTION_DAYS` is blanked at every start and on demand | `tests/test_security.py` |
| Dependency and container scans | `pip-audit` against a documented exception list, trivy on the Docker configuration, `npm audit`, in CI | `.github/workflows/ci.yml`, `security/` |

## Added in the final pass (2026-12-26)

| Control | Where |
| --- | --- |
| Offer responses are recorded only by HR: reading a reply changes no status; an audited, HR-only endpoint records acceptance or decline for a candidate with an authorised selection | `orchestration.confirm_offer_response`, `tests/test_lifecycle.py` |
| Word rules never confirm an acceptance, decline or withdrawal alone; two models asked separately must read the same decision, otherwise it is unclear or unconfirmed | `comms.classify_reply`, `tests/test_agentic.py` |
| Data minimisation before hosted inference (names as stand-ins, identifiers and addresses removed, sensitive disclosures never sent), tested at every hosted call site | `privacy.redact_for_hosted_model`, `llm.chat`, `tests/test_agentic.py` |
| Written answers addressed to the marker are flagged; keyword matches need two models to count | `rubric.py`, `tests/test_rubric.py` |
| Frozen datasets: checksums verified in tests; benchmark runs cannot overwrite them | `benchmarks/datasets/SHA256SUMS` |

### Engineering freeze safeguards (2026-12-26)

- Recording an offer response requires HR to state that the candidate's original message was read; the request is
  refused otherwise, and the statement is in the audit entry (`tests/test_lifecycle.py`).
- Written-answer marks, including any credit a model supported, count only after a person confirms them; a flagged
  answer cannot be confirmed without the reviewer entering marks (`tests/test_rubric.py`).
- In production the Future AGI SDK evaluators are off by default, so LiteLLM is not imported into the process;
  `THENEWHR_FI_LOCAL_EVALS=1` turns them on (`tests/test_core.py`).
- If text still contains an e-mail address, phone number, long number or identity number after redaction, it is
  not sent to a hosted model (`privacy.residual_identifiers`, `tests/test_core.py`).

## Open vulnerabilities (2026-12-25, Python 3.11)

**litellm 1.80.0 — 24 advisories** (PYSEC-2026-388, -390, -2597 to -2600, -3476 to -3479, -3861, -4066,
-4067, -4069 to -4076; GHSA-69x8-hrgq-fjj8, GHSA-g5ff-637f-6q2m, GHSA-hhww-mrg2-969h).
- *Why it is present:* required by the Future AGI SDK `ai-evaluation 1.1.0`, the latest release.
- *Why it is not upgraded:* fixed releases (1.95.1, 1.96.2) need `openai>=2.20`; the SDK pins `openai<2`.
  Forcing the upgrade breaks the SDK's declared dependencies.
- *What was tried:* with the SDK installed without `litellm`, the Guard scanners and the tracing package
  work, but `fi.evals.evaluate()` raises `ModuleNotFoundError`. So `litellm` cannot be removed while
  Future AGI evaluations are used.
- *Exposure:* the package is imported in-process when an evaluation runs. This code never calls
  `litellm` itself, never runs its proxy server, and passes it no candidate text: the evaluators used are
  the SDK's local `equals`, `contains` and `is_json`. The individual advisories were not reviewed one by
  one, so "not reachable" is not claimed.
- *Mitigation available:* if the SDK cannot be imported, `thenewhr/evaluation.py` falls back to its own
  deterministic evaluators, so a deployment that must not ship `litellm` can omit `ai-evaluation` and
  keep Guard and tracing. The hackathon's Future AGI evaluation requirement is then met only by Guard.
- *Re-checked 2026-12-25 (release candidate):* `ai-evaluation 1.1.0` is still the latest SDK release.
  pip's resolver was asked for any `litellm` newer than 1.80.0 together with the SDK and found none
  (every release up to 1.115.1 conflicts with the SDK's `openai<2` pin). 21 of the 24 advisories name the
  LiteLLM **proxy server** (its management, SSO, MCP, health and prompt endpoints). This application
  never starts that server: `tests/test_core.py` runs the application's evaluation paths in a fresh
  process and fails if `litellm.proxy.proxy_server`, its management endpoints, its auth layer or its
  MCP server are loaded.
- *The three advisories that do not name the proxy server, reviewed 2026-12-26 against the installed files:*
  - PYSEC-2026-390 (OIDC userinfo cache key): only with `enable_jwt_auth`, a proxy setting; the code is in
    `litellm/proxy/auth/`, which is never loaded here.
  - PYSEC-2026-3477 (path traversal in uploaded skill archives): reached through the proxy's `/v1/skills`
    route; litellm 1.80.0 as installed contains no skills module.
  - PYSEC-2026-4074 (`enterprise/enterprise_hooks/banned_keywords.py`): a proxy pre-call hook from the
    enterprise package, which is not installed.
  So all 24 concern code that is absent or never imported. The test above now also fails if the proxy
  hooks, the enterprise package or a skills module is loaded. This is a statement about this installation,
  not a fix: the advisories stay listed by the CI scan.
- *Isolation switch (2026-12-26):* `THENEWHR_FI_LOCAL_EVALS=0` stops the application from importing
  `fi.evals.evaluate`, so LiteLLM is never loaded into the process; the same equals, contains and JSON
  checks run on the built-in evaluators and the Guard scanners keep working (`tests/test_core.py` checks
  that no `litellm` module is loaded). The default stays on because the hackathon asks for Future AGI
  evaluations. Running the SDK in a separate container with no credentials or network is still not done.
- *Remaining risk:* a vulnerable library is loaded in the application process when an evaluation runs.
  Re-check when a new SDK release appears; the CI scan lists it on every run.

**pillow — resolved by removal (2026-12-25).** Pillow was installed only because `pdfplumber` requires it
for rendering pages as images, which this application never does. PDF text is now read with
`pdfminer.six` directly (the library `pdfplumber` itself uses for text), so `pdfplumber`, `pillow` and
`pypdfium2` are no longer installed and CVE-2026-137940 no longer applies. On a generated two-page PDF the
extracted text is identical to the previous output. A two-column page is read column by column
(`tests/test_core.py`, generated PDF); real résumés with tables or text boxes were not compared.

Python 3.11 is the supported version (Docker image, CI, local virtual environment). On Python 3.10 the
fixed `filelock` release is not installable.

## Scan results (2026-12-26, `secscan`: gitleaks, semgrep, osv-scanner, trivy, ruff security rules)

- **gitleaks:** 3 findings. One is the NVIDIA key in the local `.env`, which is git-ignored and was never
  committed (`git ls-files` does not list it). Two are false positives (a variable named
  `question_answer_key`, minified editor code in `frontend/dist`).
- **trivy:** the project's `Dockerfile` is clean. One low finding (no HEALTHCHECK) is in a Dockerfile that
  ships inside the Future AGI SDK package in the virtual environment, not in this repository.
- **osv-scanner:** `litellm 1.80.0`, 24 advisories (3 critical, 9 high, 10 medium, 2 low), reviewed above.
  Nothing else.
- **semgrep:** GitHub Actions were referenced by tag; they are now pinned to commit hashes. One error-level
  note, "curl piped to a shell", is a CI step that pipes the local health endpoint's JSON into a fixed
  inline Python assertion: nothing downloaded is executed. Two `urlopen` calls use fixed hosts
  (`api.github.com`). Four inefficient counts. Left as they are.
- **ruff security rules:** about 55 low-severity notes (non-cryptographic randomness for shuffling, broad
  exception handlers, subprocess use in the sandbox and tests, test credentials). Reviewed, not changed.

## Production deployment review (2026-12-27)

Reviewed for a public server; details of the stack are in `docs/DEPLOYMENT.md`.

| Area | State |
| --- | --- |
| Public surface | Caddy only (80, 443). PostgreSQL, the judge and the app port are not published. API browser not reachable; health details only for signed-in HR. |
| Transport and headers | HTTPS with automatic renewal, HTTP redirect, HSTS, CSP, `nosniff`, frame denial, permissions policy. Browser suites pass with the CSP on. |
| Sessions and CSRF | API authorisation uses Bearer tokens in a header (not cookies), so cross-site requests carry no API credentials; no CORS is enabled. Tokens are revocable and expire (2 hours in the public demonstration). The separate httpOnly `thenewhr_demo` cookie only resumes an anonymous synthetic workspace and is **not** an authorisation credential — the Bearer token is still required. |
| Passwords | Argon2. The public demonstration has no usable password at all (each workspace recruiter gets a random unknown password; entry is `/api/auth/demo-login`). |
| Access control | Every tenant table carries `org_id` and HR queries are scoped by the principal's organisation; cross-organisation and cross-candidate access return 404 (`tests/test_security.py`, `tests/test_demo_isolation.py`). Each public-demo judge receives a separate isolated organisation; visitors get the recruiter role and administrator/destructive routes are closed server-side. |
| Injection | SQLAlchemy bound parameters throughout; React escapes output and the CSP forbids inline script. |
| Uploads and paths | Size limits at the proxy and in the app; documents are parsed to text and not stored as files; ZIP extraction is guarded (`safe_extract_zip`). |
| Outbound requests | Fixed hosts only: NVIDIA, Future AGI, GitHub's API, the configured mail provider. No URL comes from a user. |
| Rate limits and quotas | **Durable atomic counters in PostgreSQL** (`thenewhr/usage.py`): per-address and per-account request rates, sign-in failure throttling (five-minute buckets), global and per-tenant daily hosted-model call/token budgets, a durable concurrency lease, and assessment/upload/active-campaign/workspace-creation quotas. Restarts, multiple workers and fresh tokens do not reset them. NVIDIA per-minute pacing stays in-process (single API key). Client addresses are trusted only from Caddy's network. |
| Hiring decisions | Unchanged: every consequential step needs a recorded human decision. |
| Sandbox | Judge container only: no secrets, no route to the database or internet, CPU, memory and process limits, bubblewrap per run. The app never runs code itself in production. Checked by the smoke test on every deploy. |
| Logging | One JSON line per request: method, path, status, time. No query string, body, token or personal data. |
| Secrets | `.env.production` is git-ignored and mode 600; the frontend bundle contains no key (checked). |
| LiteLLM | Not installed in the runtime image, so its 24 advisories do not apply to the deployed service. They still apply to a development install. |

Scanners on 2026-12-27 (`secscan`): gitleaks found the three keys in the local git-ignored `.env` and the
same two false positives as before; semgrep flagged two CI steps that pipe `curl` from `localhost` into
`python3 -c` to parse JSON (not a remote install script); trivy found nothing in `Dockerfile`; osv-scanner
listed the same LiteLLM advisories; nothing new of substance.

Open risks, none of which blocks a synthetic-data demonstration:

- ~~Request/model counters reset on restart~~ **Fixed 2026-12-31:** request, session, login-failure, budget and
  quota counters are durable database rows updated with atomic upserts; concurrency is covered by thread tests.
  The in-process NVIDIA per-minute pacer and the single-worker assumption remain (the shipped profiles run one
  Uvicorn worker; multi-worker deployments should put the edge limit in Caddy/Redis).
- ~~Visitors share one dataset~~ **Fixed 2026-12-31:** every public-demo judge gets an isolated synthetic
  organisation. Residual risk: a judge can still act freely *inside their own* workspace and consume shared
  hosted-model budget; the durable quotas and kill switch bound that. Workspace data is purged after TTL.
- The judge container runs with seccomp and AppArmor unconfined so that bubblewrap can create namespaces;
  the per-run sandbox and the network isolation are the boundary. A kernel namespace escape would reach a
  container that holds no secrets and has no network.
- No web application firewall, no external alerting, no off-server backups until the operator sets them up.
- A real deployment with real candidates additionally needs real email credentials, a data-protection
  review and its own server: do not reuse the demonstration server.

## Known weaknesses found in the final pass

- Reply reading is 91.7% accurate on the last blind set and sends 43% of replies to a person. It is an aid for
  sorting an inbox, not a record of what a candidate decided.
- Detection of messages addressed to the marker, of sensitive disclosures and of names is by word lists and
  patterns. Each misses forms it has not seen; the two-model checks and human confirmation are the backstop.
- The HR notification still shows a suggested category; a hurried reader could record it without reading the
  message. The message is shown on the same card.

## Known weaknesses

- The browser stores the JWT in `localStorage`; a script-injection bug would expose it. There is no
  refresh-token rotation or SSO. The MFA secret is stored unencrypted in the database.
- Login throttling is now durable minute buckets in the database; the edge per-IP request limit is also
  durable. The NVIDIA API-key pacer remains process-local and is only relevant with a hosted key.
- The judge worker container needs `seccomp=unconfined`, `apparmor=unconfined` and
  `systempaths=unconfined` so bubblewrap can build the sandbox. It holds no secrets and has no route out,
  but a microVM would be a stronger boundary.
- Rate limiting covers the API edge, authenticated sessions, sign-in, model budgets and resource quotas;
  it is not a substitute for a WAF or provider-side quotas.
- Erasure anonymises rows rather than deleting them, and does not reach database backups. Expired demo
  workspaces, by contrast, are hard-deleted across the tenant table graph (`demo_workspace.delete_org_tree`).
