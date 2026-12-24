# Email and response monitoring

## Modes

| Mode | Condition | Behaviour |
| --- | --- | --- |
| Simulated outbox (default) | `SMTP_HOST` empty | Messages are rendered, stored with `provider="simulated"` and `status="delivered_simulated"`, and shown in the UI with a clear "Simulated local outbox" label |
| SMTP | `SMTP_HOST` set | Delivery is attempted over `SMTP_SSL` (`SMTP_PORT` default 465, `SMTP_USER`, `SMTP_PASSWORD`). Failures are recorded on the message |

Real SMTP delivery was **not** verified because no SMTP server was available in this environment.

## Templates and idempotency

* Templates: acknowledgement, assessment invitation, group discussion invitation, selection offer,
  application closure, recruiter follow-up.
* `render_template` validates that all required campaign/recruiter/candidate details are present and that
  no `{placeholder}` remains; missing details raise an error instead of sending a broken message.
* `enqueue_email` is idempotent by `idempotency_key` (for example `invite:{application_id}:{exam_ids}`,
  `ack:{application_id}`, `outcome:{application_id}:{kind}`). Re-sending returns the existing message.
  A repeated invitation run reports `sent: 0, skipped: N`.
* Consequential communications require explicit human authorization: assessment invitations need
  `confirm: true`; final outcome messages are sent only by `finalize` with `confirm: true`, once.
* Messages are sent to the candidate's email on file; group discussion invitations are created when
  groups are created.

## Reply monitoring

* Inbound replies arrive through `POST /api/campaigns/{id}/emails/simulate-inbound` (or an adapter).
  Email intake for applications exists separately (`/campaigns/{id}/emails/intake`).
* Duplicate `provider_message_id` returns `duplicate: true` and creates no second notification.
* Association order: `In-Reply-To`/`References` header against outbound `provider_message_id`, then sender
  email matching an application candidate. Subject matching alone is not trusted.
* Classification categories: `offer_acceptance`, `offer_decline`, `clarification_request`,
  `joining_date_query`, `compensation_query`, `reschedule_request`, `document_submission`, `withdrawal`,
  `ambiguous`, `other`.
* Ambiguity: mixed signals, low confidence, missing evidence ("OK") or words like "maybe/not sure" set
  `ambiguous: true` and the category is `ambiguous` (or `other` with `ambiguous: true`), with a follow-up
  instruction to clarify with the candidate. The original message text is stored and shown to HR.
* Offer replies update openings accounting: acceptance increments `accepted_offers`; decline increments
  `declined_offers`.
* Exactly one HR notification is created per processed reply (tested).

## Not implemented

* Live mailbox adapters (Gmail API, Microsoft Graph, IMAP polling) and OAuth setup.
* Webhook signature verification for an external mail provider (the simulated endpoint is HR-authenticated).
* Bounce handling, retry queue/backoff for SMTP failures, and unsubscribe management.
