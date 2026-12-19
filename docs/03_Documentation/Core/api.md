# API

The Backend's HTTP API, on port 8000. The web application calls it under
`/api`, which the Vite dev setup forwards to the Backend with `/api` removed. FastAPI also serves
the full schema at `/docs` and `/openapi.json`.

The API Core uses to control a Node agent (port 8701, `/api/v1`) is described
in the [Node decisions](../Node/decisions.md) (D-33, D-36) and
`docs/proposals/core-node-control/`.

## Errors

Every error answers with JSON `{"detail": "..."}`.

| Code | When |
|---|---|
| 404 | The DUT or session does not exist |
| 409 | The order conflicts with the session's state, for example Start on a stopped session, or Delete while recording |
| 422 | A body or parameter is not valid: a voltage out of range, a bad cursor |
| 503 | Elasticsearch can't be reached, or couldn't make a unique ID |

## DUTs

| Method and path | What it does |
|---|---|
| `GET /duts` | Lists the saved DUTs, most recent first. `limit` (1 to 1000, default 1000) returns only the newest; the session setup asks for 5 |
| `POST /duts` | Adds a DUT. Answers 201 with the DUT and its new `dut_id` |
| `GET /duts/{dut_id}` | Reads one DUT |

There is no `PUT /duts`: a saved DUT is never edited (C-01).

`POST /duts` body:

| Field | Type | Rules |
|---|---|---|
| `name` | string | Required, not blank |
| `model` | string | Optional |
| `voltage_v` | number | Required. 1.8 to 5.0 V, in 0.1 V steps (C-02, Q-01). A number, never a string |
| `notes` | string | Optional |

## Sessions

| Method and path | What it does |
|---|---|
| `POST /sessions` | Opens a session and sends its common config to reachable Nodes, making them Ready without starting Capture. Answers 201 even if a Node refused; each Node's answer is in `nodes`. 409 while a session is recording |
| `GET /sessions/current` | The open session, if any, and every known Node's state |
| `GET /sessions/{id}` | Reads one session, with its DUT and the Nodes of its recording |
| `POST /sessions/{id}/start` | Starts Capture on every eligible Node. Answers with the session even if some Nodes failed (C-20). 409 if the session is stopped or cancelled, or no reachable Node is available |
| `POST /sessions/{id}/capture/stop` | Stops Capture but keeps the session open and Nodes Ready, so Capture can be started again |
| `POST /sessions/{id}/close` | Stops Capture if needed, closes the session on participating Nodes and returns them to Online; finalizes the Core session |
| `POST /sessions/{id}/stop` | Compatibility alias for closing the session |

`POST /sessions` body:

| Field | Type | Rules |
|---|---|---|
| `name` | string | Required, not blank |
| `analyst` | string | Required, not blank |
| `dut_id` | string | Required: a saved DUT |

## Stored sessions

| Method and path | What it does |
|---|---|
| `GET /sessions` | Lists the completed sessions (stopped and counted), newest first, up to 1000, each with its DUT (C-15). `event_count` is the stored count, which Core keeps equal to the events in Elasticsearch (C-21) |
| `GET /sessions/export-folder` | Answers `{"folder": "<path on Core>"}`, the folder where Core writes each counted session (`WIRESPLOIT_EXPORT_DIR`, C-26). 503 when export is not configured |
| `GET /sessions/{session_id}/export` | A zip of the session's `session.json`, `events.ndjson` and `SHA256SUMS`, written on demand if missing (C-26). 404 for an unknown session, 409 `Session {id} is not stored yet`, 503 when export is not configured or the session folder is not ready, try again |
| `GET /sessions/{id}/summary` | The Nodes and buses that recorded the session, and the number of decode errors (`bus_errors`) |
| `GET /sessions/{id}/event-types` | The event types the session has, with how many events of each (C-18) |
| `GET /sessions/{id}/events/page` | One page of the session's events, in time order (C-17). Works for the recording session too |
| `DELETE /sessions/{id}` | Deletes the session's events, then its record. Never its DUT, and the session's export folder is kept (C-26). Answers with `deleted_events`. 409 unless the session is completed (C-16) |
| `GET /sessions/{id}/events` | The whole session, at most 100,000 events. Not used by the web application any more |

### Reading events page by page

`GET /sessions/{id}/events/page` parameters:

| Parameter | Default | Meaning |
|---|---|---|
| `size` | 2000 | The most events in the page, 1 to 5000 |
| `after` | none | The page after this cursor: an earlier page's `next` |
| `before` | none | The page before this cursor: an earlier page's `previous` |
| `last` | `false` | `true`: the newest page |
| `event_type` | all | Only these types. Repeat for several |
| `exclude_event_type` | none | None of these types. Repeat for several. The web application sends the types turned off |

Give at most one of `after`, `before` and `last`; with none, the first page.
Event type names are letters, digits and `. _ : -`, 1 to 64 characters, at
most 20 of each parameter.

Answer:

| Field | Meaning |
|---|---|
| `events` | The events, oldest first. Copies of a resent event are shown once |
| `previous` | Cursor for the page before, or null if there is none |
| `next` | Cursor for the page after, or null. The newest page (`last=true`) has none: newer events of a recording session come through the stream |
| `total` | How many stored events match, copies included |

A cursor is the event's sort position `[timestamp_ns, node_id, psf.event_id]`
as JSON in URL-safe base64. The web application builds one from a live packet
(`storedWindow.js` `cursorFor`) to read the pages before it, so the format must
change on both sides together.

## Live timeline

| Method and path | What it does |
|---|---|
| `POST /ingest` | Fluent Bit sends events here. Always answers 200 (C-09) |
| `GET /stream` | Server-Sent Events: batches of the recording session's events, as JSON arrays. `: ping` lines keep the connection open |
| `GET /live/stats` | Counters: events held for ordering, late events, events not sent to a slow viewer, viewers connected, the recording session, events refused by reason |

## Nodes

| Method and path | Who calls it | What it does |
|---|---|---|
| `PUT /api/v1/nodes/{node_id}/status` | Node agent | Reports the Node's state every 5 s. Needs `Authorization: Bearer <token>`. The first report must carry the Node's `address` (D-37). Core marks it Unreachable after 15 s without status and does not resume its session on recovery |
| `GET /nodes` | Web application | Lists the Nodes with their settings and capture config |
| `GET /nodes/{node_id}` | Web application | Reads one Node |
| `PUT /nodes/{node_id}/config` | Web application | Saves a Node's capture config in Core and checks it. Nothing is sent to the Node until Start (C-13). Refused while a session runs |
| `PUT /nodes/roles` | Web application | Sets the Nodes' roles |
| `POST /nodes/config/apply-all` | Web application | Applies the same settings to every Node |
| `POST /nodes/rescan` | Web application | Looks for Nodes again |
