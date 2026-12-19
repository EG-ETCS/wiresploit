# core/AGENTS.md

Agent context for Wiresploit **Core**: everything under `core/`. Read the root
`AGENTS.md` first for terminology, branches and the update rule.

This file covers the three parts of Core that work today: the **session**, the
**live timeline**, and the **Nodes** as Core sees them.

Decisions are in `docs/03_Documentation/Core/decisions.md` (C-NN), with the
questions still open (Q-NN). Decisions shared with the Node (the Core ↔ Node
HTTP contract, event shape, Fluent Bit routing) are D-NN entries in
`docs/03_Documentation/Node/decisions.md`. **Any change that makes or reverses
a decision adds an entry in the same pull request.**

## What this is

Core is the central Wiresploit system. The **Backend** (`core/backend/`,
FastAPI) holds the rules. The **web application** (`core/frontend/`, React,
Vite) is what the analyst uses.

- **Session**: the analyst picks or adds a DUT, names the session and opens
  it. Nodes become Ready without starting Capture. Capture can be stopped and
  restarted while the session stays open; closing the session returns its
  Nodes to Online.
- **Live timeline**: events reach the analyst's screen as they are captured,
  in time order, for the session being recorded only.
- **Nodes**: Core learns its Nodes from their status reports, keeps their
  state, and keeps each Node's capture config until Start.

## How a session runs

```
1. Nodes appear    agent ──PUT /api/v1/nodes/{id}/status (every 5 s)──▶ Core      (D-37)
2. Configure       analyst saves each Node's channels and buses (kept in Core)  (C-13)
3. Open session    POST /sessions ──▶ every eligible Node: common config       (C-05, D-36)
                   Node state: online → ready
4. Start Capture   POST /sessions/{id}/start ──▶ every eligible Node: capture config (C-20)
                   live timeline opens to (session_id, dut_id); state → recording
                   ordinary failed orders retry; a Node that misses status for 15 s
                   is excluded from this session and returns Online on recovery
5. Recording       pi5la → sr2es ──▶ Fluent Bit ──┬──▶ Elasticsearch wiresploit-event
                                                   └──▶ Core POST /ingest ──SSE /stream──▶ UI
6. Pause Capture   POST /sessions/{id}/capture/stop ──▶ stop Capture; Node stays Ready
7. Close session   POST /sessions/{id}/close ──▶ stop Capture and close session; Node Online
                   live timeline takes late events for 10 s more         (C-10)
8. Count           ~12 s after close, event_count is saved; corrected on  (C-21)
                   late events and every 60 s
```

The Backend writes `wiresploit-dut` and `wiresploit-session`. It only reads
`wiresploit-event`; Fluent Bit writes it.

## Build and test

```bash
# Backend (from core/backend/)
pip install -r requirements.txt
cp .env.example .env            # then fill it in; .env is gitignored. It sets
                                # WIRESPLOIT_DATA_DIR=.dev-data, so the run needs no /data
uvicorn app.main:app --host 0.0.0.0 --port 8000 --env-file .env --timeout-graceful-shutdown 3
pytest

# Web application (from core/frontend/)
npm install
npm run dev                     # http://localhost:5173, proxies /api to :8000
npm test
```

- **Without Elasticsearch or a Pi:** `python tools/dev_with_agents.py` (from
  `core/backend/`) runs Core in memory on 127.0.0.1:8000 with two real Node
  agents (`pi-a` on 8701, `pi-b` on 8702) using the fake pi5la. The agents
  start unpaired, reach Core with a fixed `CORE_URL` (no mDNS) and print their
  pairing codes at start. Open the Nodes panel, pair a Node under "Not paired"
  with its code, configure it, Open session, Start Capture, Pause and Close. Paired Nodes
  are kept in `core/backend/.dev-data/` (gitignored). `--only core` and
  `--only agents` run one half alone, with `--captures <folder>` for the
  agents, to stop and start Core while a capture runs.
- `tests/test_node_agent.py` runs Core against the real Node agent, so a change
  to the agent's API breaks it. Run it after any change on either side.
- `--timeout-graceful-shutdown 3` is needed: an open `/stream` connection
  otherwise blocks every stop and reload.
- `pytest` and `npm test` must pass before a task branch is merged.

## Settings

From the environment, usually `core/backend/.env`. `app/config.py` documents
each one.

| Setting | Default | Meaning |
|---|---|---|
| `ES_URL`, `ES_API_KEY` | `http://localhost:9200`, none | Elasticsearch, for DUTs, sessions and the event count |
| `WIRESPLOIT_NODE_TOKEN` | empty | Legacy: bearer token shared with a Node set up by hand (`NODE_TOKEN` in `node.conf`, D-37). Paired Nodes use their own token (C-24). Empty: a shared-token report is refused |
| `WIRESPLOIT_MDNS_INTERFACES` | all but virtual | Comma separated interface names to advertise (`eth0,wlan0`); by default every interface except loopback and docker, br-, veth and virbr ones |
| `WIRESPLOIT_DATA_DIR` | `/data` | Folder for Core's own files: `core_id` and `paired_nodes.json` (mode 600). Keep it on a volume: deleting it gives Core a new `core_id` and every paired Node refuses it until reset (C-24) |
| `WIRESPLOIT_EXPORT_DIR` | `<WIRESPLOIT_DATA_DIR>/sessions` | Folder where each counted session is written as `session.json`, `events.ndjson` and `SHA256SUMS` (C-26). Under the data volume by default, so it is kept across rebuilds |
| `WIRESPLOIT_MDNS` | `on` | `on` advertises `_wiresploit-core._tcp` by mDNS; `off` does not, and each Node needs `CORE_URL` |
| `WIRESPLOIT_API_PORT`, `WIRESPLOIT_EVENTS_PORT` | `8000`, `9880` | The API port and Fluent Bit's HTTP input port, both advertised to Nodes in the mDNS record |
| `WIRESPLOIT_NODES` | empty | Optional `id=http://<pi-host>:8701,...`, only for a Node that cannot reach Core (D-37) |
| `NODE_TIMEOUT_S` | `5` | How long Core waits for one Node to answer |
| `SESSION_SYNC_S` | `5` | How often Core retries ordinary Node orders, observes heartbeat timeouts, stops Nodes still recording an ended session, and counts stopped sessions |
| `REORDER_DELAY_MS` | `0` | Hold before releasing live events; 0 is "show now, fix later" (C-08) |

`WIRESPLOIT_NODE_TOKEN` and `ES_API_KEY` are credentials, and so is every
token in `/data/paired_nodes.json`: only in `.env`, `/data` or the environment.

**Docker and mDNS.** The default `compose.yaml` uses the private Compose
network for the UI, Backend, Fluent Bit and Elasticsearch. Core's API and event
ingest ports are published on the host so configured Nodes can reach them.
The container's own mDNS is off, because its packets cannot leave the
Compose network. To let Nodes find Core by mDNS anyway, run
`python core/backend/tools/advertise_core.py` once while the stack is up: it
reads `core_id` from the Backend and has the host announce
`_wiresploit-core._tcp` with the host's own address. On Linux it writes
`/etc/avahi/services/wiresploit-core.service` for avahi-daemon (needs sudo);
on macOS a launchd agent that runs `dns-sd -R` at login; on Windows a
Startup-folder entry that runs the script windowless with `--run`, which
advertises with Python zeroconf (`pip install zeroconf ifaddr`). `--remove`
stops it, `--status` checks it, and `--run` advertises from the terminal on
any other host. `advertise_core.sh` is a wrapper kept for old instructions. Without it, set `CORE_URL` on each Node. The named
`core-data` volume keeps `core_id` and pairings across rebuilds, so the
service file stays valid.

## Critical constraints

These are load-bearing. Each links to the decision that explains it.

### Session

1. **A Node's failure is its own.** An ordinary failed order on a Node does
   not stop the others; the sync loop retries it every 5 s. A Node missing
   status for 15 s becomes Unreachable, is excluded from that session, and
   returns Online after its session is closed on recovery. If saving the
   running session fails, the Nodes that started are stopped: never leave a
   Node recording a session Core has no record of (C-20).
2. **One open session at a time.** A new setup cancels a `configured` one and
   is refused while one is `running`. A stopped session never starts again
   (C-04).
3. **Saved DUTs are never edited.** There is no `PUT /duts`. Sessions refer to
   a DUT by `dut_id`, so editing one would rewrite every past session (C-01).
4. **The session record is strict.** `wiresploit-session` holds exactly the
   fields in C-03; anything else is refused by Elasticsearch. Nodes and DUT
   details are never copied into it.
5. **DUT voltage is 1.8 to 5.0 V**, the range of the Node's protection
   circuit. Every check reads `VOLTAGE_MIN_V` and `VOLTAGE_MAX_V` in
   `app/config.py`, and it is checked again before a DUT is sent to a Node.
   Don't widen it without the hardware team (C-02).
6. **The session lock.** Setup, Start, Stop, Delete and the sync loop share
   one lock; the sync loop skips a turn rather than wait. Keep every session
   change inside it. Delete is the one exception: its checks run inside the
   lock and mark the session as being deleted, and the delete by query runs
   outside it (C-16).
7. **`event_count` is the ground truth** (C-21). It must equal the
   session's documents in `wiresploit-event`. Only `count_stopped_sessions`
   and `recount_sessions` write it, inside the session lock, and never for a
   session being deleted. Anything that shows a session's number of events
   reads `event_count`; `tools/check_event_counts.py` checks it, read only.
8. **Delete removes events first, then the session record**, and only for a
   completed session (stopped and counted). Never the DUT (C-16).
9. **Stored sessions are read page by page** (C-17). Don't hand the web
   application a whole stored session: an analyst opens several at once. The
   page sort (`timestamp`, `node_id`, `psf.event_id`) must give every event
   one position, or pages skip or repeat events. Filters (and later the
   search) are part of that Elasticsearch query, never applied to the pages
   in the browser (C-18); the web application sends the types turned off
   (`exclude_event_type`). Every tab, the Live tab included, holds at most
   10,000 packets, 2000 behind another tab (C-19). The web application builds
   a cursor from a live packet, so the cursor format (`encode_cursor`) and
   `storedWindow.js` `cursorFor` change together.

### Screens and export

- **Two screens, never merged.** Home (the workspace: Sessions, Nodes, DUTs,
  Analysis Engines, Plugins, Settings) and the session screen (Live timeline,
  Analysis, Injection). The address is the URL hash: `#/` and `#/<page>` for
  Home, `#/session` for the session screen. Home is unreachable while Capture
  runs: its button stays disabled with the title "Stop capture to leave this
  page".
- **Core writes the session exports** (C-26). After a session is counted Core
  writes `session.json`, `events.ndjson` and `SHA256SUMS` to
  `WIRESPLOIT_EXPORT_DIR`, and serves the same files as a zip at
  `GET /sessions/{id}/export`; `GET /sessions/export-folder` names the folder.
  The browser keeps no copy.
- **One word set for Node state:** Online, Ready, Running, Unreachable, in
  every view. Removing a pairing is always "Unpair".
- **A Node's colour** is its LED colour when it has one, otherwise its
  configured colour, in every view.

### Live timeline

10. **Event types are shown through `lib/eventTypes.js` only** (C-22). The
   stored `injection` is labelled "action", and each type has one colour on
   its chip and in the Event column. Never rename the stored value: it is
   the shared event format (D-29) and the filter queries use it.
11. **`POST /ingest` always answers 200.** A non-2xx makes Fluent Bit retry the
   whole batch and duplicates every event in it (C-09).
12. **Only the recording session's events are shown**, matched on `session_id`
   and `dut_id`. `recording_started` is called before the Nodes start, so the
   first events are not refused; events are still taken for 10 s after Stop
   (C-10).
13. **Timestamps are integer nanoseconds.** Parse with `iso_to_ns`, never via
   `datetime` or a float: `datetime` keeps microseconds only, and a double
   holds about 240 ns at epoch scale. Sessions use `date_nanos`.
14. **Fluent Bit's time field is `fluentbit_time`, never `timestamp`.** The
    ingest pipeline removes it; under `timestamp` the strict mapping would
    refuse every event (C-11).
15. **`wiresploit-event` is strict and shared with the Node** (D-29). A new
    top-level event field needs a mapping change agreed with the Node team;
    put Node-specific fields in `psf`.

### Node

16. **`app/node/client.py` is the only code that calls a Node.** Every order
    must be repeatable with the same answer, because Core retries after a
    timeout (D-33). The read timeout is at least 15 s because a capture stop
    waits up to 10 s for pi5la to exit.
17. **Nodes come from their status reports, never from Elasticsearch.**
    Several Cores share one Elasticsearch, so a Node listed from stored
    records would be called by every Core (D-37, C-12).
18. **Capture config rules exist three times on purpose:**
    `app/models/capture.py` with `app/models/decoder_rules.py`,
    `node/agent/capture_plan.py` with `decoder_rules.py`, and
    `frontend/src/features/nodes/lib/captureConfig.js`, so the analyst sees a
    mistake at Save. Change them together (D-34). Protocols, wire types and
    options come from the Node's `sigrok` capability record, its decoder
    catalog; options use sigrok's ids. Until a Node reports it, the built-in
    UART, SPI and I2C (`decoders_builtin.json`, three copies kept equal by
    tests) are used. Save answers 422 when a config does not fit the Node's
    catalog (D-40).
19. **A Node's capture config cannot change while a session runs** (C-13):
    the Node records exactly what came with its Start.

### Search and PSF columns

20. **Search and PSF key discovery are scoped to one session.** Both take the
    `session_id` of the session shown in the Live timeline and match it exactly.
    Never mix events from different sessions.
21. **Search is a case-insensitive substring match** against every event value,
    nested `psf` values included. `GET /sessions/{id}/search` scans at most the
    first 100,000 events in timestamp order and answers `truncated: true` when
    it stops there; the UI reports it. Moving it into Elasticsearch is part of
    the payload search (C-18).
22. **PSF keys come from every stored event of the session**
    (`GET /sessions/{id}/psf-keys`). Nested object keys are flattened into
    dotted paths; an array is one field.
23. **The selected event is one selection.** The details and payload panes show
    the same event whether it was picked in the packet table or in the lane
    view.
24. **Columns and the Lanes/Packets choice live in this browser's local
    storage** (`wiresploit.liveTimeline.preferences`), not in Elasticsearch,
    and are not synced between browsers.

## Hardware safety

Core never drives hardware, but what it accepts reaches the bench. The DUT
voltage range is the Node's protection circuit's limit (C-02). Pi 5 GPIO is
3.3 V and not 5 V tolerant: a DUT is connected only through the Node's buffer
or level shifter, never straight to the Pi. Details in `node/AGENTS.md`.

## File map

| Area | Files | Role |
|---|---|---|
| Wiring | `backend/app/main.py`, `backend/app/config.py` | Services, routers, the sync task; every setting and the voltage range |
| Session | `backend/app/session/` (`router`, `service`, `repository`) | `/duts`, `/sessions`, setup, Start, Stop, sync loop, event count; stored sessions: list, summary, events by page (event-type filter, newest page), event types, delete, search (`/search`), PSF keys (`/psf-keys`) |
| Session models | `backend/app/models/session.py`, `dut.py` | Records, API bodies, strict mappings, voltage check |
| Live timeline | `backend/app/live_timeline/` (`router`, `service`, `reorder_buffer`) | `/ingest`, `/stream` (SSE), `/live/stats`, session filter |
| Event model | `backend/app/models/event.py` | Event fields, `iso_to_ns` |
| Nodes | `backend/app/node/` (`service`, `client`, `directory`, `status_router`, `configuration_*`) | Node states and heartbeat expiry, orders to agents, announced Nodes, status reports, capture configs |
| Node models | `backend/app/models/node.py`, `capture.py`, `node_configuration.py` | Node states, the capture config and its rules |
| Fluent Bit | `backend/tools/fluent-bit/` | Compose file, `fluent-bit.conf`, the ingest pipeline |
| Tests | `backend/tests/` | `test_session_dut.py`, `test_live_timeline.py`, `test_node_agent.py` |
| Dev tools | `backend/tools/` | `dev_with_agents.py`, `watch_stream.py`, `late_demo.py`, `recording_session.py`; `check_event_counts.py` checks every stored event count (read only) |
| UI: session | `frontend/src/features/session/`, `frontend/src/app/homeRoute.js` | Session dialog (the 5 newest DUTs, C-23), Node state list, session API calls; the Sessions page's list and details (`OpenSessionDialog.jsx`), session tabs (`lib/sessionTabs.js`); the Home button, home pages and hash routes (`homeRoute.js`) |
| UI: live timeline | `frontend/src/features/liveTimeline/` | Stream, ordering (`lib/packetOrder.js`), table drawing only visible rows (`lib/virtualRows.js`), stored tab pages (`lib/storedWindow.js`), event-type filter (`lib/eventFilter.js`), event type labels and colours (`lib/eventTypes.js`), details, Lanes and Packets views, PSF column picker |
| UI: Nodes | `frontend/src/features/nodes/` | Nodes panel, Capture channels, settings |

## Documentation

- `core/README.md`: Core and the Node agents, and running it.
- `docs/03_Documentation/Core/`: the Core pages: overview (`index.md`),
  `sessions.md`, `live_timeline.md` and `api.md`. Update them with any change
  to what they describe.
- `docs/03_Documentation/Core/decisions.md`: Core decisions and open questions.
- `docs/proposals/core-node-control/`, `docs/proposals/node-channel-config/`:
  the agreed Core ↔ Node API and channel screen.
- `core/backend/tools/fluent-bit/README.md`: running Fluent Bit and creating
  the ingest pipeline.

## Status

Working and tested: DUTs, sessions from setup to event count, the event
count kept correct (C-21), stored
sessions (list, summary, events by page, delete; C-15 to C-17) with the File
menu, Open session dialog and session tabs in the web application, the
event-type filter in Elasticsearch for live and stored tabs (C-18), the live
timeline, the Node client against the real agent, Node announcements and
status reports, and per-Node capture configs, the Lanes and Packets views, the all-values
search (`/search`), and PSF column discovery (`/psf-keys`).

Not yet:

- A run against a real Pi through Fluent Bit.
- Delete run against the real Elasticsearch. The list, summary and page
  queries were checked against it on 2026-12-08 (read only).
- The session tabs and Open session dialog in a browser against stored
  sessions (unit tests and `vite build` pass).
- The payload search (text or hex) in Elasticsearch (C-18). Today the search
  box calls `/search`, which scans the session's first 100,000 events in the
  Backend (constraint 21).
- The event-type filter, the packet limits and "Jump to newest" (C-19) in a
  browser. Unit tests and `vite build` pass, and the hooks were run against
  a fake Backend; scrolling itself is not tested.
- The Nodes details "Retry connection" action for an Unreachable Node (Q-06).
- Pairing, which replaces the shared token.
- The open questions Q-01 to Q-08 in the decision log.
