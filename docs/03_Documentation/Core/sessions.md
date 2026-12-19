# Sessions

A session is one configured capture of one DUT. Opening it prepares Nodes in
Ready without starting Capture. Capture can be stopped and restarted while the
session remains open; closing the session returns its Nodes to Online. Core
stores the session in Elasticsearch (`wiresploit-session`); events are in
`wiresploit-event`, written by Fluent Bit.

## DUTs

A DUT (Device Under Test) is the device the Nodes are attached to. The analyst
picks a saved DUT or adds a new one in the session setup. The setup lists only
the 5 newest saved DUTs; every DUT stays stored in `wiresploit-dut`.

- Core makes the DUT ID. A saved DUT is never edited: sessions refer to it by
  `dut_id`, so editing it would change every past session (C-01). To change a
  DUT, add a new one.
- The DUT voltage is a number from 1.8 to 5.0 V, the range of the Node's
  protection circuit (C-02). It is checked again before the DUT is sent to a
  Node.

## How a session runs

| Step | The analyst | Core |
|---|---|---|
| 1. Nodes appear | Nothing to do | Each Node agent sends its status every 5 s. The first report adds the Node (D-37) |
| 2. Configure Nodes | Saves each Node's channels and buses in the Nodes panel | Checks the capture config and keeps it in memory. Nothing is sent to the Node yet (C-13) |
| 3. Open session | Configure session: picks or adds a DUT, names the session, enters the analyst name, confirms | Saves as `configured` and sends the common config. Node state: Online → Ready |
| 4. Start Capture | Start capture | Sends each Node its own capture config. The live timeline opens for this session. Session `running`; Node state: Ready → Recording |
| 5. Recording | Watches the live timeline | Fluent Bit stores every event and passes a copy to the live timeline |
| 6. Pause Capture | Stop capture | Stops Capture and leaves the session open. Node state: Recording → Ready. Capture can be started again |
| 7. Close session | Close session | Stops Capture if needed, closes each Node session and returns Nodes to Online. The live timeline still takes late events for 10 s (C-10) |
| 8. Count | Nothing to do | About 12 s after closing, saves the number of stored events (`event_count`). The session can now be opened from the Sessions page on home. Core keeps the number correct afterwards (C-21) |

A session can be set up before any Node is connected (C-05): each Node gets the
session when it connects. Start needs at least one known Node.

### Session states

| State | Meaning |
|---|---|
| `configured` | Session open; Nodes are Ready when they have accepted its config. Capture may not have started yet or may be paused |
| `running` | Recording |
| `stopped` | Closed. Its event count is added about 12 s after Close session |
| `cancelled` | Set up and never started; a new setup replaced it |

There is one open session at a time (C-04). A new setup cancels a `configured`
session, and is refused while one is `running`. A stopped session never
starts again: set up a new one.

### Node states

| State | Meaning |
|---|---|
| Online | Paired, reporting status, and has no open session |
| Ready | Session is open; Capture is stopped and may be started or restarted |
| Recording | Capture is running |
| Unreachable | Core has received no status for 15 s. The Node closes its session; after recovery it is Online |
| Error | The last order failed; the Node's error says why |

## When a Node fails

Each Node records on its own, so a Node's failure is its own (C-20).

- **At Start**, a Node that refuses the session or can't start Capture shows
  as Error; the other Nodes can record.
- **While the session is open**, Core retries ordinary failed orders every 5 s
  (`SESSION_SYNC_S`). If a Node misses status for 15 s, Core marks it
  Unreachable and excludes it from that session. The Node agent stops Capture
  and closes its session after three failed status sends. On recovery, Core
  closes any session the Node still reports, marks it Online, and does not
  automatically resume it in the same session. Open a new session for it to
  participate again.
- **At Pause Capture**, Core stops Capture and keeps the Node session open in
  Ready. At **Close session**, Core stops Capture if needed, closes the Node
  session and records the Core session as stopped. A Node that does not answer
  may need attention when it reconnects.
- **If Elasticsearch can't save the running session**, the Nodes that started
  are stopped again: a Node never records a session Core has no record of.

These retries run outside the session lock, so a Node that doesn't answer
never holds up the analyst's Start, Pause or Close.

The Node details "Retry connection" button remains open work (Q-06). See the
[decisions](decisions.md#open-questions).

## The event count

A session's `event_count` in `wiresploit-session` is the number of its events
that everything uses: the Sessions page and the Delete confirmation show
it. It always means the number of documents in `wiresploit-event` with the
session's `session_id`, copies of a resent event included (C-21).

Events can reach Elasticsearch after the first count, so Core corrects it:

| When | What Core does |
|---|---|
| About 12 s after Close session | First count. The session becomes completed |
| A late event reaches `/ingest` | Counts that session again 2 s later and saves the new number |
| Every 60 s, and when Core starts | Counts every completed session in one query and saves the ones that differ |

To check that every stored count is right, from `core/backend/` (read only):

```bash
set -a; . ./.env; set +a
python tools/check_event_counts.py
```

It prints each session's stored count next to its events in Elasticsearch,
and exits with 1 if any differs.

## Stored sessions

The Sessions page on home lists every completed session in the database: stopped
and counted, newest first, up to 1000, each with its DUT (C-15). The list holds
every session in the shared Elasticsearch, whoever recorded it.

- An opened session shows in its own tab along the bottom of the live
  timeline, after the Live tab. Its packets never mix with live ones.
- The tab reads the session page by page, 2000 events at a time, as the
  analyst scrolls (C-17). See [Live timeline](live_timeline.md#session-tabs).
- The session summary shows the Nodes and buses that recorded it and its
  decode errors, worked out from its events (Nodes are never stored).
- Values Core doesn't have yet (serial, firmware, DUT profile, Blocks and
  others) are listed on one "Not recorded yet: ..." line, so the gaps stay
  visible. Download fetches a zip of the session's export folder from Core
  (C-26); Core writes the folder on demand if it is missing.
- Open tabs are kept across a page reload.

### Delete

Delete removes a completed session and all its events, never its DUT (C-16).
The web application asks for confirmation first. The session's export folder is
kept (C-26, Q-09).

- The events are deleted first, then the session record. A delete that fails
  part way leaves the session listed, and it can be tried again.
- Delete is refused (409) while the session is recording or set up, or stopped
  and not yet counted, and while another delete of it is running.
- A large session can take up to 120 s. Setup, Start and Stop are not blocked
  meanwhile.

## Settings

Set in `core/backend/.env`; `app/config.py` documents each one.

| Setting | Default | Meaning |
|---|---|---|
| `SESSION_SYNC_S` | `5` | How often Core retries ordinary Node orders, observes heartbeat timeouts, stops Nodes still recording an ended session, and counts stopped sessions |
| `NODE_TIMEOUT_S` | `5` | How long Core waits for one Node to answer |
| `ES_URL`, `ES_API_KEY` | `http://localhost:9200`, none | Elasticsearch for DUTs, sessions and the event count. The key is a credential: only in `.env` or the environment |
| `WIRESPLOIT_EXPORT_DIR` | `<WIRESPLOIT_DATA_DIR>/sessions` | Folder where Core writes each counted session as `session.json`, `events.ndjson` and `SHA256SUMS` (C-26) |
