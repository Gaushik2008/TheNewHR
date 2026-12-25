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
says so. Verified live only with a small local model (`qwen3.5:4b`).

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
SDK's local scanners screen résumé lines and inbound email. Observe: wired but never run against the
cloud because no keys were available.

**What is not real yet?**
No public deployment, no real email sent, no cloud tracing, no user testing, one small model tested,
benchmarks are synthetic, and the UI has had an accessibility pass but not a visual redesign.
