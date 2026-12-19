# Wiresploit Core
  It holds:

- **GUI**: the interface analysts use to see and work with the data.
- **Analysis engines**: the logic that analyzes the captured data.

## What works today

- **Sessions:** DUTs, setup, Start and Stop on every Node, the event count.
  A Node that fails at Start doesn't stop the others, and Core tries it again
  every 5 s.
- **Live timeline:** the recording session's events as they are captured,
  with the event-type filter and "Jump to newest".
- **Stored sessions:** File › Open session, one tab per session read page by
  page, summary, delete.
- **Nodes:** found from their status reports, with per-Node capture configs.

Not done yet: a run with a real Pi through Fluent Bit, the payload search,
and Unreachable / "Retry connection" for a Node.

More in the Core pages under `docs/03_Documentation/Core/`:
[overview](../docs/03_Documentation/Core/index.md),
[sessions](../docs/03_Documentation/Core/sessions.md),
[live timeline](../docs/03_Documentation/Core/live_timeline.md),
[API](../docs/03_Documentation/Core/api.md) and
[decisions](../docs/03_Documentation/Core/decisions.md).

## Core and the Node agents

Core controls each Node through its Node agent (`node/agent/`), over plain HTTP
under `/api/v1` with a shared bearer token (D-33, D-36 in
`docs/03_Documentation/Node/decisions.md`). Each Node gets two JSON objects:

- the **common session config** when a session is confirmed: session name,
  analyst and DUT, the same for every Node;
- its **own capture config** at Start: the channels and buses saved for it in
  the Nodes panel (Save keeps it in Core and checks it; nothing is sent then).

A Node finds Core by mDNS (`_wiresploit-core._tcp`), announces itself, and
shows under "Not paired" in the Nodes panel. Pair it there with the code on its
sticker: Core gives it its own token and an LED colour (D-39, C-24). A paired
Node reports its state to `PUT /api/v1/nodes/{node_id}/status` every 5 s;
nothing needs listing in Core and no address is typed. Where multicast is
blocked, set `CORE_URL=http://<core-host>:8000` in the Node's `node.conf`. A Node
set up by hand with `NODE_TOKEN` still works (D-37).

Core keeps its `core_id` and the paired Nodes in `WIRESPLOIT_DATA_DIR`
(default `/data`, the `core-data` volume in Docker). Start it with
`docker compose up -d --build`. The default stack uses the Compose network and
publishes the API and event-ingest ports for Nodes. For Nodes to find Core by
mDNS, run `python core/backend/tools/advertise_core.py` once after the first
start, on Linux, macOS or Windows; otherwise configure each Node with
`CORE_URL=http://<core-host>:8000`. Open `http://localhost:8080`.
See `core/AGENTS.md`, "Docker and mDNS".

Settings in `backend/.env` (copy `backend/.env.example`):

| Setting | Meaning |
|---|---|
| `WIRESPLOIT_NODES` | Optional. Nodes appear by themselves when they announce (D-39). List here, as `id=http://<pi-host>:8701,...`, only a Node that cannot reach Core |
| `WIRESPLOIT_NODE_TOKEN` | Legacy: the token of a Node set up by hand, as `NODE_TOKEN` in its `node.conf`. Paired Nodes do not need it |
| `WIRESPLOIT_DATA_DIR` | Where `core_id` and `paired_nodes.json` are kept (default `/data`; `.env.example` sets `.dev-data` for a run outside Docker) |
| `WIRESPLOIT_EXPORT_DIR` | Where each counted session is written as `session.json`, `events.ndjson` and `SHA256SUMS` (default `<WIRESPLOIT_DATA_DIR>/sessions`, so it is on the data volume) |
| `WIRESPLOIT_MDNS_INTERFACES` | Optional, comma separated interface names to advertise; default every interface except loopback and docker, br-, veth and virbr ones |
| `WIRESPLOIT_MDNS` | `on` (default) or `off`: advertise Core by mDNS |
| `ES_URL`, `ES_API_KEY` | Elasticsearch for DUTs, sessions and node metadata |

### Try it without a Pi or Elasticsearch

```bash
cd core/backend && python tools/dev_with_agents.py
```

```bash
cd core/frontend && npm install && npm run dev
```

Core runs on 127.0.0.1:8000 with in-memory storage and two real Node agents
(pi-a on 8701, pi-b on 8702) using the fake pi5la. The agents start unpaired
and print their pairing codes: in the Nodes panel, pair each one under "Not
paired" with its code. Then the gear or a click on a Node opens Node settings:
set the role and channels, Save, then Configure session, Start and Stop.

Tests: `cd core/backend && pytest` (`tests/test_node_agent.py` runs Core
against the real agent) and `cd core/frontend && npm test`.
