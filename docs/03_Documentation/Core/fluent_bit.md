# Fluent Bit on the Core PC

Fluent Bit runs on the Core PC and receives event documents from Raspberry Pi
Capture Nodes over HTTP. It writes accepted events to Elasticsearch using a
persistent filesystem queue and unlimited output retries. Its future Wiresploit
Core output remains disabled until the Core ingestion interface is defined.

## Deploy

From `core/fluent-bit/` in the repository:

1. Copy `.env.example` to `.env`.
2. Set `ES_HOST`, `ES_PORT`, `ES_TLS` and `ES_INDEX` (`wiresploit-event`, see
   [Index mapping](#index-mapping)) for Elasticsearch on the Core PC. If it
   requires an API key, set `ES_API_KEY` to the base64-encoded value and
   uncomment `HTTP_API_Key` in `fluent-bit.conf`. Keep `.env` private; it is
   not copied to a Raspberry Pi.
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
twice the Node's `FLUENT_BIT_MAX_REQUEST_BYTES` if either changes. The HTTP
input acknowledges an accepted request with status 201. The exporter keeps its
`.sr` and `.ndjson` files until every request for a burst gets a successful
response, and sends the whole burst again after any failure.

## Resends and duplicates

The Elasticsearch output in `fluent-bit.conf` has no `Id_Key`, so
Elasticsearch generates each document's `_id`. `event_id` is not a top-level
field: it is `psf.event_id`, inside the flattened `psf`, and it stays out of the
strict mapping
([D-29](../Node/decisions.md#d-29-event-identity-fields-and-event_id-inside-psf)).
`Write_Operation create` matches the running Core; with generated IDs it
behaves like `index`, since every record is a new document.

The trade-off is that a resent event is stored again. A Node sends a whole
burst again after any failed request, so events Fluent Bit had already
accepted, for example from the first request of a split burst, reach
Elasticsearch twice. Fluent Bit's own retries can do the same when it resends a
chunk that Elasticsearch had partly stored. Every copy of an event has the same
`psf.event_id`: `sr2es` computes it as the SHA-256 of the canonical document
without `psf.event_id`, so the same capture always gives the same value.
Duplicates can be found with a `terms` aggregation on `psf.event_id` with
`min_doc_count` 2.

## Index mapping

`ES_INDEX` is `wiresploit-event`. Its mapping is `dynamic: strict`, and it is
the contract Nodes write to. Every event has these top-level fields, in this
order:

| Field | Type | Holds |
|---|---|---|
| `timestamp` | `date_nanos` | When the message's first bit was sampled, UTC |
| `node_id` | `keyword` | The Node that captured it (`NODE_NAME`) |
| `session_id` | `keyword` | The capture session: the monitor folder's name, or the capture file's name |
| `dut_id` | `keyword` | The device under test (`DUT_ID`); left out when none is set |
| `event_type` | `keyword` | `onboard` |
| `protocol` | `keyword` | `UART`, `RAW` |
| `duration` | `long` | Nanoseconds from the first bit to the last |
| `length_bytes` | `long` | Bytes in the message |
| `payload_hex` | `wildcard` | The message's bytes as lowercase hex, UART only |
| `psf` | `flattened` | Protocol-specific fields, with `psf.event_id` last |

A strict mapping rejects a document with any other top-level field, with
`strict_dynamic_mapping_exception`. Events with a top-level `event_id` were
rejected this way. A new top-level field needs a mapping change on Core before
any Node sends it; a new key inside `psf` needs none. The Node side of these
fields is described in the
[capture guide](../Node/capture_guide.md#the-document).

Values inside a flattened field are indexed as keywords, so a numeric `psf`
value such as `psf.baud_rate` compares as a string: range queries and sorting
on it are lexicographic, and `"9600"` sorts after `"115200"`.

## Core output

The Core ingestion transport, endpoint, authentication and acknowledgement
behavior are not finalized. `core/fluent-bit/fluent-bit.conf` contains a
commented configurable output example. Leave it disabled until the Core
interface is approved; do not infer an endpoint or payload format.

The implementation files are `core/fluent-bit/compose.yaml`,
`core/fluent-bit/fluent-bit.conf`, and `core/fluent-bit/.env.example`.
