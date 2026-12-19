# Core: event_count is the ground truth

Date: 2026-12-10. Status: built, merged into `node-core-integration-1` on
2026-12-10. Decision C-21 (replaces C-07) in
`docs/03_Documentation/Core/decisions.md`.

## Why

Core counted a session's events once, about 12 s after Stop. Session
`S-864e4b242459` got 10 events after that count: 96 saved, 106 stored. No time
after Stop guarantees that every event has arrived.

## Goals

- `event_count` in `wiresploit-session` is **the one number** of a session's
  events that Core and the web application use (Open session dialog, Delete
  confirmation).
- It must always equal the number of documents in `wiresploit-event` with the
  session's `session_id`, copies of a resent event included (D-29).
- A way to check every session's count at any time.

## Non-goals

- Core does not count live when showing a session: it reads the stored
  `event_count`, and keeps that number correct.
- No proof that every event a Node captured reached Elasticsearch. That needs
  the Node to report how many it sent (Q-08).

## Design

| When | What Core does |
|---|---|
| About 12 s after Stop | First count, as before. The session becomes completed |
| A late event reaches `/ingest` | The live timeline passes the session IDs of the events it does not show to `schedule_recount`; 2 s later that session is counted again and saved if it differs |
| Every 60 s, and on Core's first sync turn | `recount_sessions` counts every completed session in one aggregation (`count_by_session`) and saves only the ones that differ |

- A difference found by the aggregation is checked again with the same query
  the pages use (`count_for_session`) before saving.
- The save runs inside the session lock, after reading the record again. A
  session being deleted, or already gone, is never saved, so a deleted session
  does not come back.
- `tools/check_event_counts.py` prints every completed session's stored count
  next to its events in Elasticsearch, read only, and exits with 1 if any
  differs.

## Approaches

1. **Keep the stored number and correct it whenever events change.** Chosen by
   the user: the stored `event_count` is the ground truth.
2. Count live from Elasticsearch whenever a session is shown. Rejected by the
   user: the number in the session index must itself be correct.
3. Wait longer before the one count (for example 30 s). Rejected: a slower
   Node would still be missed.

## Left to the builder

- Only the newest 1000 completed sessions are recounted
  (`STORED_SESSION_LIMIT`).
- The late-event recount works only while this Core runs and its Fluent Bit
  sends to it; the 60 s recount covers the rest.
- Checked on 2026-12-10: all 29 completed sessions correct after the first
  run, `S-864e4b242459` corrected to 106.
