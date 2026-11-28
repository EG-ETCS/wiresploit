# Fluent Bit on the Core PC

This deployment runs Fluent Bit 5.2.1 on the Core PC. Raspberry Pi Nodes send
each burst's events as one JSON array per HTTP request to the HTTP input, split
into several requests only above 512 KiB; the input makes one record of each
element. Fluent Bit writes accepted events to Elasticsearch and retains failed
output chunks in a persistent filesystem volume while retrying.

## Configure

From this folder, copy `.env.example` to `.env` and set `ES_HOST`, `ES_PORT`,
`ES_TLS` and `ES_INDEX` for the Elasticsearch service reachable from the Core
PC. If it requires an API key, set `ES_API_KEY` to the base64-encoded key and
uncomment `HTTP_API_Key` in `fluent-bit.conf`. Keep `.env` private; do not copy
it to Nodes.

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

The Fluent Bit output uses `event_id` as Elasticsearch `_id` with the `index`
operation. A Node that resends a burst after a failed request therefore
replaces the same documents instead of creating duplicates. `Retry_Limit False`, full filesystem synchronization,
and the persistent volume cover transient output failures and restarts. Fluent
Bit copies chunks it classifies as unrecoverable to the `rejected/` directory.
Other failures stay in the filesystem queue and retry indefinitely, so check
Fluent Bit logs and monitor disk capacity when Elasticsearch rejects records.

## Core output

Wiresploit Core's ingestion transport and acknowledgement contract are not
defined. The Core output is therefore disabled in `fluent-bit.conf`; its
commented section shows the settings that must be supplied after that contract
is agreed. Do not enable it by guessing a URI, payload format or authentication
scheme.
