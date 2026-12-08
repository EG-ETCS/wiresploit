# Wiresploit Core
  It holds:

- **GUI**: the interface analysts use to see and work with the data.
- **Analysis engines**: the logic that analyzes the captured data.

## Core and the Node agents

Core controls each Node through its Node agent (`node/agent/`), over plain HTTP
under `/api/v1` with a shared bearer token (D-33, D-36 in
`docs/03_Documentation/Node/decisions.md`). Each Node gets two JSON objects:

- the **common session config** when a session is confirmed: session name,
  analyst and DUT, the same for every Node;
- its **own capture config** at Start: the channels and buses saved for it in
  the Nodes panel (Save keeps it in Core and checks it; nothing is sent then).

The agents report their state to `PUT /api/v1/nodes/{node_id}/status`. The
first report adds the Node under its `NODE_NAME` (D-37), so on a Pi set
`CORE_URL=http://<core-host>:8000` and `NODE_TOKEN` in `node.conf`; nothing
needs listing in Core.

Settings in `backend/.env` (copy `backend/.env.example`):

| Setting | Meaning |
|---|---|
| `WIRESPLOIT_NODES` | Optional. Nodes appear by themselves when their agent sends its status to this Core (D-37). List here, as `id=http://<pi-host>:8701,...`, only a Node that cannot reach Core |
| `WIRESPLOIT_NODE_TOKEN` | The token every Node has as `NODE_TOKEN` in its `node.conf` |
| `ES_URL`, `ES_API_KEY` | Elasticsearch for DUTs, sessions and node metadata |

### Try it without a Pi or Elasticsearch

```bash
cd core/backend && python tools/dev_with_agents.py
```

```bash
cd core/frontend && npm install && npm run dev
```

Core runs on 127.0.0.1:8000 with in-memory storage and two real Node agents
(pi-a on 8701, pi-b on 8702) using the fake pi5la. In the Nodes panel, the
gear or a click on a Node opens Node settings: set the role and channels, Save,
then Configure session, Start and Stop.

Tests: `cd core/backend && pytest` (`tests/test_node_agent.py` runs Core
against the real agent) and `cd core/frontend && npm test`.
