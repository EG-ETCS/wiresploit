# Fluent Bit on the Core PC

Fluent Bit runs on the Core PC and receives event documents from Raspberry Pi
Capture Nodes over HTTP. It writes accepted events to Elasticsearch using a
persistent filesystem queue and unlimited output retries. Its future Wiresploit
Core output remains disabled until the Core ingestion interface is defined.

## Deploy

From `core/fluent-bit/` in the repository:

1. Copy `.env.example` to `.env`.
2. Set `ES_HOST`, `ES_PORT`, `ES_TLS` and `ES_INDEX` for Elasticsearch on the
   Core PC. If it requires an API key, set `ES_API_KEY` to the base64-encoded
   value and uncomment `HTTP_API_Key` in `fluent-bit.conf`. Keep `.env` private;
   it is not copied to a Raspberry Pi.
3. Start Fluent Bit:

   ```sh
   docker compose -f compose.yaml up -d
   docker compose -f compose.yaml logs -f fluent-bit
   ```

The Compose file pins `fluent/fluent-bit:5.2.1`. The `fluent-bit-storage`
volume persists input chunks and rejected output chunks across container
restarts. The queue has no configured size limit; monitor available disk space.
Fluent Bit copies chunks it classifies as unrecoverable to `rejected/`. Other
failures stay in the active queue and retry indefinitely, so check Fluent Bit
logs when Elasticsearch rejects records.

Validate the config with the pinned image after creating `.env`:

```sh
docker compose -f compose.yaml run --rm fluent-bit --dry-run \
  -c /fluent-bit/etc/fluent-bit.conf
```

## Configure Nodes

Set the Core PC hostname and exposed port in each Node's `<install_dir>/node.conf`:

```ini
FLUENT_BIT_URL=http://<core-host>:9880/
```

Nodes accept any path, `/` included, and leave routing to Core. The HTTP input
turns the path into the record tag: `/` gets the input's default tag, for
example `http.0`, and a path such as `/wiresploit.events` gets the tag
`wiresploit.events`. The Elasticsearch output uses `Match *`, so every tag is
routed. Keep a catch-all output: Fluent Bit answers 201 for a record whose tag
matches no output and drops it, and the Node then deletes the burst. See
[D-28](../Node/decisions.md#d-28-nodes-send-to-any-fluent-bit-url-core-does-the-routing).
`sr2es` and `pi5la` still refuse a URL without `http://` or `https://` or a
host, or with whitespace, credentials, a query or a fragment. The
environment variable `FLUENT_BIT_URL` overrides `node.conf`;
`pi5la --fluent-bit-url URL` overrides both for one run.

Inside the container the HTTP input listens on port 8888. `compose.yaml` maps
it to the host port `FLUENT_BIT_PORT` from `.env` (default 9880), and Node URLs
use the host port. Restrict that port to the Node network with the Core PC
firewall.

Each HTTP request carries a JSON array of events, normally a whole burst, and
the HTTP input makes one record of each element. The Node exporter splits a
burst into several requests only when one would pass 512 KiB, half the input's
`Buffer_Max_Size` of 1 MiB in `fluent-bit.conf`; keep that buffer at least
twice the Node's `FLUENT_BIT_MAX_REQUEST_BYTES` if either changes. Every event
carries a stable `event_id`, which Fluent Bit uses as Elasticsearch `_id` with
the `index` operation, so a resent batch overwrites the same documents. The
HTTP input acknowledges an accepted request with status 201. The exporter keeps
its `.sr` and `.ndjson` files until every request for a burst gets a successful
response, and sends the whole burst again after any failure.

## Core output

The Core ingestion transport, endpoint, authentication and acknowledgement
behavior are not finalized. `core/fluent-bit/fluent-bit.conf` contains a
commented configurable output example. Leave it disabled until the Core
interface is approved; do not infer an endpoint or payload format.

The implementation files are `core/fluent-bit/compose.yaml`,
`core/fluent-bit/fluent-bit.conf`, and `core/fluent-bit/.env.example`.
