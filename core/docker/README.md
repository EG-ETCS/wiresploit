# Core in Docker

Runs the whole Core on one machine with one command: Elasticsearch, Kibana,
Fluent Bit, the Backend and the web application. Defined in
`core/docker-compose.yml`. The Node is not part of it.

## Start

```bash
cd core
cp .env.example .env            # set WIRESPLOIT_NODE_TOKEN (NODE_TOKEN in each node.conf)
docker compose up -d --build
```

| Service | URL | Used by |
|---|---|---|
| Web application | http://localhost:8080 | the analyst |
| Backend | http://<core-host>:8000 | each Node's `CORE_URL` |
| Fluent Bit | http://<core-host>:9880/ | each Node's `FLUENT_BIT_URL` |
| Kibana | http://localhost:5601 | browsing the indices |
| Elasticsearch | http://localhost:9200 | this machine only |

## Indices

`es-init` runs once at every start, before the Backend and Fluent Bit. It
creates what is missing and keeps what exists, data included:

- `wiresploit-event`, strict mapping from `elasticsearch/wiresploit-event.json`
  (the table in the Node capture guide, D-29)
- `wiresploit-dut`, `wiresploit-session`, `wiresploit-node`, with the
  Backend's own mappings from `backend/app/models/`
- the ingest pipeline `wiresploit-event-drop-fluentbit-time`, from
  `backend/tools/fluent-bit/es-pipeline.json` (C-11)

Data lives in the `es-data` volume. `docker compose down` keeps it;
`docker compose down -v` deletes it.

## Files

| File | What |
|---|---|
| `../docker-compose.yml` | The stack |
| `../.env.example` | Token, optional `WIRESPLOIT_NODES`, versions, heap |
| `../backend/Dockerfile` | Backend image, also used by `es-init` |
| `elasticsearch/init_indices.py` | Creates missing indices and the pipeline |
| `elasticsearch/wiresploit-event.json` | The event index mapping |
| `fluent-bit/fluent-bit.conf` | Fluent Bit with the compose hosts, `Match *` |
| `nginx/wiresploit.conf` | Web application nginx; replaces `frontend/nginx.conf` in the container |

## Notes

- Security is off in Elasticsearch and Kibana: a local Core only.
- The web application's injection pages answer 503: the injection backend is
  not in this repo.
- `Match *` in Fluent Bit routes every URL path, as D-28 asks (Q-05).
- Ports 8000 and 9880 must be reachable from the Nodes.
