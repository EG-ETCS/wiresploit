# Core: Node details, Unreachable and "Retry connection"

Date: 2026-12-10. Status: on hold. The user paused it on 2026-12-10; waiting
for the choice between options A and B below, and for approval of the web
application changes. Open questions Q-06 and Q-07 in
`docs/03_Documentation/Core/decisions.md`.

## Why

With per-Node failures (C-20), a Node can be in Error while the others record.
The analyst needs to see which Node has gone quiet, since when, and to try it
again at once instead of waiting for the next 5 s retry.

## Goals

- A Node details dialog (from the user's mockup): rows **State**, **Hardware
  ID**, **Role**, **Port**, **Link**, **Firmware**, **Last seen**, and the
  buttons **Retry connection** and **Close**.
- **Unreachable after 15 s** without a status report (D-33). The Node agent
  reports every 5 s, so that is 3 missed reports.
- A Node **stays Unreachable until its next status report**, which then sets
  the state it carries (Online, Ready, Recording or Error). The user's rule.
- **Retry connection** sends the session config and Start to that one Node at
  once, when a session is recording.

## Non-goals

- **No change in `node/` or in `core/backend/app/node/`**. Both are off limits
  for this work.
- No new fields from the Node agent. Port, Link and a real hardware ID would
  need the Node team.

## Design

What Core has today, per row:

| Row | Source | Today |
|---|---|---|
| State | `GET /sessions/current`, `GET /nodes/{id}` | Yes |
| Hardware ID | The Node's name (`NODE_NAME`) | Only the name; no hardware ID exists |
| Role | Nodes panel | Yes |
| Port, Link | `GET /nodes/{id}` | Asked for, but the agent does not send them: usually empty |
| Firmware | The agent's `version` from `GET /api/v1/node` | Can be shown |
| Last seen | Each status report's time | Not kept: the agent sends `sent_at`, Core drops it |

- **Retry connection:** a new endpoint in `app/session/`, using the orders
  `app/node/` already offers (`send_session`, `start`). No `app/node/` change.
- **Last seen and Unreachable**, two options:
  - **A.** Change `app/node/service.py` to keep each report's time and answer
    Unreachable after 15 s. Simplest, but edits `app/node/`.
  - **B. (recommended)** A new module outside `app/node/`, for example
    `app/session/node_presence.py`, connected in `app/main.py`. Every status
    report passes through it first; it notes the time and hands the report on
    unchanged. `/sessions/current` adds `last_seen` and `unreachable` per
    Node. No file in `app/node/` changes. It depends on how reports are handed
    over: if that changes, B needs adjusting (tests would show it).
- **Web application** (needs the user's approval first): a new
  `components/NodeDetailsDialog.jsx` built on `NodeDialog.jsx`, plus
  `NodeList.jsx` (open on click, the Unreachable card), `api.js` (the retry),
  `lib/nodeConfig.js` and `nodes.css`.

## Approaches

1. Option B: Core notes report times beside `app/node/`. Recommended.
2. Option A: inside `app/node/`. Against the rule that `app/node/` is not
   changed.

## Left to the builder

- The Node settings dialog merged on 2026-12-08
  (`2026-12-08-node-settings-panel-design.md`) already has an Overview tab and
  a "Not heard from" box, and says Core does not send a "last heard" time yet.
  The details and Last seen may belong in that Overview tab rather than in a
  separate dialog: decide with the Node settings dialog's owner.
- The retry and the stop of a Node that missed its Stop are to be agreed with
  the Node team (Q-07).
