# Core: a Node's failure is its own

Date: 2026-12-09. Status: built, merged into `node-core-integration-1` on
2026-12-10. Decision C-20 (replaces C-06) in
`docs/03_Documentation/Core/decisions.md`.

## Why

Start was all or nothing (C-06): if one Node failed, every Node was stopped
again. Each Node records on its own (D-33), so one broken or unreachable Node
cancelled the recording of all the others.

## Goals

- A Node that fails at Start (unreachable, refused, Capture failed) shows as
  Error and **does not stop the others**.
- The session starts **even if every Node is unreachable**.
- Core **tries a failed Node again** automatically, every 5 s or less, and the
  Node joins the recording when it answers.
- A Node never records a session Core has no record of.

## Non-goals

- No "Retry connection" button and no Unreachable state after 15 s yet. They
  are designed separately (`2026-12-10-core-node-details-design.md`, on hold).
- No change to the Node agent (`node/`) or to `core/backend/app/node/`.

## Design

- **Start:** Core sends the session config to the Nodes that lack it, then
  Start to each Node that is ready. It saves the session as running even when
  some or all failed. Start is refused only when Core knows no Node at all.
- **The sync loop** (`SESSION_SYNC_S`, 5 s), while the session records, sends
  the session config (if missing) and Start again to every known Node that is
  not recording it. A Node that failed, was unreachable, or connected after
  Start joins this way. These orders go out **outside the session lock**, so a
  Node that does not answer never holds up the analyst's Start or Stop.
- **Joining after Stop:** if the session was stopped while a Node was being
  started, the Node is stopped again at once.
- **Stop:** goes to every Node of the session and is recorded even if a Node
  does not answer. A Node that later reports it is still recording a session
  that is over is stopped by the sync loop.
- **Saving fails:** if Elasticsearch can't save the running session, the Nodes
  that started are stopped again.

## Approaches

1. **Per-Node failure with automatic retry.** Chosen by the user: "if one
   node is broken, we are not going to stop all".
2. All or nothing (C-06). Replaced: a recording missing one Node looked
   complete but was not, and one Node blocked every recording.

## Left to the builder

- The retry and the stop of a Node that missed its Stop are still to be agreed
  with the Node team (Q-07).
- Tested against the real Node agent with a third Node on a closed port: Start
  went ahead, the Node showed Error, then joined within 8 s once its agent
  started, and was stopped with the others.
