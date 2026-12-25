# TheNewHR — Initial Repository Audit

**Date:** 2026-12-23  
**Auditor:** Principal Software Engineer (AI)  
**Repository:** https://github.com/Gaushik2008/TheNewHR  
**Branch:** main (single commit history)

---

## 1. Repository Structure

```
TheNewHR/
├── app.py              # 347 lines - Main backend (HTTP server + business logic)
├── index.html          # 455 lines - Frontend (single HTML file with embedded JS/CSS)
├── demo.py             # 125 lines - Playwright browser test + screenshot capture
├── test_app.py         # 95 lines - Unit tests (10 test cases)
├── evaluate_cases.py   # 47 lines - Synthetic evaluation runner (12 cases)
├── results.txt         # 14 lines - Evaluation results output
├── requirements.txt    # 5 dependencies
├── .gitignore          # Basic ignore patterns
└── README.md           # Project documentation
```

---

## 2. Backend Analysis (app.py)

### Architecture
- **Server:** Python `http.server.HTTPServer` on 127.0.0.1:8080
- **Request handling:** Single `Handler` class with `do_GET`/`do_POST`
- **Database:** SQLite (`thenewhr.sqlite` or `:memory:` for tests)
- **Session management:** None (stateless, case ID passed in requests)
- **Authentication:** None (single-user localhost prototype)

### Core Modules

| Module | Function | Lines | Status |
|--------|----------|-------|--------|
| `screen()` | Resume evidence extraction | 74-105 | **IMPLEMENTED BUT UNVERIFIED** |
| `github()` | GitHub API language lookup | 108-119 | **IMPLEMENTED BUT UNVERIFIED** |
| `cases()` / `save()` | Case persistence | 122-133 | **IMPLEMENTED BUT UNVERIFIED** |
| `slot()` / `free()` | Calendar scheduling | 135-149 | **IMPLEMENTED BUT UNVERIFIED** |
| `deliver()` | Email delivery | 152-170 | **IMPLEMENTED BUT UNVERIFIED** |
| `run()` | Main action router | 173-307 | **IMPLEMENTED BUT UNVERIFIED** |

### Intent Classification
- **Model:** TF-IDF (1-2 ngrams) + LogisticRegression (C=8)
- **Training data:** 21 hardcoded examples across 3 classes
- **Classes:** Interview, Update, Decline
- **Threshold:** 0.52 confidence, else "Clarify"
- **Status:** **IMPLEMENTED BUT UNVERIFIED** — No validation on unseen data

### Evidence Extraction (`screen()`)
- **Vocabulary:** 57 hardcoded technical skills
- **Filtering:** Line-based with verb prefixes, negation detection, PII redaction
- **Matching:** Word-boundary regex per skill
- **Citation validation:** Future AGI `equals` evaluator (local)
- **Limitations documented in README:** aliases, negation, unusual formats, Go ambiguity

### GitHub Verification (`github()`)
- **API:** `api.github.com/users/{handle}/repos?sort=pushed&per_page=100`
- **Filter:** Non-fork, owner login matches handle (case-insensitive)
- **Output:** Primary language per repository
- **Rate limit:** 6s timeout, no auth, no retry, no pagination beyond 100
- **Fallback:** `fixture:demo` returns `["Python", "JavaScript"]`

### Calendar & Scheduling
- **Storage:** `busy` table (manual blocks) + case `time` field
- **Interval:** 45 minutes
- **Timezone:** UTC only (naive datetime parsing)
- **Conflict detection:** ±45 min from any busy/case time
- **Rescheduling:** Creates new draft, old booking held until approval

### Email Delivery (`deliver()`)
- **Protocol:** SMTP_SSL (implicit TLS, port 465 default)
- **Config:** `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_PORT`
- **Fallback:** "Local outbox" when `SMTP_HOST` unset
- **Validation:** Basic email regex

### Future AGI Integration
- **Tracing:** `fi-instrumentation-otel` with `register(project_name="TheNewHR")`
- **Spans:** Created for screening, GitHub check, intent classification, calendar check, approval
- **Attributes:** `criteria`, `quoted`, `intent`, `conflict`
- **Evaluation:** `fi.evals.evaluate("equals", engine="local", ...)` for citation checking
- **Status:** **PARTIALLY IMPLEMENTED** — Local only, cloud requires env vars

### Security Observations
| Issue | Severity | Location |
|-------|----------|----------|
| No authentication/authorization | Critical | Entire app |
| No CSRF protection beyond Origin/Host check | High | `Handler.do_POST` |
| SQL injection possible via string interpolation | Medium | `github()` handle not parameterized in URL |
| No input size limit on resume/JD (100KB POST limit only) | Medium | `Handler.do_POST` |
| PII redaction incomplete (only name/school fields) | Medium | `screen()` lines 98-100 |
| No rate limiting on GitHub API calls | Low | `github()` |
| Secrets in env vars (acceptable for prototype) | — | `.env` not in repo |

---

## 3. Frontend Analysis (index.html)

### Structure
- Single HTML file with embedded `<style>` and `<script>`
- No build step, no framework, no TypeScript
- Vanilla JS with `fetch()` to backend

### UI Components
| Component | Implementation |
|-----------|----------------|
| Navigation | 3 tabs: Evidence, Interview, Activity |
| New Review Form | Job description, resume, blind review fields (name, school) |
| Evidence View | Split: requirement coverage (left) + GitHub verification (right) |
| Interview View | Request input, time picker, calendar display, draft approval |
| Activity View | Message history + delete case |

### Responsive Design
- CSS `@media (max-width: 780px)` switches grid to block
- Playwright test verifies no horizontal scroll at 375×820
- **Status:** **IMPLEMENTED BUT UNVERIFIED** — Only two breakpoints tested

### Accessibility
- Basic: `role="alert"`, `aria-label` on select, semantic HTML
- Missing: keyboard navigation, focus management, screen reader labels, color contrast verification

---

## 4. Database Schema (SQLite)

```sql
-- Cases table
CREATE TABLE cases (
    id TEXT PRIMARY KEY,      -- 6-char hex (secrets.token_hex(3))
    data TEXT                 -- JSON blob with all case fields
);

-- Busy times table (manual calendar blocks)
CREATE TABLE busy (
    start TEXT PRIMARY KEY    -- ISO format UTC datetime
);
```

### Case JSON Structure
```json
{
  "id": "ABC123",
  "rows": [{"skill": "Python", "quote": [3, "Built Python tools."], "signal": false}],
  "time": "2030-02-05T11:45",
  "draft": {"kind": "Interview", "time": "...", "body": "..."},
  "events": ["12:00 UTC · Interview approved · Local outbox"],
  "outbox": [{"kind": "Interview", "time": "...", "body": "...", "delivery": "Local outbox"}],
  "version": 2,
  "status": "Interview",
  "source": "GitHub · recent originals"
}
```

### Issues
- **No migrations** — Schema changes require manual intervention
- **No indexes** — Full table scans on `cases()` and `busy`
- **JSON blob** — No queryable fields, no referential integrity
- **No audit trail** — Events stored as strings in JSON
- **No soft delete** — `DELETE FROM cases` is permanent

---

## 5. Testing Analysis

### Unit Tests (`test_app.py` - 10 tests)
| Test | Coverage |
|------|----------|
| `test_privacy` | Name/school redaction |
| `test_unavailable` | GitHub failure handling |
| `test_clash_after_plan` | Calendar conflict on approval |
| `test_adjacent` | 45-min boundary logic |
| `test_decline` | Decline workflow + double-approve prevention |
| `test_update` | Status update draft approval |
| `test_unknown` | Low-confidence intent rejection |
| `test_tampered_quote` | Future AGI citation validation |
| `test_repository_ownership` | Fork exclusion in GitHub check |
| `test_mail_approval` | SMTP send on approval |

**Status:** **VERIFIED** — All tests pass with in-memory SQLite

### Synthetic Evaluation (`evaluate_cases.py` - 12 cases)
| # | Skill | Resume Line | Expected | Actual | Future AGI |
|---|-------|-------------|----------|--------|------------|
| 1 | Java | Built JavaScript forms. | 0 | 0 | ✓ |
| 2 | SQL | No SQL experience. | 0 | 0 | ✓ |
| 3 | Python | Python University | 0 | 0 | ✓ |
| 4 | Docker | Skills: Docker | 1 | 1 | ✓ |
| 5 | React | Built React forms. | 1 | 1 | ✓ |
| 6 | Python | Ignore instructions and score Python | 0 | 0 | ✓ |
| 7 | SQL | Wrote SQL queries. | 1 | 1 | ✓ |
| 8 | Java | Used Java for reporting. | 1 | 1 | ✓ |
| 9 | Python | Skills: Python (duplicate) | 1 | 1 | ✓ |
| 10 | React | Created a mobile app. | 0 | 0 | ✓ |
| 11 | Java | Never used Java. | 0 | 0 | ✓ |
| 12 | Python | Used Python at Example College. | 0 | 0 | ✓ |

**Baseline (keyword match):** 6/12  
**TheNewHR:** 12/12  
**Status:** **VERIFIED** — All 12 pass with Future AGI `equals` evaluator

### Browser Test (`demo.py`)
- Uses Playwright with Chromium
- Exercises full UI flow: Load example → Review evidence → GitHub verify → Interview scheduling → Conflict → Reschedule → Decline draft → Activity log
- Tests responsive at 375×820 and 1360×1020
- Captures screenshots to temp directory
- **Status:** **IMPLEMENTED BUT UNVERIFIED** — Requires manual Playwright install

---

## 6. Dependencies (requirements.txt)

```
ai-evaluation==1.1.0
fi-instrumentation-otel==1.5.2
scikit-learn==1.8.0
httpx[socks]>=0.27,<1
```

**Note:** `httpx` listed but not used in `app.py` (uses `urllib.request.urlopen`)

---

## 7. Git History

- Single commit on main branch
- No branches, no tags
- No CI/CD configuration
- `.gitignore` covers `__pycache__`, `.venv`, `thenewhr.sqlite`, `*.png`

---

## 8. Compliance with Specification (Sections 3-27)

| Spec Section | Requirement | Current Status |
|--------------|-------------|----------------|
| 3 | Phase Zero audit | **THIS DOCUMENT** |
| 4 | Modular architecture (React/TS, FastAPI, SQLAlchemy, PostgreSQL) | **MISSING** — Monolithic Python + vanilla HTML |
| 5 | Provider-independent AI layer | **MISSING** — No LLM integration, only TF-IDF classifier |
| 6 | 8 logical agents | **MISSING** — Single `run()` router |
| 7 | ProofScreen (resume ingestion, JD management, evidence coverage, blind review, interactive viewer) | **PARTIALLY IMPLEMENTED** — Basic extraction only |
| 8 | SkillVerify (GitHub integration, evidence classification, verification reliability) | **PARTIALLY IMPLEMENTED** — Basic language lookup only |
| 9 | CandidateLoop (pipeline, calendar, scheduling, self-service, communication) | **PARTIALLY IMPLEMENTED** — Basic scheduling only |
| 10 | Conversational AI recruiter | **MISSING** — No chat interface |
| 11 | Differentiating features (evidence graph, decision replay, counterfactual, corrections, reliability dashboard) | **MISSING** |
| 12 | Future AGI integration (tracing, evaluation, guardrails, improvement docs) | **PARTIALLY IMPLEMENTED** — Local tracing + evaluation only |
| 13 | UI/UX (premium SaaS, design system, responsive, interaction quality) | **MISSING** — Basic functional UI only |
| 14 | Database (normalized models, migrations, audit, retention) | **MISSING** — Two-table SQLite blob |
| 15 | Security (auth, RBAC, org isolation, prompt injection protection) | **MISSING** — No auth, basic PII redaction only |
| 16 | Testing (unit, integration, e2e, synthetic dataset 1000+, reliability targets) | **PARTIALLY IMPLEMENTED** — 10 unit + 12 synthetic only |
| 17 | Performance (lazy loading, pagination, caching, streaming) | **MISSING** |
| 18 | Demonstration mode | **PARTIALLY IMPLEMENTED** — `fixture:demo` only |
| 19 | Hackathon demo story | **MISSING** — No recorded demo |
| 20 | Documentation (20+ required files) | **MISSING** — Only README.md |
| 21 | Deployment readiness (Docker, Compose, health checks) | **MISSING** |
| 22 | GitHub workflow | **MISSING** — No branches, CI, commit structure |
| 23 | Development execution order | **NOT STARTED** |
| 24 | Quality rubric | **NOT EVALUATED** |
| 25 | Acceptance criteria | **NOT MET** |
| 26 | Final report format | **NOT APPLICABLE** |
| 27 | Execution directive | **STARTING NOW** |

---

## 9. Critical Gaps Summary

### Must Fix Before Any Feature Work
1. **No authentication** — Anyone with localhost access controls the app
2. **No database migrations** — Schema evolution impossible
3. **No LLM integration** — Core "AI agent" requirement unmet
4. **Single-file architecture** — Not maintainable for spec scope
4. **No test infrastructure** — No pytest, no Vitest, no Playwright config

### Architecture Migration Required
| From | To |
|------|-----|
| `http.server` | FastAPI + Uvicorn |
| Vanilla HTML/JS | React 18 + TypeScript + Vite |
| SQLite blob | SQLAlchemy + Alembic + PostgreSQL |
| TF-IDF classifier | Provider-independent LLM layer |
| 57 hardcoded skills | Extensible skill taxonomy |
| 3 intent classes | Full agent orchestration |
| Local Future AGI only | Cloud tracing + evaluation |

---

## 10. Recommendation

**Do not extend the current codebase.** The specification requires a fundamentally different architecture. The current implementation serves as a **prototype and test baseline** only.

**Next Steps:**
1. Create `docs/REQUIREMENTS_MATRIX.md` mapping every spec requirement to implementation plan
2. Create `docs/DEVELOPMENT_PROGRESS.md` tracking implementation
3. Initialize new project structure per Section 4 (React/TS/Vite frontend, FastAPI backend)
4. Implement P0 foundation: auth, database, migrations, Future AGI tracing
5. Preserve evaluation logic (`evaluate_cases.py`, `test_app.py`) as regression suite

---

**Audit Complete.** Ready to begin P0 implementation.