# Privacy

No legal compliance is claimed. This describes what the code does.

- **Data minimisation.** A sanitised copy of each résumé is what the agents analyse. Lines with names,
  age, gender, religion, marital status, nationality, address, pronouns, photos and institution names are
  removed from it, along with contact details and non-repository links. The original is stored separately.
- **Models.** Only sanitised text and campaign text are sent to a model. Inbound email is screened by
  Future AGI guard scanners before a model reads it.
- **Telemetry.** Future AGI Observe spans (when keys are set) carry identifiers, timings and outcomes,
  not résumé or email text. The access log records method, path, status and duration only.
- **Public profiles.** GitHub handles are hashed in records. Missing public work is never a penalty.
- **Retention.** `THENEWHR_RETENTION_DAYS` (default 365) and a purge helper exist, but no scheduled job calls it yet.
- **Erasure.** `POST /api/candidates/{id}/erase` blanks résumé text, evidence quotes, message contents
  and discussion lines, anonymises the candidate record and writes an audit event.
- **Group discussion.** Audio and video go peer to peer and are not recorded. The text transcript is
  stored. No emotion, accent, face or voice analysis exists in the code.

## Measured

150 privacy and fairness benchmark cases, 0 critical violations: 50 identifier lines never reached the
analysis copy; 30 injection lines detected with 0 false positives on 20 benign lines; 50 identity-swapped
résumé pairs produced identical evidence results. See `BENCHMARK_REPORT.md`.

## Limits

- The sanitiser is pattern based. An identifier phrased in a way it does not know can pass.
- A bare name is removed only when the application supplies it. A name inside free text can remain.
- Erasure does not reach backups, logs already shipped elsewhere, or a mail provider's sent folder.
- Peer-to-peer media exposes participants' IP addresses to each other. The default STUN server is Google's.
