# Security and privacy

## Controls implemented

* **Authentication:** Argon2id password hashing (`argon2-cffi`); HS256 JWT bearer tokens signed with
  `THENEWHR_JWT_SECRET` (or a random per-install secret stored in `.thenewhr_secret`, which is
  git-ignored). Token lifetime default 12 hours. Candidate tokens use the same signing but carry the
  `candidate` role and a specific `candidate_id`.
* **Authorisation:** `require_hr` and `require_candidate` dependencies. Every HR query is scoped by the
  principal's `org_id`. A candidate can only reach their own applications, sessions and discussion
  groups; cross-candidate access returns 404. Candidate tokens are rejected on HR routes (403) and HR
  tokens on portal routes.
* **Human oversight:** no automated shortlist, rejection, ranking or hiring. Final selection requires an
  explicit confirmation flag and a written note; openings are enforced. Outcome messages are sent only
  on authorized finalize.
* **Audit trail:** `audit_events` records actor type/id, action, entity and JSON detail for consequential
  actions (reviews, invitations, paper generation, finalization, coding submissions, etc.).
* **Data minimisation in analysis:** `privacy.py` builds a separate analysis copy of the résumé with
  name/identity lines, contact details, institution/education-only lines and instruction-like
  prompt-injection lines removed. The original document is kept for review citations. The model/agents
  analyze the copy.
* **Untrusted input handling:** résumés are treated as data, not instructions. Injection lines are
  stripped from the analysis copy. Citations are verbatim lines from the source copy, verified with
  Future AGI `equals` and an exact comparison; a fabricated citation fails validation.
* **Uploads:** PDF, DOCX and TXT only; size limit (`THENEWHR_MAX_UPLOAD_BYTES`, default 5 MB); text length
  limit; page limits; ZIP archives reject path traversal and oversized entries; CSV bulk intake reports
  bad rows without crashing.
* **Answer confidentiality:** candidate-facing APIs never include answer keys, explanations, hidden test
  inputs or hidden expected outputs. Papers are immutable after publishing; edits create new versions
  with history.
* **Exams:** server-authoritative deadline; expired sessions auto-submit; submission is idempotent;
  shuffling of questions and options per candidate; session tokens stored hashed; accommodation minutes
  added explicitly.
* **Integrity events:** recorded for human review only. No automatic disqualification exists.
* **Coding sandbox:** separate process per run, no shell, fixed argv, temporary working directory,
  CPU/address-space/file-size/wall-clock limits, output caps, interpreter isolation flags
  (`python3 -I`), Node heap cap. Network namespace isolation is attempted with `unshare -n`; if not
  permitted, the result states `network_isolated: false` and a note. Candidate code never sees hidden
  tests during custom runs.
* **E-mail and webhook safety:** idempotent outbox keys prevent duplicate acknowledgements, invitations
  and outcomes. Duplicate reply events return `duplicate: true`. Thread association does not rely on
  subject alone.
* **Secrets:** `.env*`, `.thenewhr_secret`, SQLite files, `node_modules` are git-ignored. API keys are read
  from environment variables only. No credentials are committed.

## Known limitations / threat model gaps

* **Single-tenant demonstration:** the demo organisation is seeded automatically. There is no self-service
  organisation signup, password reset, MFA, SSO or user administration UI. Change default passwords
  before any shared deployment.
* **Token storage:** the SPA keeps the bearer token in `localStorage`. For production, prefer HttpOnly
  cookies with CSRF protection. Token revocation (logout server-side) is not implemented; tokens expire
  by time only.
* **Rate limiting and brute-force protection:** no request throttling or login lockout middleware is
  implemented. Put the service behind a reverse proxy with rate limits in production.
* **Transport security:** TLS is not configured; run behind a TLS-terminating proxy. Secure cookies are
  not relevant to bearer tokens, but CORS is not opened beyond same-origin static serving.
* **Coding sandbox:** process-level isolation is not a hard security boundary for hostile code. Without
  network namespace isolation, candidate code could attempt network access. For production, run the
  sandbox in a separate container/VM with `--network none` and a read-only root filesystem. Do not run
  untrusted code in the same container as the database.
* **SMTP and GitHub:** real SMTP delivery and live GitHub retrieval were not exercised here. SMTP uses
  SMTP_SSL on port 465 by default.
* **Retention and erasure:** `THENEWHR_RETENTION_DAYS` exists in settings and the privacy module has a
  retention helper, but there is no complete legal erasure/export workflow or background scheduler in
  this build. Deletion of a candidate's data is not exposed in the UI.
* **No formal appointment of a DPO, DPIA, or legal basis management.** Use synthetic data only in this
  demonstration; do not process real applicant data without a proper legal and security review.
* **Audit log integrity:** audit events are database rows without tamper-evident chaining or external
  anchoring.
* **Prompt injection:** stripping instruction-like lines is heuristic. The deterministic engine does not
  follow résumé instructions, and no external LLM is configured, but a future LLM-backed mode would need
  stricter sandboxing and output validation.
* **Group discussion:** no voice/video, no recording. Transcripts contain whatever participants type;
  summaries are factual counts and lists, with no emotion or personality inference.
