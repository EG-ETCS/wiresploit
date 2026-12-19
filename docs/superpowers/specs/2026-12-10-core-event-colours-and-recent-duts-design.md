# Core: event colours, "action", and the 5 newest DUTs

Date: 2026-12-10. Status: built, merged into `node-core-integration-1` on
2026-12-10. Decisions C-22 and C-23 in `docs/03_Documentation/Core/decisions.md`.

## Why

- The live timeline coloured the **protocol**. The analyst reads the table by
  event type, the same types the filter chips show, so the colour belongs on
  the event type.
- "Injection" is not the word the team uses for what a Node does to the DUT:
  the Node's function is **Actions**.
- The session setup listed every saved DUT. The analyst wants the recent ones.

## Goals

- One colour per event type, the same on the filter chip and in the Event
  column: onboard green, network blue, action red.
- Events of type `injection` read **action**.
- The protocol column is plain text.
- The setup's "Saved DUT" list shows only the **5 newest** DUTs, fetched as 5
  from the database. Every DUT stays stored.

## Non-goals

- The stored value stays `injection`. It is the shared event format (D-29) and
  the filter queries use it. Only the label changes.
- The Injection tab in the main navigation (the Injection team's view) and the
  analysis views, which colour by protocol, are not changed.
- No search or "show older" in the DUT list.

## Design

- `features/liveTimeline/lib/eventTypes.js` holds each type's label and
  colour: onboard `LANES.spi` (green), network `LANES.network` (blue),
  injection `SIGNAL_COLOR` (red), any other type neutral grey.
- `components/EventTypeTag.jsx` shows the coloured block and the label. It is
  used in the Event column, the filter chips and the packet details title.
  Meaning never depends on colour alone: the label is always shown.
- `GET /duts` takes an optional `limit` (1 to 1000, default 1000). The session
  setup asks for `limit=5`. A DUT added in the setup goes to the top and the
  list stays at 5.

## Approaches

1. **Colour by event type, label "action".** Chosen by the user.
2. Keep colours by protocol. Rejected by the user.

## Left to the builder

- A DUT older than the 5 newest can't be picked, even when it is the last
  session's DUT; the analyst adds it again as a new DUT.
- Whether the Injection tab should also read "Action" is open, for the
  Injection team.
- Not yet looked at in a browser.
