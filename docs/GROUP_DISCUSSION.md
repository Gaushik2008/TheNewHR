# Group discussion

## What is implemented

* Neutral groups of shortlisted candidates (default group size 4 from the campaign plan), with topics
  from a neutral topic bank (e.g. "Should small teams use microservices or a modular monolith?").
* A text-based room per group (`/api/portal/gd/{id}`), joinable through the candidate portal.
* A deterministic moderator: opens the session, posts the topic and neutral prompts, and enforces basic
  civility and message length limits. It does not judge opinions or personalities.
* Messages are stored in sequence in `discussion_transcripts` with speaker, role and timestamp, and are
  visible to all group members.
* HR ends the session. The factual summary contains only counts and lists: total contributions,
  contributions per speaker, participants without a contribution, and a note that no emotion, accent or
  personality inference is performed.
* The candidate workspace shows the transcript and the factual summary. HR sees "human_review_required"
  for the discussion component; no automatic score is produced from discussion.

## What is not implemented / limitations

* No audio or video (WebRTC is not enabled). The UI clearly labels the room as text-only.
* No speech transcription, sentiment analysis, emotion recognition, accent inference or personality
  scoring — by design and by policy.
* Scheduling stores a scheduled time and session state; there is no calendar invite integration.
* The moderator is rule-based (deterministic), not an LLM.
* Sessions start when the first participant joins or when a message is posted; there is no waiting room
  timer or forced start time.

## API

See `docs/API_REFERENCE.md` for `/api/campaigns/{id}/gd-groups`, `/api/gd/{group_id}/end` and the
candidate portal GD routes.


## Update 2026-12-25

Peer-to-peer audio and video now connect. `tests/browser/test_webrtc.py` joins two candidates from
separate browser contexts with fake media devices and checks a connected peer connection, live remote
tracks, reconnection after a reload and text chat (6/6). Tested on one machine over loopback only; no
TURN server is configured, so participants behind strict NATs may fall back to text.
