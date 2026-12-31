# Judge Q&A

**Can a recruiter see why the agent made each call?**
Yes. Each requirement shows a status and the résumé line it rests on. Each agent run lists its tasks,
tool calls, evaluations and retries (Agent Operations page).

**How do you keep it fair: no screening on age, gender, college name or photos?**
Those lines are removed before any analysis, and no agent can shortlist or reject. Measured: 50
identity-swapped résumé pairs gave identical results. Limits are in `docs/FAIRNESS_REPORT.md`.

**What does the agent do on its own, and what needs a human?**
On its own: parse applications, investigate evidence, generate and verify papers, invite shortlisted
candidates, schedule discussion groups, grade objective answers, run code tests, compile reports, draft
and send routine mail, read replies and notify HR. A human: shortlist, final selection, anything unclear.

**Is this a real agent or a scripted pipeline?**
Both, deliberately. A model chooses the plan from a typed tool catalog, proposes topics and drafts, and
reads free-text replies; deterministic code validates every output, does all arithmetic and grading, and
enforces authorisation. With no model configured the same workflow runs on the deterministic engine and
says so. It has been measured live with the local `qwen3.5:4b` model and with NVIDIA-hosted Nemotron 3.5
Super 120B / Lightning 30B; the public demo defaults to deterministic so it works with no key or spend.

**How does it catch its own mistakes?**
An independent solver re-derives answer keys; a critic loop rejects and corrects bad papers (bounded to
two corrections); citations must match the source verbatim; rejected model answers are retried once with
the reason, then replaced by a labelled fallback.

**What stops candidate code from harming the server?**
bubblewrap with no network, no host `/etc`, a cleared environment and limits on processes, CPU, memory,
files and output. If isolation cannot be verified the judge refuses to run code. 36 escape and exhaustion
cases pass, on the host and inside the Docker image.

**How is Future AGI used?**
Evaluate: local `fi.evals` checks gate the question workflow, citations and reply evidence. Guard: the
SDK's local scanners screen résumé lines and inbound email. Observe: cloud export is **verified with real
keys** — 230 demonstration events were accepted on 2026-12-26 and the seven-span verification was re-run
successfully on 2026-12-31 (run `verify-1798706367`, 7/7 spans accepted). Dashboard filtering is by
`thenewhr.run_id` / campaign id; see `docs/FUTURE_AGI_INTEGRATION.md` for current dashboard limitations.

**Can one judge see another judge's data in the public demo?**
No. Each `/api/auth/demo-login` creates a separate synthetic organisation, and every query is scoped by
`org_id`. A second visitor's token gets 404 on the first visitor's campaigns, applications, communications
and traces. A returning browser resumes its own workspace via an httpOnly cookie or `X-Demo-Token`;
`/api/demo/reset` resets only the caller's organisation. Cross-tenant regression tests and a 21-check
real-HTTP smoke cover this. Workspaces expire and are hard-purged.

**What stops one visitor from flooding the demo or the model bill?**
Durable atomic counters in PostgreSQL (not restart-sensitive memory): per-IP and per-account request
rates, a per-address workspace-creation throttle, global and per-tenant daily model-call and token
budgets, a concurrency lease, and assessment/upload/active-campaign quotas. An administrator kill switch
stops hosted inference immediately while deterministic rules keep the product working.

**What is not real yet?**
No public URL has been deployed by the maintainer yet (the Render+Neon blueprint and VM tooling are ready),
no real email is sent in the demo, no recruiter pilot or user testing, benchmarks are synthetic/blind rather
than hiring outcomes, and the UI has had an accessibility pass but no formal usability study.


## Added for the final pass (2026-12-26)

**How do you know it does not hallucinate?** Not by trusting the model. Quotes are copied from the source by
position and checked verbatim; marks are computed by rules; plans are validated; and we measured on blind sets:
0 invented quotes in every run.

**What went wrong in testing?** Four blind reply sets in a row found conditional replies read as firm decisions,
and one showed that a reply could set "offer accepted" by itself. We stopped adding patterns and changed the
design: rules never confirm a decision alone, and only HR records an offer response after reading the message.

**Which targets did you miss?** Reply accuracy (91.7% against 98%) and plan compliance (95% against 100%). Both
misses are abstentions or questions to HR, not wrong actions. Written-answer scoring met its target (95.5%).

**Why two models?** The verifier never sees the first answer. Agreement is required for credit and for marking a
reading as confirmed; disagreement goes to a person. Agreement is still not treated as the candidate's word.

**What does it cost to run?** A plan takes about 1 second and 45 to 400 output tokens; a reply about 5 seconds;
a written answer about 2 seconds a call. Planning uses 97.9% fewer output tokens than our first version.

**Is candidate data sent to the model provider?** Only minimised text: names replaced, identifiers removed,
sensitive disclosures never sent, résumés never sent. Every hosted call site has a test for it.

**Is it production-ready?** For a synthetic hackathon demonstration, the managed and VM profiles are
deployment-ready and verified in CI and locally (including PostgreSQL, isolation, concurrency and cloud
tracing). For real candidates, no: there is no public deployment yet, no recruiter pilot, no off-server
backups/alerting, and a real deployment needs its own domain, keys, data-protection review and the VM profile
for live code execution. Future AGI cloud tracing **is** now verified.
