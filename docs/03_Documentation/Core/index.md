# Core

Wiresploit Core is the central system the analyst works in. It has two parts:

- The **Backend** (`core/backend/`, FastAPI) holds the rules. It controls every
  Node through its Node agent, stores DUTs and sessions in Elasticsearch, and
  passes live events to the web application.
- The **web application** (`core/frontend/`, React and Vite) is what the
  analyst uses: the session setup, the Nodes panel, and the live timeline with
  its session tabs.

These pages cover the three parts of Core that work today: the **session**,
the **live timeline**, and the **Nodes** as Core sees them. Analysis and
injection are future work.

## Pages

| Page | What it covers |
|---|---|
| [Sessions](sessions.md) | DUTs, setting up, starting and stopping a session, what happens when a Node fails, stored sessions, delete |
| [Live timeline](live_timeline.md) | How events reach the screen, the event-type filter, session tabs, how many packets each tab holds |
| [API](api.md) | Every Backend endpoint, with its parameters and answers |
| [Decisions](decisions.md) | Technical decisions (C-NN) and the questions still open (Q-NN) |

For running Core, see `core/README.md`. For agents and developers,
`core/AGENTS.md` has the build commands, the critical constraints and the
file map.

## How it fits together

```
 Node (Pi)                      Core PC
 ─────────                      ───────────────────────────────────────────────
 Node agent ◀──── orders ────── Backend ◀──── REST ────── web application
     │       ───── status ────▶    ▲   ──── SSE /stream ─▶       │
     │                             │                              │
 pi5la → sr2es ──▶ Fluent Bit ─────┤ POST /ingest                 │
                       │           │                              │
                       └─────────▶ Elasticsearch ◀── pages ───────┘
                                   wiresploit-event   (through the Backend)
```

- The Backend sends each Node two JSON objects: the common session config when
  a session is confirmed, and the Node's own capture config at Start (D-36).
- Each Node agent sends its status to the Backend every 5 s. The first report
  adds the Node, so Nodes don't need listing in Core (D-37).
- Fluent Bit on the Core PC writes every event to `wiresploit-event` and sends a
  copy to the Backend, which streams the recording session's events to the
  web application.
- Stored sessions are read back from Elasticsearch page by page.

## What works today

Working and tested with unit tests (`pytest`, `npm test`):

- DUTs: add, list, pick; saved DUTs are read-only.
- Sessions from setup to event count, with one open session at a time.
- The stored event count kept equal to the events in Elasticsearch: corrected
  on late events and every 60 s (C-21).
- Per-Node failures: a Node that fails at Start doesn't stop the others, the
  session starts even if every Node failed, and Core tries the Node again
  every 5 s (C-20).
- The live timeline, for the recording session only.
- Stored sessions: File › Open session, session tabs, summary, events by page,
  the event-type filter in Elasticsearch, delete.
- Per-tab packet limits and "Jump to newest" on the Live tab (C-19).
- The Node client against the real Node agent, Node announcements, status
  reports and per-Node capture configs.

Not done yet:

- A run against a real Pi through Fluent Bit.
- Delete against the real Elasticsearch. The list, summary and page queries
  were checked against it, read only, on 2026-12-08.
- The tabs, filter and limits in a browser against stored sessions. Unit tests
  and `vite build` pass.
- The payload search (text or hex) in Elasticsearch (C-18).
- Unreachable after 15 s without a status report, and the analyst's "Retry
  connection" for an Unreachable Node (Q-06).
- Pairing, which replaces the shared Node token.
