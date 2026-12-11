# Sessions

A session is one recording of one DUT. The analyst sets it up, starts capture
on every Node, stops it, and can open it again later. Core stores the session
in Elasticsearch (`wiresploit-session`); the events themselves are in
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
| 3. Set up | Configure session: picks or adds a DUT, names the session, enters the analyst name, confirms | Saves the session as `configured` and sends the common session config to every Node. Node state: Online → Ready |
| 4. Start | Start capture | Sends each Node its own capture config. The live timeline opens for this session. Session `running`; Node state: Recording |
| 5. Recording | Watches the live timeline | Fluent Bit stores every event and passes a copy to the live timeline |
| 6. Stop | Stop capture | Sends Stop to every Node of the session. Session `stopped`. The live timeline still takes late events for 10 s (C-10) |
| 7. Count | Nothing to do | About 12 s after Stop, saves the number of stored events (`event_count`). The session can now be opened from File › Open session. Core keeps the number correct afterwards (C-21) |

A session can be set up before any Node is connected (C-05): each Node gets the
session when it connects. Start needs at least one known Node.

### Session states

| State | Meaning |
|---|---|
| `configured` | Set up and sent to the Nodes; not started |
| `running` | Recording |
| `stopped` | Recorded. Its event count is added about 12 s after Stop |
| `cancelled` | Set up and never started; a new setup replaced it |

There is one open session at a time (C-04). A new setup cancels a `configured`
session, and is refused while one is `running`. A stopped session never
starts again: set up a new one.

### Node states

| State | Meaning |
|---|---|
| Online | Known to Core; has no session yet, or its last session ended |
| Ready | Took the session config of the open session |
| Recording | Took Start for the session and records |
| Error | The last order failed; the Node's error says why |

## When a Node fails

Each Node records on its own, so a Node's failure is its own (C-20).

- **At Start**, a Node that is unreachable, refuses the session or can't start
  Capture shows as Error. The other Nodes record. The session starts even if
  every Node failed.
- **While the session records**, Core tries every Node that isn't recording it
  again every 5 s (`SESSION_SYNC_S`). It sends the session config if the Node
  lacks it, then Start. A Node that failed, was unreachable, or connected after
  Start joins the recording this way.
- **At Stop**, Core sends Stop to every Node of the session and records the
  session as stopped even if a Node doesn't answer. A Node that later reports
  it is still recording a session that is over is stopped by the same 5 s
  loop.
- **If Elasticsearch can't save the running session**, the Nodes that started
  are stopped again: a Node never records a session Core has no record of.

These retries run outside the session lock, so a Node that doesn't answer
never holds up the analyst's Start or Stop.

!!! note "Coming next"
    An Unreachable state after 15 s without a status report, and a "Retry
    connection" button in a Node's details for the analyst to try at once
    instead of waiting for the next 5 s retry. See Q-06 and Q-07 in the
    [decisions](decisions.md#open-questions).

## The event count

A session's `event_count` in `wiresploit-session` is the number of its events
that everything uses: the Open session dialog and the Delete confirmation show
it. It always means the number of documents in `wiresploit-event` with the
session's `session_id`, copies of a resent event included (C-21).

Events can reach Elasticsearch after the first count, so Core corrects it:

| When | What Core does |
|---|---|
| About 12 s after Stop | First count. The session becomes completed |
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

File › Open session lists every completed session in the database: stopped
and counted, newest first, up to 1000, each with its DUT (C-15). The list holds
every session in the shared Elasticsearch, whoever recorded it.

- An opened session shows in its own tab along the bottom of the live
  timeline, after the Live tab. Its packets never mix with live ones.
- The tab reads the session page by page, 2000 events at a time, as the
  analyst scrolls (C-17). See [Live timeline](live_timeline.md#session-tabs).
- The session summary shows the Nodes and buses that recorded it and its
  decode errors, worked out from its events (Nodes are never stored).
- Values Core doesn't have yet (serial, firmware, DUT profile, Blocks and
  others) show as a dash, and Export is disabled, so the gaps stay visible.
- Open tabs are kept across a page reload.

### Delete

Delete removes a completed session and all its events, never its DUT (C-16).
The web application asks for confirmation first.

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
| `SESSION_SYNC_S` | `5` | How often Core retries Nodes not recording the open session, stops Nodes still recording an ended one, and counts stopped sessions |
| `NODE_TIMEOUT_S` | `5` | How long Core waits for one Node to answer |
| `ES_URL`, `ES_API_KEY` | `http://localhost:9200`, none | Elasticsearch for DUTs, sessions and the event count. The key is a credential: only in `.env` or the environment |
