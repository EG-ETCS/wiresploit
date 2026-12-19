# Live timeline

The live timeline shows the analyst each event as it is captured, in time
order. Its bottom bar has one tab per session: the **Live** tab for the session
being recorded, and one tab for each stored session the analyst opened.

## How an event reaches the screen

```
pi5la → sr2es ──▶ Fluent Bit ──┬──▶ Elasticsearch wiresploit-event
                               └──▶ Backend POST /ingest ──SSE /stream──▶ web application
```

1. Fluent Bit on the Core PC sends each batch of events to `POST /ingest`.
2. The Backend keeps only events of the recording session, matched on
   `session_id` and `dut_id` (C-10). It still takes events for 10 s after Stop,
   for those that were on their way.
3. Events are shown at once and put in order as later ones arrive
   (`REORDER_DELAY_MS`, default 0: "show now, fix later", C-08).
4. The web application receives them in batches over `GET /stream`
   (Server-Sent Events). An empty batch is sent as a keep-alive.

Rules that keep this path correct:

- `POST /ingest` always answers 200, even for bad lines (they are counted and
  logged). Any other answer makes Fluent Bit send the whole batch again, and
  every event in it would be shown twice (C-09).
- Timestamps are integer nanoseconds from the Node. Fluent Bit's own time is
  dropped by the Elasticsearch ingest pipeline (C-11).
- A Node may send an event twice (D-29). Copies share `psf.event_id`; pages
  read from Elasticsearch show them once (C-17).

Events that are not shown are still stored by Fluent Bit. Their session IDs
go to the session service, which counts those sessions again, so a late event
of a stopped session corrects its `event_count` (C-21).

`GET /live/stats` shows what the live timeline is doing: events held for
ordering, late events, viewers connected, the recording session, and events
refused because they belong to another session.

## Event-type filter

The chips above the table turn event types on and off (C-18). Each type has
one colour, the same on its chip and in the Event column (C-22):

| Stored `event_type` | Shown as | Colour |
|---|---|---|
| `onboard` | onboard | Green |
| `network` | network | Blue |
| `injection` | action | Red |

The protocol column is plain text. Only the label changes: the stored value
and the filter queries keep `injection`.

- Only the types the session has are offered, from
  `GET /sessions/{id}/event-types`. A session with only onboard events shows
  one chip.
- The filter is an Elasticsearch query, never applied to pages in the browser.
  The browser holds at most 10,000 events of a session, so filtering there
  would miss the rest.
- The web application sends the types turned off (`exclude_event_type`).
- **Live tab with a chip off:** it reads the newest matching page from
  Elasticsearch, older pages as the analyst scrolls up, and adds matching
  events from the stream since. A new event is searchable 1 to 2 s after
  capture. If Elasticsearch can't be reached, the Live tab filters the
  packets the browser holds.

The payload search (text or hex, in `payload_hex` only) will work the same way.
It is not built yet.

## Session tabs

Each tab holds a bounded number of packets, so the browser stays small however
many sessions are open (C-19). Pages are 2000 packets.

| Tab | Holds |
|---|---|
| Stored, selected | Up to 10,000, read 2000 at a time as the analyst scrolls. The page farthest away is dropped |
| Stored, behind another tab | One page, around the row the analyst was on. Shown again, it opens at once at that row |
| Live, selected, following | The newest 10,000. Older ones drop off the top |
| Live, selected, scrolled up | Stops following and reads older and newer pages from Elasticsearch, up to 10,000 |
| Live, behind another tab | The newest 2000 |

### Scrolling up on the Live tab

When the analyst scrolls up, the Live tab stops following new packets so the
rows they're reading stay still.

- A bar shows "N new packets · Jump to newest".
- Packets from the stream are not shown meanwhile; the newest 2000 are kept.
- "Jump to newest", or scrolling back to the bottom when nothing newer is
  stored, follows again.

### After a page reload

- The Live tab reads only the newest page and numbers its rows from
  Elasticsearch's count.
- 5 s later it reads the pages after it (at most 5), for packets that were on
  their way to Elasticsearch during the reload.
- After Clear, scrolling up does not bring the cleared packets back.

The navbar's packet count, clock and Nodes sidebar always show the live
recording, whichever tab is selected.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `REORDER_DELAY_MS` | `0` | How long events are held before release, to put them in order. 0 shows them at once and fixes the order as later ones arrive (C-08) |
