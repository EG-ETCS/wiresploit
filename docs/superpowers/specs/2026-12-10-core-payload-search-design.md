# Core payload search

Date: 2026-12-10. Status: agreed with the user, not started. Part of decision
C-18 in `docs/03_Documentation/Core/decisions.md`.

## Why

The search box above the packet table calls `GET /search`, which the Backend
does not have, so it never finds anything. The analyst needs to find a
credential, a command or a byte pattern anywhere in a session, not only in the
10,000 packets the browser holds.

## Goals

- Search **inside the payload only** (`payload_hex`). Typing "I2C" does not
  match the protocol name.
- A **Text / Hex** switch next to the box:
  - **Hex:** searched as typed, with spaces and `0x` removed, lowercase, whole
    bytes only (an odd number of digits is refused).
  - **Text:** turned into UTF-8, then into hex, then searched the same way.
- A match must **start on a byte boundary**: `"7"` in hex does not match the
  second half of the byte `27`.
- Search works across the **whole session**, in Elasticsearch, like the
  event-type filter, and together with it.

## Non-goals

- No search in other fields (protocol, Node, `psf`).
- No regular expressions or wildcards typed by the analyst.
- No highlighting of the match inside the payload view (later).

## Design

- **Backend:** `GET /sessions/{id}/events/page` takes a `payload_hex`
  parameter, already normalised by the web application, checked again by the
  Backend (hex digits only, even length, a length limit). It becomes part of
  the same Elasticsearch query as the filter, so paging (`search_after`),
  `total` and the copies of a resent event work unchanged.
- **The query:** `payload_hex` is a `wildcard` field in `wiresploit-event`.
  A `regexp` such as `([0-9a-f]{2})*<hex>.*` keeps a match on a byte boundary.
- **Stored tabs:** Elasticsearch only, page by page, like the filter.
- **Live tab:** the newest matching page from Elasticsearch, older pages as the
  analyst scrolls up, plus the packets from the stream since that match, each
  once (by event ID), the same way the filter works (C-18).
- **Web application:** the normalising (text to UTF-8 hex, hex clean-up)
  lives in one pure function with tests, used by every tab. The old
  `readMatchingPackets` (`GET /search`) goes away.

## Approaches

1. **Search `payload_hex` in Elasticsearch, Text / Hex switch.** Agreed with
   the user on 2026-12-09.
2. Search the packets held in the browser. Rejected: misses everything outside
   the 10,000 held.
3. Search every field. Rejected: a protocol name would match every packet of
   that bus.

## Left to the builder

- The exact `regexp`, and checking its speed on a large session (the biggest
  today has 1696 events; test with tens of thousands).
- The length limit for a search, and the message for an odd number of hex
  digits.
- A decision entry, and the Core pages (`live_timeline.md`, `api.md`), in the
  same pull request.
