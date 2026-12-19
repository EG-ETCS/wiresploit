# Core decisions

Technical decisions for Core, and why they were made. Each entry gives the
decision, the reason, and the date when it is known. They are grouped by area:
the session, the live timeline, and the Nodes as Core sees them.

Core entries are numbered **C-NN**. Decisions that bind both Core and the Node
are D-NN entries in the [Node decisions](../Node/decisions.md); the ones Core
depends on are listed below, not copied.

**Add an entry in the same pull request** as any change that makes or reverses a
decision (the update rule in the root `AGENTS.md`). Don't edit an old entry to
say something new: add a new one that replaces it, and mark the old one
"Replaced by C-NN". When an open question is answered, move it into an entry.

C-01 to C-14 were backfilled on 2026-12-08 from the code and from decisions taken
earlier. Their dates are when the decision was taken, or else when the code
first appeared.

---

## Shared with the Node

| Entry | What Core relies on |
|---|---|
| D-26, D-28 | Nodes send events to Fluent Bit on the Core PC; Core's Fluent Bit must route every tag a Node can send |
| D-29 | Event fields and order, `psf.event_id`, the strict `wiresploit-event` mapping; resends can duplicate events, which share `psf.event_id` |
| D-33 | Core controls each Node over HTTP through the Node agent, port 8701, `/api/v1`, bearer token; every order repeatable |
| D-34 | The capture config body (channels and buses) and its rules |
| D-36 | Two JSONs per Node: the common session config at setup, its own capture config at Start; status reports |
| D-37 | Nodes announce themselves under their `NODE_NAME`; `WIRESPLOIT_NODES` is optional. The registration part is replaced by D-39 |
| D-39 | Nodes find Core by mDNS and are paired with a sticker code; Core lost after 3 failed heartbeats; the LED pins |

---

## Session

### C-01. Core makes DUT IDs; saved DUTs are reusable and read-only

- **Decision:** Core generates the `dut_id` and stores each DUT in
  `wiresploit-dut`, so the same DUT can be picked for many sessions. A saved
  DUT is never edited: there is no `PUT /duts`. Another device, or the same one
  at another voltage, is a new DUT. The `dut_id` reaches each Node in the
  common session config, and the Node stamps it on every event (D-33).
- **Why:** a DUT is recorded many times, and its sessions must stay comparable.
  Editing a DUT would change what every past session says it recorded. This
  replaces the earlier Node design where `dut_id` came from the Node's setup
  file; `DUT_ID` in `node.conf` remains only for standalone Node use.
- **Date:** 2026-12-03.

### C-02. DUT voltage is a number from 1.8 to 5.0 V

- **Decision:** the DUT's logic voltage is a number the analyst types, not a
  list of logic levels. It must be 1.8 to 5.0 V inclusive
  (`VOLTAGE_MIN_V`, `VOLTAGE_MAX_V` in `app/config.py`). The API checks it when
  a DUT is saved, and the Session Service checks it again before sending a DUT
  to any Node, so a DUT saved under older rules is refused with a message.
- **Why:** the Node's protection circuit and level shifter make the voltage
  flexible within that range, and refuse anything outside it.
- **Date:** 2026-12-03.
- **Open:** the code also requires 0.1 V steps (`VOLTAGE_STEP_V`). See Q-01.

### C-03. The session record has exactly these fields

- **Decision:** `wiresploit-session` is strict and holds `session_id`, `name`,
  `analyst` (required; blank is refused), `dut_id`, `status`, `started_at`
  (`date_nanos`, set at Start), `ended_at` (`date_nanos`, set at Stop),
  `event_count` (`long`, null until counted, C-07) and `performance`
  (`flattened`, `{}` until designed). No `created_at`. The DUT's details live
  only in `wiresploit-dut`. Nodes are not stored (C-12).
- **Why:** every session records who ran it. One copy of the DUT's details
  avoids two that drift apart; C-01 keeps that copy fixed.
- **Date:** 2026-12-03.

### C-04. One open session at a time

- **Decision:** sessions go `configured → running → stopped`. A new setup
  while one is `configured` marks the old one `cancelled`. A new setup while
  one is `running` is refused with 409. A stopped or cancelled session cannot
  start again: the analyst sets up a new one.
- **Why:** each Node records one session at a time, and a session's start and
  end times must mean one recording.
- **Date:** 2026-12-05.

### C-05. A session can be set up before any Node is connected

- **Decision:** Confirm saves the session even with no Node connected. Every
  `SESSION_SYNC_S` (5 s) Core sends the set-up session to each eligible Node
  that does not have it yet, so a Node that connects later turns Ready. Start
  is refused while no Node is connected or every known Node has timed out. A
  Node's setup is frozen while a session runs.
- **Why:** the analyst can prepare a session while the bench is being wired.
- **Date:** 2026-12-05.

### C-06. Start is all or nothing

**Replaced by C-20** (2026-12-09).

- **Decision:** at Start, if any Node fails to take the session config or to
  start Capture, the Nodes that did start are stopped again with their session
  kept open, the live timeline filter is closed, and the API answers 502 with
  each Node's result. If saving the running session fails, every Node is
  stopped. Stop goes to every Node and is recorded even if some Nodes fail.
- **Why:** a recording missing one Node's buses looks complete but is not.
  A Node must never record a session Core has no record of.
- **Date:** 2026-12-05.

### C-07. A session's events are counted about 12 s after Stop

**Replaced by C-21** (2026-12-10).

- **Decision:** `event_count` is the number of `wiresploit-event` documents
  with the session's `session_id`, counted by the sync loop once 12 s have
  passed since Stop (the 10 s grace of C-10, plus 2 s for Elasticsearch to make
  the last events searchable). The web application does not show it.
- **Why:** counting at Stop would miss events still in flight. Duplicates from
  resends (D-29) are counted too.
- **Date:** 2026-12-03.

### C-20. A Node's failure is its own: Start goes on, Core retries the Node

- **Decision:** at Start, each eligible Node that takes the session config
  and starts records; a Node that fails an order shows as error and does not
  stop the others. While the session records, the sync loop retries ordinary
  failed orders. If a Node misses status for 15 s, Core marks it
  `unreachable` and excludes it from that session. The Node agent stops
  Capture and closes its session after three failed status sends. If it
  reconnects still reporting Ready or Running, Core closes that session
  before accepting its status as Online. The Node does not automatically
  rejoin the same Core session; it may join after the analyst opens a new
  session. Stop goes to participating Nodes and is recorded even if some
  fail. If saving the running session fails, Nodes that started are stopped
  again: a Node must never record a session Core has no record of.
- **Why:** each Node records on its own (D-33). An ordinary failed order on
  one Node must not cancel recording on the others. A heartbeat timeout ends
  that Node's participation so capture cannot silently resume. Replaces C-06.
- **Still to do:** the analyst's "Retry connection" for an Unreachable Node
  and the stop of a Node that missed its Stop (Q-07).
- **Date:** 2026-12-09.

### C-21. `event_count` is the ground truth, and Core keeps it correct

- **Decision:** a session's `event_count` in `wiresploit-session` is the one
  number of its events that Core and the web application use (the Open
  session dialog, the Delete confirmation). It must always equal the number
  of documents in `wiresploit-event` with the session's `session_id`, copies
  of a resent event included (D-29). Core keeps it equal:
  - **First count:** about 12 s after Stop, as in C-07. Until then the
    session is not completed: not listed, and Delete is refused.
  - **Late events:** Fluent Bit also sends every event to `/ingest`. When an
    event the live timeline does not show arrives, Core counts its session
    again 2 s later (`DEFAULT_LATE_RECOUNT_DELAY_S`) and saves the new
    number if the session is completed.
  - **Every 60 s** (`DEFAULT_RECOUNT_INTERVAL_S`), and on the first sync turn
    after Core starts, Core counts every completed session in one
    aggregation and saves the ones that differ. This catches late events
    while Core was off or that went through another Core's Fluent Bit.

  A count is saved inside the session lock, after reading the record again;
  a session being deleted, or already gone, is never saved, so a deleted
  session does not come back. `tools/check_event_counts.py` compares every
  completed session's stored count with Elasticsearch, read only.
- **Why:** counting once can't be right: on 2026-12-08, session
  `S-864e4b242459` got 10 events after Core counted it (96 saved, 106
  stored). No time after Stop guarantees every event has arrived, so the
  count is corrected whenever the events change. C-07 also said the web
  application does not show the count; it does, since C-15.
- **Limit:** this keeps `event_count` equal to what Elasticsearch has. That
  every event a Node captured reached Elasticsearch needs the Node to say
  how many it sent (Q-08). Only the newest 1000 completed sessions are
  recounted (`STORED_SESSION_LIMIT`).
- **Date:** 2026-12-10.

### C-23. The session setup lists the 5 newest saved DUTs

- **Decision:** the session setup's "Saved DUT" list asks the Backend for the
  5 newest DUTs (`GET /duts?limit=5`, by `updated_at`) and shows only those.
  Every DUT stays stored in `wiresploit-dut`; `GET /duts` without `limit`
  still returns up to 1000. A DUT added in the setup goes to the top, and the
  list stays at 5.
- **Why:** the analyst asked for a short list of the recent DUTs.
- **Consequence:** a DUT older than the 5 newest can't be picked, even when it
  is the last session's DUT; it has to be added again as a new DUT.
- **Date:** 2026-12-10.

## Live timeline

### C-08. Show events now, fix their order later

- **Decision:** the Backend releases events as soon as they arrive, sorted
  within each 20 ms tick. The web application inserts an event that belongs
  before ones already shown at its place, so the view stays sorted.
  `REORDER_DELAY_MS` (default 0) can hold events before release; raising it
  past Fluent Bit's flush means fewer rows move, at that much extra delay.
- **Why:** the analyst sees traffic at once. Order is correct either way, so
  delay is a display choice, not a correctness one.
- **Date:** 2026-12-05.

### C-09. `POST /ingest` always answers 200

- **Decision:** `/ingest` accepts JSON lines or a JSON array and always answers
  200 with `{"accepted", "rejected"}`. Bad events are counted and logged.
- **Why:** a non-2xx makes Fluent Bit retry the whole batch, which shows every
  good event in it twice. Events are stored in Elasticsearch by Fluent Bit's
  other output, whatever `/ingest` does.
- **Date:** 2026-11-25.

### C-10. The live timeline shows only the session being recorded

- **Decision:** an event reaches the live timeline only if it carries the
  recording session's `session_id` **and** its `dut_id`. Others are refused
  with a reason (`no_session`, `other_session`, `wrong_dut`) and counted in
  `/live/stats`. After Stop, that session's events are still accepted for
  10 s (`STOP_GRACE_S`). The Session Service opens the filter before the Nodes
  start. After a Core restart, the sync loop reopens it for a running session.
  After a page reload, the web application loads the session's stored events
  from `GET /sessions/{id}/events`.
- **Why:** several Nodes, sessions and Cores share one Fluent Bit and one
  Elasticsearch. The 10 s covers events still in flight through Fluent Bit
  when Stop is pressed. Refused events are not lost: Elasticsearch has them.
- **Date:** 2026-12-05.

### C-11. Only the Node's own timestamp is stored

- **Decision:** Fluent Bit's Elasticsearch output always adds its own time
  field. It is named `fluentbit_time` (`Time_Key`), and the ingest pipeline
  `wiresploit-event-drop-fluentbit-time`
  (`core/backend/tools/fluent-bit/es-pipeline.json`, set by `Pipeline` in
  `fluent-bit.conf`) removes it before the event is stored. The pipeline was
  created on the team cluster on 2026-12-03, and must be created once per
  cluster.
- **Why:** named `timestamp` it collides with the Node's capture time, and the
  strict mapping refuses every event. Adding `fluentbit_time` to the mapping
  was rejected: it would store a field nobody wants, for good.
- **Date:** 2026-12-03.

### C-22. Events are coloured by type, and injection reads "action"

- **Decision:** in the live timeline, the Event column, the filter chips and
  the packet details title show each event type with one colour: onboard
  green (`LANES.spi`), network blue (`LANES.network`), action red
  (`SIGNAL_COLOR`). The protocol is plain text, without a colour. An event of
  type `injection` is labelled **action**. Only the label changes: the stored
  value stays `injection` (D-29), and the filter queries use it.
  `features/liveTimeline/lib/eventTypes.js` holds the labels and colours.
- **Why:** the analyst asked for the colours of the chips on the events, and
  for "action", the Node's name for the function that acts on the DUT.
- **Not changed:** the Injection tab in the main navigation (the Injection
  team's view) and the analysis views, which still colour by protocol.
- **Date:** 2026-12-10.

## Node

### C-12. Nodes are detected, never stored, and every Node gets the session

- **Decision:** the Nodes recording a session are kept only in the Backend's
  memory and the web application's state, never in Elasticsearch, and are not
  tied to a DUT. Every Node detected at that time gets the session; the
  analyst does not pick Nodes per DUT. After a Core restart, Stop goes to every
  known Node.
- **Why:** Nodes are whatever is on the bench at the time.
- **Date:** 2026-12-03.
- **Open:** `wiresploit-node` stores each Node's role and metadata. See Q-04.

### C-13. Capture configs live in Core's memory until Start

- **Decision:** each Node's capture config is saved in the Nodes panel, checked
  with the agent's rules (`app/models/capture.py`, D-34), and kept in the
  Backend's memory only; it is lost when Core restarts. Save is refused while a
  session is running. A Node with no saved config records the default: one UART
  receive line on channel 0 at 115200 baud, 4 MSa/s.
- **Why:** the Node always records exactly what came with the Start it runs
  (D-36).
- **Date:** 2026-12-06.

### C-25. Stopping Capture keeps the session Ready; closing returns Nodes Online

- **Decision:** `POST /sessions` opens the Node session and moves it to
  Ready without starting Capture. `POST /sessions/{id}/start` starts Capture
  and moves it to Running. `POST /sessions/{id}/capture/stop` stops Capture
  but keeps the session open in Ready, so Capture can be started again.
  `POST /sessions/{id}/close` stops Capture if needed, closes the session and
  returns participating Nodes to Online. The existing `/stop` route continues
  to close the session for compatibility.
- **Why:** Capture can be paused or restarted without discarding the session
  configuration; ending the session is a separate action.
- **Date:** 2026-12-17.

### C-14. Node states come from Core's orders and the Nodes' reports

- **Decision:** Core keeps each Node's state in memory: `online`, `ready`
  (session open, Capture stopped), `recording` (Capture running),
  `unreachable` (no status for 15 s) and `error` (the last order failed).
  Orders and reports set the state. On recovery from `unreachable`, Core
  closes any session the Node still reports and sets it to `online`; it does
  not resume that Node in the same Core session. A fresh session is required.
  A report needs the shared token; its first one adds the Node (D-37). After a
  Core restart, known Nodes start as `online`; they become `unreachable` if no
  report arrives within 15 s of their first status check.
- **Why:** reports keep Core right when a Node changes on its own (pi5la
  crashes, the agent restarts) and not only when Core gives an order.
- **Date:** 2026-12-06.

### C-24. Core advertises itself by mDNS and pairs Nodes

- **Decision:** Core advertises `_wiresploit-core._tcp` with its `core_id`
  (a UUID made at the first start and kept in `/data/core_id`), the API port
  and Fluent Bit's HTTP input port (`api=v1`, `events=<port>`). Nodes that
  announce appear under "Not paired" for 30 s. Pairing makes one token
  (`secrets.token_urlsafe(32)`) and one LED colour per Node and keeps them in
  `/data/paired_nodes.json` (mode 600), not in the shared Elasticsearch. The
  Backend container runs with host networking (`network_mode: host`) and the
  persistent volume `core-data` on `/data`, so the multicast packets leave
  the PC with its real address and `core_id` and the pairings survive a
  rebuild. nginx and Fluent Bit reach the Backend at `host.docker.internal`,
  and the Backend reaches Elasticsearch on its loopback-only port (see
  `core/AGENTS.md`, "Docker and mDNS"). Core advertises
  every IPv4 address except loopback and docker, br-, veth and virbr
  interfaces (`WIRESPLOIT_MDNS_INTERFACES` limits it); the Node prefers an
  address on one of its own subnets. The web application reaches the pairing
  routes at `/nodes/unpaired`, `/nodes/{id}/pair`, `/identify` and `/pairing`
  (the proxy strips `/api`); a Node announces and reports at `/api/v1/nodes`.
  Settings: `WIRESPLOIT_DATA_DIR` (default `/data`),
  `WIRESPLOIT_MDNS` (`on` or `off`), `WIRESPLOIT_EVENTS_PORT` (9880),
  `WIRESPLOIT_API_PORT` (8000). Where multicast is blocked, set
  `WIRESPLOIT_MDNS=off` and give each Node `CORE_URL`.
    - A status with an unknown or wrong token gets 401, which unpairs the
      Node.
    - An announce needs no token. An announce from a node_id Core has paired
      drops that pairing, because the Node says it has none (it was reset).
      Anyone on the network can therefore unpair a Node by announcing its
      node_id. This is accepted, like plain HTTP: nothing is encrypted, and
      the lab network is one the team controls. It means BR-SEC-04 (a
      "Could") is only partly met.
    - A Node set up by hand keeps working (legacy, D-37): its
      `NODE_TOKEN` matches `WIRESPLOIT_NODE_TOKEN`, and a Node in
      `WIRESPLOIT_NODES` is still called.
    - If `/data` is deleted, Core gets a new `core_id` and every paired Node
      refuses it until each is reset (`unpair.sh`) and paired again.
- **Why:** Nodes should find Core and be paired from the web application
  without anyone typing an address or copying a shared token (D-39).
- **Date:** 2026-12-16.

## Stored sessions

### C-15. File › Open session lists every completed session in the database

- **Decision:** `GET /sessions` lists the sessions that are stopped and whose
  events are counted (C-07), newest first by `started_at`, up to 1000, each
  with its DUT. A session that is recording, set up, cancelled, or stopped less
  than about 12 s ago is not listed. The list holds every session in the
  database, whoever recorded it: Elasticsearch is shared by the team and the
  session record does not say which Core made it. `GET /sessions/{id}/summary`
  gives the Nodes and buses that recorded a session and its decode errors
  (events with `psf.error` true), worked out from its events with one
  aggregation, so nothing new is stored (C-09 stands). In the web application,
  an opened session shows in its own tab along the bottom of the Live
  timeline, after the Live tab, and never mixes with live packets. The Nodes
  sidebar, the navbar's packet count and its clock always show the live
  recording. When a recording starts, the Live tab is selected and stored tabs
  stay open. Open tabs are kept in the browser across a page reload.
  File › New session opens the same session setup as the Configure session
  button. Values Core does not have yet (serial, firmware, DUT profile, Blocks,
  integrity, clock domain, active recon, storage) are shown as a dash, and
  Export is shown disabled, so the gaps stay visible.
- **Why:** the analyst reopens earlier recordings of the same DUT. Only a
  counted session is complete; a newer one may still receive events.
- **Date:** 2026-12-08.

### C-16. Delete removes a completed session and all its events, never its DUT

- **Decision:** `DELETE /sessions/{id}` deletes the session's events from
  `wiresploit-event` (delete by query), then its record. It is refused with
  409 while the session is recording or set up, or stopped and not yet
  counted. The DUT is kept. The web application asks for confirmation first.
  Core's Elasticsearch API key needs `delete` on both indexes; the team key
  has it (checked 2026-12-08). The checks run inside the session lock and
  mark the session as being deleted; the delete itself runs outside it, so
  a long delete by query (up to 120 s) does not block Setup, Start or Stop.
  A second Delete of the same session meanwhile is refused with 409.
- **Why:** events first, so a delete that fails part way leaves the session
  listed and can be tried again, and no events are left without a session.
  Other sessions may use the DUT.
- **Date:** 2026-12-08.

### C-17. A stored session's events are read page by page

- **Decision:** `GET /sessions/{id}/events/page` returns up to `size` events
  (default 2000, at most 5000) in time order, and opaque `previous` and `next`
  cursors. Pages continue with `search_after` on `timestamp`, `node_id` and
  `psf.event_id`, so none is skipped or repeated. Copies of a resent event
  (same position and `psf.event_id`, D-29) are shown once. The web application
  keeps about 10,000 events per tab and only the selected tab holds events.
  The older `GET /sessions/{id}/events` (whole session, at most 100,000) is no
  longer used by the web application (C-19).
- **Why:** an analyst may open 5 or 6 sessions at once. Holding 100,000
  events per tab would take about 100 MB each; pages keep the browser at
  about 10 MB whatever the number of tabs.
- **Next:** filters must work the same way, applied by the Backend across the
  whole session and paged 2000 at a time. The event-type filter does (C-18).
- **Date:** 2026-12-08.

### C-18. Filters and search are Elasticsearch queries

- **Decision:** the event-type filter (onboard, network, injection) is part of
  the Elasticsearch query: `GET /sessions/{id}/events/page` takes
  `event_type` or `exclude_event_type` (each repeated for several) and
  returns `total`, the number of matching events. The web application sends
  the types turned off (`exclude_event_type`), so its query does not depend
  on the chip list having loaded; a chip turned off stays shown even when
  the session has no events of its type. Its chips offer only the types the session has, from
  `GET /sessions/{id}/event-types` (an aggregation), so a session with only
  onboard events shows one chip. A stored tab is filtered by Elasticsearch
  only, page by page (C-17). The Live tab with a chip off asks for the newest
  matching page (`last=true`) and older pages as the analyst scrolls up, then
  adds the matching packets that arrived from the stream since, each once
  (by event ID): a new event is searchable in Elasticsearch only 1 to 2 s
  after capture (Fluent Bit flushes every 1 s, Elasticsearch refreshes every
  1 s). If Elasticsearch cannot be reached, the Live tab filters the packets
  the browser holds. The search box will work the same way and look only in
  `payload_hex`: hex as typed (spaces and `0x` removed, lowercase, whole
  bytes), or text turned into UTF-8 hex; a match must start on a byte
  boundary. Not built yet.
- **Why:** the browser holds at most 10,000 events of a stored session, so a
  filter or search there would miss the rest. Elasticsearch is where every
  event is, and filtering there is what it is for.
- **Date:** 2026-12-09.

### C-19. Every tab holds a bounded number of packets, the Live tab too

- **Decision:** the limits count packets per tab, not in total. Pages are
  2000 packets everywhere.

  | Tab | Holds |
  |---|---|
  | Stored, selected | Up to 10,000, read 2000 at a time as the analyst scrolls; the page farthest away is dropped |
  | Stored, behind another tab | One page: the one around the row the analyst was on, with that row and the selected packet. Shown again, it opens at once at that row |
  | Live, selected, following | The newest 10,000; older ones drop off the top |
  | Live, selected, scrolled up | Stops following: holds what it showed, reads older (and newer) pages from Elasticsearch, up to 10,000, and shows "N new packets · Jump to newest". The stream's packets, not shown meanwhile, are cut to the newest 2000. Scrolling back to the bottom with nothing newer stored, or the button, follows again |
  | Live, behind another tab | The newest 2000 |

  After a page reload the Live tab reads only the newest page, and numbers
  its rows from Elasticsearch's count. 5 s later it reads the pages after
  that page (at most 5), for the packets that were on their way to
  Elasticsearch during the reload. The navbar count is the whole
  session's. A packet older than everything the Live tab holds is not added
  (it is in Elasticsearch). After Clear, scrolling up does not bring the
  cleared packets back. To read the pages before a live packet, the web
  application builds the cursor from the packet: the cursor is the sort
  position `[timestamp_ns, node_id, psf.event_id]` as JSON in URL-safe base64
  (`encode_cursor`, `storedWindow.js` `cursorFor`; a test on each side checks
  the same value).
- **Why:** the Live tab held every packet of a recording, so a long one
  could take hundreds of MB. A packet takes about 1 KB in the browser today
  (short onboard payloads), so the worst case with 10 sessions open is about
  10 MB + 9 × 2 MB + 2 MB. A network packet can be 6 to 8 KB, which is why
  the cap stays at 10,000 rather than going higher; it may count bytes later.
- **Date:** 2026-12-09.

### C-26. Core writes session exports with SHA256SUMS (replaces the browser save folder)

- **Decision:** when the sync loop counts a stopped session (C-21), Core writes
  it to `WIRESPLOIT_EXPORT_DIR` (default `<WIRESPLOIT_DATA_DIR>/sessions`) as one
  folder holding `session.json`, `events.ndjson` and `SHA256SUMS`. The folder
  is written under a temporary name and renamed when complete, so a cancelled
  export never leaves a half folder. `GET /sessions/export-folder` answers
  the folder path, and `GET /sessions/{id}/export` answers a zip of the same
  files. The web application shows the folder under Settings > Session files
  and gives each stored session a Download button that fetches the zip.
  `sha256sum -c SHA256SUMS` passes on an unzipped export. The browser save
  folder (File System Access API, `saveFolder.js`, `useAutoSave.js`) is removed.
  Deleting a session keeps its export folder (see Q-09). A failed automatic
  export is not retried until the next recount or the first download, which
  writes the folder on demand. `events.ndjson` holds the events the timeline
  pages return: copies of a resent event are dropped and invalid documents
  are skipped.
- **Why:** the browser copy only worked in Chrome or Edge, only while the page
  was open, and wrote files on the analyst's machine, not on Core. Core holds
  every event, so it can write the same files for every session, whoever has
  the page open, and the checksums let the analyst check a copy later.
- **Date:** 2026-12-19.

---

## Open questions

Questions for the team, mostly about the hardware. Each becomes a C-NN entry
once answered.

- **Q-01. Voltage step.** Core refuses a DUT voltage that is not a whole
  number of 0.1 V steps (3.33 V is refused). The Node agent accepts any value
  from 1.8 to 5.0 V. Is the step a hardware limit, or should any value in the
  range be accepted?
- **Q-02. What the Node does with the voltage.** Each Node receives
  `voltage_v` in the common session config, but nothing on the Node uses it.
  Is it a record only, with the analyst setting the level shifter by hand, or
  should the Node set it or check it against the hardware before Capture?
- **Q-03. Node settings that never reach pi5la.** The Nodes panel's Settings
  tab saves a DMA buffer size, DMA periods (2 to 64) and a maximum capture
  size, but the agent takes no such options, so pi5la never gets them. The
  rp1-pio ring holds at most 4 periods (`node/AGENTS.md`, constraint 3), and
  pi5la's file ring is 4 × 4 MiB (D-09). Should these settings be removed,
  limited to what pi5la accepts, or sent to the Node?
- **Q-04. Stored Node records.** C-12 says Nodes are never stored, but
  `wiresploit-node` stores each Node's role (Capture or Snapshot), address,
  port, link and firmware. Keep storing roles and change C-12, or drop the
  index?
- **Q-05. Fluent Bit routing.** `core/backend/tools/fluent-bit/fluent-bit.conf`
  routes only the tag `packets`. The HTTP input takes the tag from the URL
  path (D-27), so a Node whose `FLUENT_BIT_URL` has any path other than `/`
  gets a 201 and its events are dropped. D-28 requires a catch-all
  (`Match *`). D-30 also says this config is not kept in the repo. Keep it
  here and change `Match` to `*`?
- **Q-06. Retry connection button.** Core now marks a Node Unreachable after
  15 s without status and prevents it from resuming the same session on
  recovery. The separate analyst-facing "Retry connection" button remains
  open for the Nodes details UI.
- **Q-07. Retrying and stopping a Node (C-20).** While a session records,
  Core sends the session config and Start again every 5 s to a Node not
  recording it, including a Node whose last order failed, and stops a Node
  that reports it is recording a session that is over. To agree with the
  Node team: does the agent always accept the session config and Start again
  after a failure, and is a Stop from Core the right way to end a recording
  the Node kept after missing its Stop?
- **Q-08. How many events a Node sent.** Core keeps `event_count` equal to
  the events in Elasticsearch (C-21), but can't tell whether every event a
  Node captured got there. Should the Node agent report, for each session,
  how many events it sent, so Core can compare it with `event_count` and
  flag a gap?
- **Q-09. Exports of deleted sessions.** Deleting a session removes its
  events and record (C-16) but keeps its export folder (C-26), so a copy of
  the evidence stays on Core. Should Core keep these folders, or remove a
  session's folder when the session is deleted?
