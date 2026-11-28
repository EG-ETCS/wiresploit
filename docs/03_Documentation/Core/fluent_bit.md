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
FLUENT_BIT_URL=http://<core-host>:8888/wiresploit.events
```

The path `wiresploit.events` becomes the Fluent Bit tag and matches the
Elasticsearch output. The environment variable `FLUENT_BIT_URL` overrides
`node.conf`; `pi5la --fluent-bit-url URL` overrides both for one run. Restrict
the exposed port to the Node network with the Core PC firewall.

Each HTTP request carries one JSON event with a stable `event_id`. Fluent Bit
uses that field as Elasticsearch `_id` with the `index` operation, making
retries idempotent. The HTTP input acknowledges accepted records with status
201. The exporter keeps its `.sr` and `.ndjson` files until all events in a
burst receive a successful response.

## Core output

The Core ingestion transport, endpoint, authentication and acknowledgement
behavior are not finalized. `core/fluent-bit/fluent-bit.conf` contains a
commented configurable output example. Leave it disabled until the Core
interface is approved; do not infer an endpoint or payload format.

The implementation files are `core/fluent-bit/compose.yaml`,
`core/fluent-bit/fluent-bit.conf`, and `core/fluent-bit/.env.example`.
