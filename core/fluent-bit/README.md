# Fluent Bit on the Core PC

This deployment runs Fluent Bit 5.2.1 on the Core PC. Raspberry Pi Nodes send
each burst's events as one JSON array per HTTP request to the HTTP input, split
into several requests only above 512 KiB; the input makes one record of each
element. Fluent Bit writes accepted events to Elasticsearch and retains failed
output chunks in a persistent filesystem volume while retrying.

## Configure

From this folder, copy `.env.example` to `.env` and set `ES_HOST`, `ES_PORT`,
`ES_TLS` and `ES_INDEX` (`wiresploit-event`, see [Index mapping](#index-mapping))
for the Elasticsearch service reachable from the Core PC. If it requires an API
key, set `ES_API_KEY` to the base64-encoded key and uncomment `HTTP_API_Key` in
`fluent-bit.conf`. Keep `.env` private; do not copy it to Nodes.

Start and inspect Fluent Bit:

```sh
docker compose -f compose.yaml up -d
docker compose -f compose.yaml logs -f fluent-bit
```

The named `fluent-bit-storage` volume holds the filesystem queue and rejected
chunks across container restarts. Do not remove that volume while it contains
events awaiting delivery. The filesystem is not size-capped by this
configuration; monitor free disk space and the `rejected/` directory.

On each Pi, set `FLUENT_BIT_URL` in `<install_dir>/node.conf` to the Core PC's
reachable hostname and the exposed port:

```ini
FLUENT_BIT_URL=http://<core-host>:9880/
```

The environment variable `FLUENT_BIT_URL` overrides the value in `node.conf`,
and `pi5la --fluent-bit-url URL` overrides both. Nodes accept any path. The
HTTP input turns the path into the record tag: `/` gets the input's default
tag, for example `http.0`, and a path such as `/wiresploit.events` gets the
tag `wiresploit.events`. Routing is done here, not on the Node. The
Elasticsearch output uses `Match *`, so every tag is routed.

Keep a catch-all output. Fluent Bit answers 201 for a record whose tag matches
no output and then drops it, and the Node deletes the burst after a 201. If you
narrow `Match`, make sure the outputs still cover every tag a Node can send.

Inside the container the HTTP input listens on port 8888. `compose.yaml` maps
it to the host port `FLUENT_BIT_PORT` (default 9880), and Node URLs use the
host port. Restrict that port to the Node network using the Core PC's firewall.

## Validate the configuration

After creating `.env`, ask the pinned image to parse the configuration without
starting output delivery:

```sh
docker compose -f compose.yaml run --rm fluent-bit --dry-run \
  -c /fluent-bit/etc/fluent-bit.conf
```

`Buffer_Max_Size 1M` on the HTTP input is twice the largest request a Node
sends (`FLUENT_BIT_MAX_REQUEST_BYTES`, 512 KiB). Keep that margin if either
value changes.

`Retry_Limit False`, full filesystem synchronization and the persistent volume
cover transient output failures and restarts. Fluent Bit copies chunks it
classifies as unrecoverable to the `rejected/` directory. Other failures stay
in the filesystem queue and retry indefinitely, so check Fluent Bit logs and
monitor disk capacity when Elasticsearch rejects records.

## Resends and duplicates

The Elasticsearch output has no `Id_Key`, so Elasticsearch generates each
document's `_id`. `event_id` is not a top-level field: it is `psf.event_id`,
inside the flattened `psf`, and it stays out of the strict mapping below.
`Write_Operation create` matches the running Core; with generated IDs it
behaves like `index`, since every record is a new document.

The trade-off is that a resent event is stored again. A Node sends a whole
burst again after any failed request, so events Fluent Bit had already
accepted, for example from the first request of a split burst, reach
Elasticsearch twice. Fluent Bit's own retries can do the same when it resends a
chunk that Elasticsearch had partly stored. Every copy of an event has the same
`psf.event_id`, so duplicates can be found with a `terms` aggregation on
`psf.event_id` with `min_doc_count` 2, and removed or ignored on Core.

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
any Node sends it; a new key inside `psf` needs none.

Values inside a flattened field are indexed as keywords, so a numeric `psf`
value such as `psf.baud_rate` compares as a string: range queries and sorting
on it are lexicographic, and `"9600"` sorts after `"115200"`.

## Core output

Wiresploit Core's ingestion transport and acknowledgement contract are not
defined. The Core output is therefore disabled in `fluent-bit.conf`; its
commented section shows the settings that must be supplied after that contract
is agreed. Do not enable it by guessing a URI, payload format or authentication
scheme.
