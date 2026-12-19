# Core event-type filter and packet limits per tab

Date: 2026-12-09. Status: built, merged into `node-core-integration-1` on
2026-12-10. Decisions C-18 and C-19 in `docs/03_Documentation/Core/decisions.md`.

## Why

A stored tab holds at most 10,000 packets of a session, so a filter applied in
the browser would miss the rest. And the Live tab held every packet of a
recording, so a long one could take hundreds of MB.

## Goals

- Filter chips for the event types (onboard, network, action; stored as
  `injection`, see C-22), working
  across the **whole session**, for stored tabs and the Live tab.
- Chips only for the types the session has: a session with only onboard
  events shows one chip.
- A bounded number of packets in **every** tab, the Live tab too.
- On the Live tab, scrolling up stops following, with "N new packets · Jump to
  newest" to go back.

## Non-goals

- No payload search yet. It is designed separately
  (`2026-12-10-core-payload-search-design.md`).
- No total cap across tabs. The user chose a limit per tab.

## Design

- **Filter in Elasticsearch:** `GET /sessions/{id}/events/page` takes
  `exclude_event_type` (repeat for several) and answers `total`, the number of
  matching events. The web application sends the types turned **off**, so its
  query does not depend on the chip list having loaded. A chip turned off stays
  shown, so it can be turned on again.
- **Chips:** from `GET /sessions/{id}/event-types`, one aggregation.
- **Live tab with a chip off:** the newest matching page from Elasticsearch
  (`last=true`), older pages as the analyst scrolls up, plus the matching
  packets from the stream since, each once (by event ID). A new event is
  searchable 1 to 2 s after capture. If Elasticsearch can't be reached, the
  Live tab filters the packets the browser holds.
- **Limits per tab** (pages are 2000 packets):

  | Tab | Holds |
  |---|---|
  | Stored, selected | Up to 10,000, read 2000 at a time; the page farthest away is dropped |
  | Stored, behind another tab | One page, around the row the analyst was on |
  | Live, following | The newest 10,000 |
  | Live, scrolled up | What it showed, plus older and newer pages, up to 10,000; the stream's packets are cut to the newest 2000 |
  | Live, behind another tab | The newest 2000 |

- **After a page reload:** the Live tab reads the newest page, numbers its rows
  from Elasticsearch's count, and 5 s later reads up to 5 pages after it, for
  packets that were on their way.
- **Cursor from a live packet:** to read the pages before a live packet, the
  web application builds the cursor itself: `[timestamp_ns, node_id,
  psf.event_id]` as JSON in URL-safe base64. `encode_cursor` (Backend) and
  `storedWindow.js` `cursorFor` must change together; a test on each side
  checks the same value.

## Approaches

1. **Limits per tab, filter in Elasticsearch.** Chosen.
2. One total cap for the whole browser. Rejected by the user: opening a
   session would shrink the Live tab.
3. Filter the pages in the browser. Rejected: misses everything outside the
   10,000 held.

## Left to the builder

- The worst case today is about 10 MB + 9 × 2 MB + 2 MB with 10 tabs open, at
  about 1 KB per packet. A network packet can be 6 to 8 KB, which is why the
  cap stays at 10,000; it may count bytes later.
- Scrolling itself is not tested; the hooks were run against a fake Backend.
