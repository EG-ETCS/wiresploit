# Core session list: stored sessions as tabs

Date: 2026-12-08. Status: built, merged into `node-core-integration-1` on
2026-12-10. Decisions C-15, C-16, C-17 in `docs/03_Documentation/Core/decisions.md`.

## Why

The analyst reopens earlier recordings of the same DUT, for example to compare
a run before and after a firmware change. Core could only show the session
being recorded; a stored session was in Elasticsearch with no way to see it.

## Goals

- A **File** menu next to the logo with **New session** and **Open session**.
  New session opens the same setup as the "Configure session" button, which
  stays where it is.
- **Open session** dialog (from the user's mockup): the list of completed
  sessions on the left with Load and Delete, the selected session's details on
  the right, and a footer "N sessions on this Core · M packets".
- An opened session shows in its **own tab along the bottom** of the live
  timeline, after the Live tab, like a logic analyzer's capture tabs. Several
  can be open at once.
- A stored tab uses the same table as the live timeline, read only: no Start,
  no Stop, no stream. Its packets never mix with live ones.
- **Delete**, after an "are you sure" confirmation, removes the session and
  all its packets from the database for good.

## Non-goals

- No per-session Node information is stored. The Nodes sidebar, the navbar's
  packet count and clock always show the live recording.
- No Export. The button is shown disabled as a reminder.
- No filters or search inside a stored tab yet (they came later, C-18).

## Design

- **List:** `GET /sessions` returns every completed session in the shared
  Elasticsearch, stopped and counted, newest first, up to 1000, each with its
  DUT. The session being recorded or set up is not listed.
- **Details:** values Core has (name, analyst, DUT, start, duration, packets)
  and, worked out from the session's events with one aggregation
  (`GET /sessions/{id}/summary`), the Nodes and buses that recorded it and its
  decode errors. Values Core does not have yet (Serial, Firmware, DUT profile,
  Blocks, Integrity, Storage, Clock domain, Active recon) show as "—", so the
  team remembers them. Snapshot nodes is dropped.
- **Reading a tab:** `GET /sessions/{id}/events/page`, 2000 events per page in
  both directions, keyset paging (`search_after`) on `timestamp`, `node_id`,
  `psf.event_id`, so no page skips or repeats an event. Copies of a resent
  event are shown once. A tab keeps about 10,000 packets; the table draws only
  the visible rows.
- **Tabs:** when a recording starts, the Live tab is selected and stored tabs
  stay open. Open tabs are kept across a page reload. A deleted session's tab
  closes.
- **Delete:** `DELETE /sessions/{id}` deletes the events first, then the
  record, never the DUT. Refused (409) while the session is recording, set up
  or not counted yet. The checks run inside the session lock; the delete by
  query runs outside it, so Setup, Start and Stop are not blocked.

## Approaches

1. **Tabs along the bottom, one per session.** Chosen: the analyst switches
   between recordings without losing the live one.
2. Replace the live table with the stored session. Rejected: the live
   recording would be hidden while comparing.
3. Load a whole session at once (`GET /sessions/{id}/events`, up to 100,000).
   Built first, then replaced by pages: 100,000 packets per tab is about
   100 MB in the browser.

## Left to the builder

- The look follows `docs/02_Engineering/02_Design_System.md`; text says
  "Core", never "Brain".
- Not yet tried in a browser against stored sessions. Delete has not run
  against the real Elasticsearch.
