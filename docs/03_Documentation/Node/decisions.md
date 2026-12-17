# Decisions

Technical decisions for the Node, and why they were made. Each entry gives the
decision, the reason, and the date when it is known.

**Add an entry in the same pull request** as any change that makes or reverses a
decision (the update rule in the root `AGENTS.md`). Don't edit an old entry to
say something new: add a new one that replaces it, and mark the old one
"Replaced by D-NN".

---

## Capture path

### D-01. Capture uses the kernel's cyclic DMA

- **Decision:** capture with the kernel's cyclic DMA (`PIO_IOC_SM_CONFIG_XFER_V2`
  with the `DMA_CYCLE` flag, reads through `PIO_IOC_SM_XFER_DATA32`), not
  piolib's `pio_sm_xfer_data` read-ahead. The ring is 4 periods; `--dma-buf`
  sets the period size (default 1 MiB for streaming). `-EOVERFLOW` from a read
  means dropped samples.
- **Why:** read-ahead lost samples at every buffer hand-over (stalls equalled the
  buffer count). The cyclic ring is gapless in hardware.
- **Date:** 2026-09-16 (M3).

### D-02. Stall detection reads the FDEBUG register

- **Decision:** read FDEBUG at `0xf0000008` through `READ_HW` / `WRITE_HW`
  (RXSTALL is bit `sm`; write 1 to clear), on pi5la's own `/dev/pio0` handle.
- **Why:** piolib's `pio_sm_get_flags` panics on this RP1 firmware, which has no
  `PIO_SM_GET_FLAGS` op (op count 33). A bootloader update did not add it.
- **Date:** 2026-09-16 (confirmed with `fdebugtest`).

### D-03. PIO capture packs 32/N samples per word, with a measured bit map

- **Decision:** `in pins, N`, `shift_right = true`, autopush threshold 32, FIFO
  joined to RX. Slot 0 is in the low bits; channel k is at bit `s*N + k`.
  Trigger programs and channel counts other than 8 are built at run time
  (`progbuild.c`) and checked against the pioasm output of `la8.pio` and
  `la8_trig.pio`.
- **Why:** packing uses the full PCIe bandwidth; the map was measured on hardware
  (M4), not derived; the self-check keeps the runtime encoder and the `.pio`
  files in step.
- **Date:** 2026-09-16 (M4).

### D-04. Two generator programs

- **Decision:** `sqwave.pio` above about 1.53 kHz, `sqwave_slow.pio` (a delay
  loop) below.
- **Why:** `sqwave` cannot divide the 200 MHz PIO clock down far enough for the
  1 Hz LED check.
- **Date:** 2026-09-16 (M1).

### D-05. 50 MB/s of packed data is the documented limit

- **Decision:** document 50 MB/s (50 MSa/s at 8 channels, 100 at 4, 200 at 1–2)
  as the sustained limit, and use integer dividers only.
- **Why:** 50 MB/s was clean in 15 / 15 runs, 66.7 MB/s in only 9 / 20.
  Fractional-divider tests between the two would gain at most about 30 %, with
  uneven sample spacing, close to the drop edge.
- **Date:** 2026-09-17.

### D-06. M8 (RLE and pre-trigger buffer) is skipped

- **Decision:** don't implement M8.
- **Why:** skipped by agreement. It is a stretch goal in the brief, outside its
  definition of done.
- **Date:** not recorded.

## Recording

### D-07. Live mode streams one byte per sample to stdout

- **Decision:** `--stream` writes one byte per sample to stdout; `uart-listen`
  pipes it into `sigrok-cli -I binary:numchannels=8:samplerate=<Hz> -i -`. In
  that input, channels are named `0`–`7`, not `GPIO2`.
- **Why:** reuses sigrok's decoders unchanged, with no file in between.
- **Date:** 2026-09-19.

### D-08. Recording streams to disk

- **Decision:** samples are appended to `<out>.logic` and zipped into the `.sr`
  at the end (`src/srwriter.c`, `srzip_write_file()`), so a capture needs no
  length and RAM stays flat. `capture_run()`'s in-RAM path is kept only for
  `--raw` and `--mode naive` (M2, M4 and the tools).
- **Why:** captures of unknown length, bounded by disk rather than RAM.
- **Date:** 2026-09-21.

### D-09. File capture uses a 4 × 4 MiB DMA ring

- **Decision:** writing to disk defaults to 4 MiB periods
  (`CAPTURE_DMA_BUF_RECORD`); `--stream` and the tools keep 4 × 1 MiB.
- **Why:** the SD card stalls in bursts, and a 4 × 1 MiB ring overflowed after
  7 s at only 2 MB/s.
- **Date:** 2026-09-21.

### D-10. `--silence-timeout` replaces `--idle-stop`

- **Decision:** the auto-stop option is `--silence-timeout T`; `--idle-stop` is
  kept as an alias that prints a note. It scans each DMA period for a word that
  isn't the idle level repeated (`src/idle.c`), waits for the first change
  keeping `--pre` of lead-in, then stops after T without one.
- **Why:** the new name says what it waits for. In monitor mode it ends the whole
  session, so since 2026-09-22 pi5la says so when it fires.
- **Date:** 2026-09-21.

### D-11. `--monitor DIR` records only bursts

- **Decision:** a burst state machine (`src/burst.c`) with I/O in `src/record.c`
  writes `burst-NNNN.sr` plus `index.json` with `start_time`, `duration` and
  `gap_before_s`. Idle is never written; trailing idle is removed with
  `ftruncate()`. Detection lags by up to one DMA period.
- **Why:** watching a bus for hours without writing gigabytes of idle.
- **Date:** 2026-09-21.

### D-12. A burst is timestamped at its first edge

- **Decision:** a burst is stamped when its first edge is seen, not when it is
  decoded. `capture.c` reports `start_realtime_ns` (at `pio_sm_set_enabled`, so
  sample 0 is not skewed by setup) and `period_realtime_ns` (as each period
  lands); `record.c` pins each period's last sample to the latter. Clock
  discipline is read with `adjtimex(2)` and recorded per burst. All wall-clock
  times are integer nanoseconds.
- **Why:** `t0 + n/rate` would drift with the PIO crystal and not follow NTP; a
  double is only about 240 ns precise at epoch scale.
- **Date:** 2026-09-21.

## Export

### D-13. Elasticsearch export with `sr2es.py`, standard library only

- **Status:** Replaced by D-26.

- **Decision:** `sr2es.py` decodes a capture with sigrok-cli, groups bytes into
  messages by idle gap, and writes bulk NDJSON for the `wiresploit-poc1` index,
  uploading when `--es-url` is given. Wall-clock time comes from the per-burst
  sidecar written by `record.c`. Credentials (`ES_API_KEY`, or `ES_USER` and
  `ES_PASSWORD`) come from the environment or `node.conf`, the environment
  winning; never from argv or a form field. `--es-url` and `--sigrok` default
  to `ES_URL` and `SIGROK_CLI` in `node.conf`.
- **Why:** no third-party packages on the Pi; the NDJSON written first means a
  failed upload loses nothing; credentials never reach an argv.
- **Date:** 2026-09-21.

### D-14. Live shipping: one shipper, disk is the queue

- **Status:** Replaced by D-26.

- **Decision:** `--es-url` makes `record.c` spawn `sr2es --ship DIR` as each burst
  closes (`src/shipper.c`, `posix_spawn`, its own session), never waited for
  until teardown. One shipper at a time. A confirmed upload deletes the `.sr` and
  `.ndjson` and marks the sidecar `shipped`; `--protocol raw` keeps its `.sr`.
- **Why:** decoding or uploading inside the capture path would overrun the
  four-period DMA ring. With disk state as the queue, a burst that closes while
  the shipper is busy, a failed decode and a cluster that was down all resolve
  the same way: the next sweep finds it.
- **Date:** 2026-09-21. Not yet run on the Pi.

### D-15. Protocols are declared, never guessed

- **Decision:** `--protocol uart|raw` is set before the run and written into
  every sidecar, and the sidecar wins over the shipper's flag. `raw` skips
  decoding and ships one document per burst (arrival time, duration, edge count,
  active channels). I2C and SPI become a `PROTOCOLS` entry in `sr2es.py` when
  there is hardware to verify them on.
- **Why:** the capture path stays protocol-blind, and an unknown bus still
  reaches the index.
- **Date:** 2026-09-21.

### D-16. Document shape: flat `psf`

- **Decision:** a document's `psf` is flat: a common core plus the declared
  protocol's fields, no `psd` and no sub-objects. An import-time assert stops a
  protocol field from shadowing a core field.
- **Why:** one shape for every protocol, easy to query. The first documents
  matched what was already in `wiresploit-poc1` (`event_type` `onboard`,
  uppercase `protocol`, a flat `psd` with capture provenance under
  `psd.capture`); the flat `psf` replaced that. `psf.cb_id` appears in the
  network documents already in that index; its meaning is not known yet.
- **Date:** after 2026-09-21. Not yet run on the Pi.

### D-17. Exit codes

- **Decision:** `0` OK, `1` error, `2` dropped samples (RXSTALL or ring
  overflow). The wall-clock loss estimate is informational only.
- **Why:** a script can tell "ran but lost data" from "failed"; the estimate
  includes scheduling jitter, so it must not fail a run.
- **Date:** 2026-09-16.

## Node structure and tooling

### D-18. The Node is split by role

- **Decision:** `node/capture/` (the pi5la C core, its tools and the test page),
  `node/exporter/` (`sr2es.py`), `node/actions/` (placeholder), plus `node/lib/`
  and `node/scripts/`.
- **Why:** matches the architecture's terms (a Node with Capture and Actions
  functions). Rejected: a minimal move, which would have left the exporter
  inside "capture"; and a split by language, which doesn't match the
  architecture.
- **Date:** 2026-11-28.

### D-19. The Flask page is a local Pi testing tool only

- **Decision:** the page lives in `node/capture/tools/web_ui/` and is not the
  product UI.
- **Why:** real capture commands will come from Core. Building product features
  on the test page would duplicate Core's web application.
- **Date:** 2026-11-28.

### D-20. Every per-machine setting is in `node.conf`

- **Decision:** no `~`, home-folder or other machine-specific path anywhere. Programs
  find the Node root by walking up from their own location to
  `node.conf.example`; settings live in `<root>/node.conf` as plain `KEY=value`
  lines (gitignored). Precedence: flag > environment variable > `node.conf` >
  built-in default.
- **Why:** the old defaults (a build folder and a captures folder in one
  person's home) only worked for that person. The same layout now works in the
  repo, the container and any Pi, wherever it is copied.
- **Date:** 2026-11-28.

### D-21. Cross-compile in an x86 Debian container of the Pi's release

- **Decision:** build and test in a dev container based on the same Debian
  release as the Pi (`DEBIAN_RELEASE`, default `trixie`), with arm64 multiarch
  libraries matching that Pi OS release. pioasm is built
  natively (it runs at build time); piolib is cross-built and linked statically,
  so the Pi only needs libzip (`libzip5` on Trixie). The raspberrypi/utils and pico-sdk commits are
  pinned with `ARG`s. The Pi receives finished binaries.
- **Why:** any teammate can build, test and ship to a Pi from a laptop, with
  repeatable builds. Rejected: QEMU arm64 emulation (about 10× slower to build);
  building natively on each Pi.
- **Update:** the first Pi (pi5la) runs Trixie, and Bookworm-built binaries
  failed there with `libzip.so.4 => not found`. The default became Trixie, and
  `setup_pi.sh --check` now reports bin/ programs that can't load a library.
- **Date:** 2026-11-28.

### D-22. `setup_pi.sh` installs and configures; it doesn't build

- **Decision:** `setup_pi.sh` installs the Pi's packages after asking, checks
  `/dev/pio0` and the `gpio` group, asks for each setting in `whiptail` dialogs
  (the `raspi-config` style), and writes `node.conf`. `--config <file>` skips the
  dialogs.
- **Why:** a familiar, guided setup for people who are not the original author,
  that is safe to run again.
- **Date:** 2026-11-28.

### D-23. Shared agent context is in `AGENTS.md` files only

- **Decision:** the repo has `AGENTS.md` files (root and per component) and no
  `CLAUDE.md`. Personal notes go in the gitignored `AGENTS.local.md`; a Claude
  Code user can import `@AGENTS.md` from a gitignored `CLAUDE.local.md`. The
  Node's docs moved from `node/agent/` to this site, deduplicated.
- **Why:** the team uses several AI tools, so one shared source is read by all
  of them. The old files mixed agent instructions, team standards and pi5la docs,
  and held one person's addresses and paths.
- **Date:** 2026-11-28.

### D-24. One feature branch, task branches merged with `--no-ff`

- **Decision:** each task gets its own branch cut from the feature branch
  (`feature/node/BR-MON-01-capture-pipeline`) and is merged back with `--no-ff`
  after its tests pass. The team opens one pull request from the feature branch
  at the end.
- **Why:** each task stays reviewable on its own, and the team reviews the whole
  feature once.
- **Date:** 2026-11-28.

### D-25. Git history is not rewritten

- **Decision:** don't rewrite history to remove the personal addresses that were
  committed in the old `node/agent/` files.
- **Why:** they are private-range or VPN addresses, of no use outside the
  team's network; rewriting shared history would break everyone's clones. They
  are removed from the current tree.
- **Date:** 2026-11-28.

### D-26. Nodes forward events through Core-side Fluent Bit

- **Status:** Extended by D-27 (the URL rules and request batching). The
  Elasticsearch output's use of `event_id` as `_id` is replaced by D-29.

- **Decision:** Fluent Bit runs on the Core PC. Raspberry Pi Nodes send each
  decoded event to its HTTP input using `FLUENT_BIT_URL`, set in `node.conf`
  and overridable by the environment or `--fluent-bit-url`. Fluent Bit uses a
  persistent filesystem queue with full synchronization, unlimited retries,
  and a rejected-chunk directory. Its Elasticsearch output uses `event_id` as
  `_id` with the `index` operation. The Core output remains disabled until the
  ingestion endpoint and acknowledgement contract are defined. `sr2es.py`
  emits UTC ISO 8601 timestamps with zero-padded date/time fields and nine
  fractional digits, and rejects invalid timestamps before forwarding.
- **Why:** Pi Nodes should not hold Elasticsearch configuration or credentials;
  durable buffering and retry belong on the Core PC, and stable IDs make a
  replay after partial acceptance idempotent.
- **Delivery acknowledgement:** a successful HTTP response from Fluent Bit
  acknowledges input acceptance. The exporter keeps the local `.sr` and
  `.ndjson` until every event in the burst has a successful response. Fluent
  Bit then owns downstream retries. Chunks it classifies as unrecoverable are
  retained for investigation; other failures remain in its queue and retry
  indefinitely.
- **Date:** 2026-11-28.

### D-27. One batched request per burst, and a required tag path

- **Status:** Extends D-26. Tag path rule replaced by D-28. The statements
  that a resend overwrites the same documents by `event_id` are replaced by
  D-29.

- **Decision:**
    - `FLUENT_BIT_URL` has no default. Until a Node sets it, nothing is
      forwarded and bursts stay on disk.
    - The URL path must be exactly `/wiresploit.events` (`FLUENT_BIT_TAG` in
      `sr2es.py`, `web_ui/args.py` and `src/shipper.c`), with no trailing
      slash, query or fragment, for example
      `http://<core-host>:9880/wiresploit.events`. `sr2es.py` rejects any other
      URL, and `pi5la`'s shipper warns once and leaves forwarding off. The
      shipper also refuses at startup what `sr2es.py` would refuse (a scheme
      other than http or https, an empty host, credentials, whitespace) and a
      URL longer than its 1024-byte buffer. In `node.conf`, the last
      `FLUENT_BIT_URL` line wins, in C as in Python and shell.
    - `.ndjson` files are flushed with `fsync` before the rename, and the
      folder after it. A sweep that finds an empty or unparsable `.ndjson`
      beside its `.sr` deletes it and decodes the `.sr` again, so a burst is
      never marked shipped with 0 events while its samples could still give
      some.
    - A re-shipped UART burst decodes at the baud in its sidecar, like its
      channel and protocol; `--baud` is only the default. A sidecar that
      cannot be parsed, usually one `pi5la` is still writing, fails that burst
      for this sweep only; the other bursts still ship.
    - `sr2es.py` sends a burst's events as one compact JSON array per HTTP
      request; Fluent Bit's HTTP input makes one record of each element. A
      burst whose array would pass 512 KiB (`FLUENT_BIT_MAX_REQUEST_BYTES`) is
      split into several requests, in event order. An event is never split.
    - Each request is retried as before: 3 attempts with exponential backoff,
      for connection errors and HTTP 408, 425, 429 and 5xx. If any request
      fails for good, the burst's `.sr` and `.ndjson` stay, and a later sweep
      sends the whole burst again.
    - The per-event `Idempotency-Key` header is dropped.
    - On the capture test page, the switch "Send each burst to Fluent Bit as
      it ends" turns forwarding off: with it off in monitor mode, the page
      passes `--fluent-bit-url=`, so `pi5la` forwards nothing even when a URL
      is configured.
- **Why:**
    - **Tag path:** Fluent Bit's HTTP input takes the record tag from the URL
      path. A URL with no path gets the tag `http.0`, which matches no output,
      so Fluent Bit answers 201 and drops the event. `sr2es.py` would take the
      201 as acceptance and delete the burst, so the data would be lost with
      no error anywhere. Core routes on the exact tag `wiresploit.events`, so
      a typo or a trailing slash loses data the same way; only the exact path
      is safe.
    - **No default:** the old default was one team machine's address. A Node
      that has not been configured must not send events to someone else's
      machine.
    - **Batching:** one request per event meant one HTTP round trip per
      decoded message; one request per burst is the common case now. The burst
      is already the shipper's unit of work, since its files are kept or
      deleted together, so it is accepted or retried as a whole. Sending a
      batch again after Fluent Bit accepted it is safe: Elasticsearch indexes
      each event under its `event_id` as `_id` with the `index` operation, so
      the resend overwrites the same document.
    - **512 KiB:** half the HTTP input's 1 MiB `Buffer_Max_Size` in
      `core/fluent-bit/fluent-bit.conf`, which leaves headroom; one event can
      carry 64 KiB of payload hex.
    - **`Idempotency-Key`:** Fluent Bit ignores it. `event_id` is what makes a
      resend idempotent.
- **Date:** 2026-11-28.

### D-28. Nodes send to any Fluent Bit URL; Core does the routing

- **Status:** Replaces the tag path rule in D-27. The rest of D-27 stands.

- **Decision:**
    - The Node sends to whatever `FLUENT_BIT_URL` it is given, and Core's
      Fluent Bit does all routing. Any path is accepted, `/` included. The
      recommended form is the root, `http://<core-host>:9880/`. A path such as
      `/wiresploit.events` also works; it only sets the record tag.
    - `sr2es.py` (`validate_fluent_bit_url`), `pi5la` (`shipper_url_is_usable`
      in `src/shipper.c`) and the capture test page (`url_is_usable` in
      `web_ui/args.py`) still require an `http://` or `https://` URL with a
      host, and refuse whitespace, credentials, a query or a fragment.
      `sr2es.py` also refuses a port outside 1 to 65535, and `pi5la` a URL
      longer than its 1024-byte buffer. `FLUENT_BIT_TAG`,
      `FLUENT_BIT_URL_HINT`, `shipper_url_has_wiresploit_tag` and
      `url_has_wiresploit_tag` are removed.
    - The test page's status flag `forwarding_url_has_tag_path` is renamed
      `forwarding_url_usable`. Its note now says "FLUENT_BIT_URL is not a
      usable URL".
    - `core/fluent-bit/fluent-bit.conf` uses `Match *` on the Elasticsearch
      output and on the commented Core output, so every tag the HTTP input
      derives from the path is routed. For `/` that is the input's default
      tag, for example `http.0`.
- **Why:**
    - The Node should not need to know how Core routes. A tag check on the
      Node copied Core's routing into three files on every Pi.
    - The team's running Fluent Bit accepts posts to `/`, so the root is the
      simplest URL that works.
    - Routing is now changed in one place, `core/fluent-bit/fluent-bit.conf`,
      without a Node release.
- **Risk:** the data-loss case from D-27 moves to Core. Fluent Bit still
  answers 201 for a record whose tag matches no output, and the Node then
  deletes the burst. Core's configuration must keep a catch-all output
  (`Match *`, or an equivalent set of outputs that covers every tag a Node can
  send). A change that narrows `Match` must come with the matching Node URL
  change.
- **Date:** 2026-11-28.

### D-29. Event identity fields and `event_id` inside `psf`

- **Status:** Replaces the parts of D-26 and D-27 that say Elasticsearch uses
  `event_id` as `_id` and that a resend overwrites the same documents.

- **Decision:**
    - Every event `sr2es.py` sends has these top-level fields, in this order:
      `timestamp`, `node_id`, `session_id`, `dut_id`, `event_type`, `protocol`,
      `duration`, `length_bytes`, `payload_hex` (UART only), `psf`. They match
      the Core index `wiresploit-event`, whose mapping is `dynamic: strict`.
    - `node_id` is `NODE_NAME` from the environment or `node.conf` (default
      `wiresploit-node`); `sr2es --node-id` overrides it.
    - `session_id` comes from the path alone: a monitor session folder gives
      its base name, for example `mon-20260921-112520`; a `burst-NNNN.sr`
      gives its folder's name, so a burst sent by hand gets the same
      `session_id` as `--ship`; a standalone `.sr` gives its file name.
    - `dut_id` is the new `DUT_ID` setting (environment or `node.conf`), with
      `--dut-id` on `pi5la` and `sr2es` and a "DUT ID" field on the capture
      test page. A DUT ID is 1 to 64 characters of `[A-Za-z0-9._:-]`, checked
      the same way by `pi5la` (`record_dut_id_is_valid`), `sr2es.py`
      (`valid_dut_id`), `web_ui/args.py` and `setup_pi.sh`, which asks for it.
      An empty `--dut-id=` means no DUT ID for that run, whatever `DUT_ID` is
      set to. With no DUT ID, the event has no `dut_id` field.
    - `pi5la` resolves the DUT ID once at startup and records `dut_id` in
      every burst sidecar, in `index.json` and in the `--out` `.meta.json`,
      always: `""` when there is none. In `sr2es.py` the recorded value wins
      over `--dut-id` and `DUT_ID`, an empty one included.
    - There is no top-level `event_id`. It is `psf.event_id`, the last key in
      `psf`: the SHA-256 of the canonical document without `psf.event_id`, so
      it covers `node_id`, `session_id` and `dut_id`. An event file written by
      an older `sr2es.py` with a top-level `event_id` is converted on read,
      keeping the value.
    - `core/fluent-bit/fluent-bit.conf` no longer sets `Id_Key`, which named
      the old top-level `event_id`, and uses `Write_Operation create`, as the
      running Core does. Elasticsearch generates each `_id`. `.env.example` sets `ES_INDEX=wiresploit-event`.
- **Why:**
    - **Strict index:** Core's index rejects any top-level field its mapping
      does not list, with `strict_dynamic_mapping_exception`. A top-level
      `event_id` was rejected that way. The team decided not to add `event_id`
      to the mapping; `psf` is a flattened field, so a key inside it needs no
      mapping change.
    - **Queryable origin:** an analyst needs to filter events by Node, by
      capture session and by DUT. As top-level `keyword` fields they can be
      filtered and aggregated exactly; inside `psf` they would only be
      flattened keywords.
    - **Empty `dut_id` recorded on purpose:** a burst captured with no DUT must
      keep no `dut_id` when it is resent after `DUT_ID` is set. Otherwise the
      resend would gain a `dut_id`, and so a different `psf.event_id`, for the
      same capture. The sidecar wins for the same reason when the DUT ID has
      changed since the capture.
- **Trade-off:** Elasticsearch no longer uses `event_id` as `_id`, so a resend
  is not idempotent. A burst sent again after a failed request, or a chunk
  Fluent Bit sends again, can store an event twice. Each copy has the same
  `psf.event_id`, so duplicates can be found and removed on Core. Values inside
  a flattened field are indexed as keywords, so numeric `psf` values compare as
  strings.
- **Date:** 2026-11-28.

### D-30. Core's Fluent Bit deployment is not kept in this repository

- **Decision:** `core/fluent-bit/` and the Core Fluent Bit guide are removed.
  Fluent Bit and Elasticsearch on the Core PC are set up and run by the Core
  team. What a Node relies on (any URL path routed, the `wiresploit-event`
  strict mapping, requests up to 512 KiB) is kept in the capture guide,
  "What Core expects". Mentions of `core/fluent-bit/` in D-26 to D-29 are
  history.
- **Why:** the Node team does not operate the Core PC, and the repo config had
  already drifted from the running one.
- **Date:** 2026-11-28.

### D-31. The test page is monitor-only, in the Wiresploit design system

- **Decision:** the capture test page (`node/capture/tools/web_ui/`) starts
  monitor sessions only. Its Continuous mode and Live decode views are removed;
  `pi5la --out`, `pi5la --stream` and `uart-listen` are unchanged on the command
  line. The page is rewritten in the brand style (design system page): a
  56 px top bar, a 240 px settings sidebar, and a live view with counters, a
  burst timeline, a burst table and a details panel. It stays Flask and plain
  JavaScript with no build step and no new dependency.
    - Brand assets are copied into `web_ui/static/brand/` (`colors.css`,
      `fonts.css` with the three fonts embedded as WOFF2, the logos, the
      favicon and the font licences), so the page makes no external request
      and works on an air-gapped bench.
    - `sr2es.py` writes `burst-NNNN.sr.preview.json` next to each burst it
      decodes: the first 256 decoded bytes as `bytes_hex` and `ascii`, the
      event count, the protocol and `truncated`. It is never deleted, like the
      sidecar, so the page can show a burst's bytes after Fluent Bit accepted
      it and the `.sr` and `.ndjson` are gone. A raw burst gets none. A failed
      preview write never fails the burst.
    - New routes: `GET /api/sessions/<name>` (one session and its bursts) and
      `GET /api/sessions/<name>/bursts/<burst>/preview`. `/api/live` is gone,
      `/api/capture` always starts a monitor session, and `/api/captures`
      lists monitor sessions only.
    - A burst without a preview but with its `.sr` on disk (raw bursts, older
      sessions) is decoded on demand with sigrok, as before.
    - Times show the clock error recorded in the sidecar
      (`clock_max_error_us`), following the design system's timing rule.
- **Why:** monitor mode is what the Node is used for, and the page serves both
  bench debugging and demonstrations. One mode and one layout make it easier
  to read. D-19 still holds: the page is a local testing tool, not Core's
  product UI.
- **Date:** 2026-11-28.

### D-32. The onboarding guide is a static HTML page

- **Decision:** the Node onboarding guide is one hand-written HTML page,
  `docs/onboarding/index.html`, with inline SVG diagrams and a little plain
  JavaScript (contents, theme switch, pipeline explorer, repo tree, glossary
  filter). It sits under `docs/`, so MkDocs copies it to the site unchanged at
  `onboarding/`, and it also opens straight from disk. It has its own copy of
  the brand assets in `docs/onboarding/brand/`, the same files as
  `web_ui/static/brand/`, and makes no external request.
- **Why:** the team asked for an onboarding guide with visuals. Diagrams such
  as the packed FIFO word, the DMA ring and the burst timeline read better as
  drawn figures than as Markdown, and a single page is easy to read start to
  end. The guide explains and links; `AGENTS.md`, `decisions.md` and the Node
  docs stay the source of truth.
- **Date:** 2026-11-28.

### D-33. Core controls the Node over HTTP, through the Node agent

- **Decision:** a new program, the Node agent (`node/agent/`), is the only
  program that starts pi5la, and Core controls it over plain HTTP in both
  directions. Agreed by the team from the proposal in
  `docs/proposals/core-node-control/` (version 2, which replaced a WebSocket
  draft).
    - The agent listens on port 8701 (`AGENT_PORT`) with FastAPI and uvicorn,
      under `/api/v1`. Every route except `GET /node` needs
      `Authorization: Bearer <NODE_TOKEN>`.
    - Configuration is split in two JSON objects: the common session config,
      the same for every Node, sent with `POST /sessions`; and a config per
      function, sent with `…/capture/start` (and later `…/actions/start`).
    - Routes in this first step: `GET /node`, `POST /sessions`,
      `GET /sessions/{id}`, `POST /sessions/{id}/capture/start`,
      `POST /sessions/{id}/capture/stop`, `POST /sessions/{id}/close`.
      Pairing (`/pairing`) and Actions come in later steps.
    - States: Online (no session), Ready (session open), Running (Capture
      running). Unpaired comes with pairing. Unreachable is Core's view only.
    - Every order can be repeated with the same answer. A capture start
      answers once pi5la has stayed up for 0.5 s; a stop answers once it has
      exited (SIGINT, then SIGKILL after 10 s).
    - One error body for everything: `{"error", "detail", "state", ...}`.
    - The agent sends `PUT <CORE_URL>/api/v1/nodes/<NODE_NAME>/status` at
      start, on every change and every 5 s, with the whole status, its own
      `address` and a `reason`. A failed send is retried after 1, 2, 4 … 30 s;
      a 401 stops sending. Core marks a Node Unreachable after 15 s.
    - Each session folder is `<CAPTURES_DIR>/<session_id>/` and holds
      `session.json`, `capture.json` (one entry per Capture run with the
      config and the pi5la arguments), `pi5la.log` and the bursts. The folder
      name is the session ID, so sr2es puts it on every event unchanged.
    - Capture arguments are built by `web_ui/args.py capture_command()`, so
      the agent and the test page check a capture with the same rules. The
      session's `dut_id` becomes `--dut-id`.
    - Events are unchanged: pi5la → sr2es → Fluent Bit (D-27).
    - `CORE_URL` and `NODE_TOKEN` are typed into `node.conf` for now; pairing
      will fill them in.
- **Why:** HTTP needs no connection to keep open, no reconnect logic and no
  message framing, every call can be tried with `curl`, and FastAPI produces
  `openapi.json` for the Core team (`node_agent.py --print-openapi`). The
  status push covers what a WebSocket would have given: Core learns the
  Node's address, sees changes at once and notices a lost Node within 15 s.
  One owner of pi5la means Capture and, later, Actions cannot fight over
  `/dev/pio0` and the pins.
- **Date:** 2026-12-05.

### D-34. Capture start takes channels and buses, and the agent writes a capture plan

- **Decision:** the body of `POST /sessions/{id}/capture/start` is the one
  Core's channel screen builds (POC 1, `docs/proposals/node-channel-config/`),
  replacing the one-bus body of D-33.
    - `channels`: every channel that is on, with its `name`, `protocol`
      (`uart`, `spi`, `i2c` or `raw`), `type` (its wire in the bus: `rx`,
      `tx`, `clk`, `mosi`, `miso`, `cs`, `scl`, `sda` or `level`) and
      `bus_name`. `buses`: one decoder per bus, with `wires` (type to
      channel) and `options` checked against the protocol (baud and framing,
      SPI mode, bit order and chip select, I2C address bits).
    - `capture_plan.build_plan()` refuses a body whose channels and buses
      disagree, a bus without the types its protocol needs, and a rate that
      is not 200 MHz divided by a whole number or is over the limit for the
      recorded block (50 MSa/s for 8 channels, 100 for 4, 200 for 1 or 2,
      D-05). The error names the field, for example `buses.1.wires`.
    - PIO records channels 0 to N−1 from GPIO 2, where N (1, 2, 4 or 8) is set
      by the highest channel that is on. The agent passes N as `--channels`.
    - No per-channel trigger: any edge on any recorded channel opens a burst,
      as before.
    - The agent writes `capture_plan.json` into the session folder before
      pi5la starts. sr2es reads it to decode every bus of a burst (D-35), so
      pi5la's C code does not change.
    - pi5la is still told one protocol, which it records in each sidecar for
      tools that do not read the plan: the UART bus on its rx channel when it
      is the only bus to decode, else raw.
- **Why:** an analyst wires several buses to one Node and expects each to be
  decoded on its own. Every burst already holds every recorded channel, so
  decoding several buses is several decoders over the same burst, driven by
  one plan file. Keeping the plan beside the bursts needs no new pi5la flag.
- **Date:** 2026-12-06.

### D-35. sr2es decodes every bus of a burst from the capture plan

- **Decision:** when a burst's session folder has `capture_plan.json`, sr2es
  decodes every bus in it from that burst, and the sidecar's single protocol
  is not used. Supported: UART (rx and tx, with baud, data bits, parity and
  stop bits), SPI (mode, bit order, chip select polarity), I2C, and raw.
    - Decoding is one generic sigrok runner plus a description per protocol
      (`BUS_DECODERS` in `sr2es.py`): sigrok's decoder id, its wire names, how
      the plan's options map to sigrok's, and the annotation classes per
      direction. Adding a protocol sigrok knows is a new description, plus the
      protocol in Core's channel screen and the agent's models.
    - sigrok-cli 0.7 prints annotations without their class, so each
      direction is its own sigrok run (UART rx and tx, SPI MOSI and MISO).
    - Messages: SPI with chip select gives one message per CS window (sigrok's
      transfer annotation); I2C gives one per transaction, Start to Stop, with
      `psf.i2c_address`, `i2c_rw` and `i2c_nack_count`; UART and SPI without
      CS are split where the line is idle for longer than `--gap-bytes` times
      the typical byte. A raw bus gives one document per burst in which its
      channel moved.
    - Every event gets `psf.bus_name`, `psf.direction`, `psf.port` (the
      channel's name), `psf.channel_names` and `psf.<protocol>_<wire>_channel`
      for each wire, beside the protocol's own settings.
    - A burst keeps its `.sr` after shipping only when every bus is raw.
    - sigrok's I2C decoder finds 10-bit addresses itself, so the plan's
      `address_bits` is kept for information only.
    - The SPI approach (one run per direction, transfer annotations with CS)
      follows Bishoy Kamel's `node/decode-with-different-protocols` branch; the
      pi5la `--protocol uart-spi` and `--spi-*` flags from that branch are not
      taken, because the plan carries the wiring.
- **Why:** one code path for every protocol, driven by data, so the dropdown
  in Core can grow without new decoding code, and each bus of a burst is
  decoded on its own.
- **Date:** 2026-12-06.

### D-36. Core sends two JSONs to each Node and takes its status reports

- **Decision:** Core's Node client (`core/backend/app/node/client.py`) talks
  to the Node agent over D-33 only. Each Node gets two JSON objects:
    - the **common session config**, the same for every Node, when the
      analyst confirms a session (`POST /api/v1/sessions`): session name,
      analyst, `dut_id` and the DUT block (name, model, voltage, notes);
    - its **own capture config** at Start
      (`POST /api/v1/sessions/{id}/capture/start`): the channels and buses
      saved for that Node in the Nodes panel (D-34), or the default of one
      UART receive line on ch0.
    - Save in the Nodes panel keeps the config in Core and checks it with the
      agent's rules (`app/models/capture.py`); nothing is sent to the Node
      then. Stop is `capture/stop` then `close`; undoing a Start that failed
      on another Node only stops Capture, so the session stays open.
    - A session the Node still holds from a setup that never started is
      closed first; the agent's 409 names it in `session_id`.
    - One shared token, `WIRESPLOIT_NODE_TOKEN` in Core's `.env` and
      `NODE_TOKEN` in each Node's `node.conf`, until pairing exists.
    - Core takes `PUT /api/v1/nodes/{node_id}/status` with that token and maps
      Online, Ready and Running to online, ready and recording; a failed
      Capture shows as error with the Node's reason. The `node_id` must be one
      of `WIRESPLOIT_NODES`, which now lists agent addresses on port 8701.
    - The Capture tab of the Nodes panel is the POC 1 screen
      (`CaptureChannels.jsx`, `lib/captureConfig.js`).
    - `tools/dev_with_agents.py` runs Core in memory with two real agents and
      the fake pi5la, for trying the UI without Elasticsearch or a Pi.
      `tests/test_node_agent.py` runs Core against the real agent the same
      way. `tools/fake_pi_node.py` still speaks the old routes and no longer
      works with Core's client.
- **Why:** the team agreed on D-33's two JSONs; keeping the capture config in
  Core until Start means one owner, and the Node always records exactly what
  came with the Start it runs.
- **Date:** 2026-12-06.

### D-37. Nodes announce themselves to Core under their NODE_NAME

- **Decision:** Core learns its Nodes from their status reports, not from a
  list. Each Node agent already sends `PUT <CORE_URL>/api/v1/nodes/<NODE_NAME>/status`
  with its address every 5 s (D-33). The first report with a valid token adds
  the Node to that Core under its `NODE_NAME`; a report with a new address
  moves it. Core keeps these Nodes in memory (`AnnouncedNodeDirectory`), so
  after a restart each Node is back within 5 s.
    - `WIRESPLOIT_NODES` is optional, for a Node that cannot reach Core.
    - Saved node records in Elasticsearch (roles) no longer add Nodes to the
      list: the team shares one Elasticsearch, so they would make every Core
      call every Node.
    - A first report without an address, or with a bad one, gets 400.
- **Why:** a teammate's Core listed `repi` in its `WIRESPLOIT_NODES`, kept
  calling it and filled the agent's log with 404s. With announcements a Core
  sees only the Nodes whose `CORE_URL` points at it, and the Node's name has
  one source: `NODE_NAME` in its `node.conf`.
- **Date:** 2026-12-08.
- **Registration part replaced by D-39** (2026-12-16). Nodes still announce
  themselves, but by `POST /api/v1/nodes/announce` and pairing, not by the
  first status report. A Node set up by hand with `NODE_TOKEN` still works
  (D-39).

### D-38. Nodes detect their capabilities and report them to Core

- **Decision:** each Node agent scans the hardware attached to it and reports
  the result to Core.
    - Detection is universal. The agent reads the Linux device classes in
      `/sys` (`net`, `bluetooth`, `tty`, `spi_master`), the I2C adapters in
      `/sys/bus/i2c/devices`, and adds each USB device no class claims, by
      name only. I2C is read from the bus folder because
      `/sys/class/i2c-adapter` does not exist on Raspberry Pi OS Trixie. There is no device
      table, so an Ubertooth or a UART cable shows up without a code change.
    - The onboard logic analyzer is available when the `pi5la` binary exists
      and `/dev/pio0` is present. Its record has `id: onboard`.
    - A thread polls every 2 s, using only the standard library. The folders
      it reads are `SYS_ROOT` and `DEV_ROOT` (default `/sys` and `/dev`), so
      tests and the dev setup scan a fake tree.
    - `capabilities_rev` is the first 12 hex digits of the sha256 of the
      canonical record list. Every status carries the rev. The full list goes
      with `reason: start` and whenever the rev in Core's last 2xx reply
      differs from the current one.
    - Core keeps the list in memory and echoes the rev in the status reply.
      After a restart it answers `null` and gets the list again.
    - Core refuses Start with 409 when the onboard analyzer is unavailable, or
      when a reported list has no onboard record ("no logic analyzer"). A Node
      whose capabilities are not known yet is never blocked.
    - The web application shows capabilities only in the Capabilities tab of
      the Node dialog. The Capture tab limits its channel widths to what the
      onboard record reports.
- **Why:** Core needs to know what each Node can do (Ubertooth, UART cables,
  network) to show it, to limit the capture settings and to refuse a start
  that cannot work. `pyudev` and udev rules were rejected: the agent needs a
  full scan at start anyway, and both add a dependency or a deploy step.
- **Date:** 2026-12-10.

### D-39. Nodes find Core by mDNS and are paired with a sticker code

- **Decision:** a Node finds Core by browsing `_wiresploit-core._tcp` (mDNS,
  DNS-SD). Not paired, it announces itself to every Core it finds
  (`POST /api/v1/nodes/announce`, every 5 s); the analyst pairs it in the web
  application with the code on its sticker, and Core sends it its own token,
  its `core_id` and an LED colour. Paired, it sends its status every 5 s to
  that Core only, found again by `core_id` if Core's address changes, and
  refuses every other Core. Replaces the registration part of D-37.
    - `node_id` is the Pi serial (`/sys/firmware/devicetree/base/serial-number`);
      `NODE_NAME` is a label. `PAIRING_CODE` is in `node.conf` (mode 600);
      the pairing is in `<install_dir>/pairing.json` (mode 600). `unpair.sh`
      deletes it.
    - Core lost: after 3 failed 5 s status sends in a row the agent stops
      Capture and closes the session folder, once, and the state becomes
      Online. It then looks for Core again and keeps its pairing. On recovery,
      Core does not reopen the lost session; the analyst must open a new one.
      If a recovered report still says Ready or Running, Core closes that
      session before accepting the Node as Online. A 401 from its own Core
      means Core forgot it: the agent deletes `pairing.json` and announces again.
    - Events follow the pairing. Core's TXT record carries `events` (Fluent
      Bit's port). When `FLUENT_BIT_URL` is empty, the agent starts pi5la with
      `FLUENT_BIT_URL=http://<core-host>:<events>/` in its environment, taken
      from the paired Core's record at each Capture start, and sr2es inherits
      it. A Core given by `CORE_URL` uses its host on port 9880. A
      `FLUENT_BIT_URL` set in `node.conf` or the environment always wins. An
      unpaired Node has no events address, so its bursts stay local.
    - A Node with `NODE_TOKEN` set never announces and cannot be paired from
      the web application: clear `NODE_TOKEN` in `node.conf` to pair it.
    - `CORE_URL` stays as an override for networks that block multicast. When
      it is set the Node uses only that Core and does no `core_id` check for
      it, because a fixed URL carries no `core_id`. It announces there while
      not paired and reports there once paired.
    - `NODE_TOKEN` stays as a legacy mode (D-37). A Node with `NODE_TOKEN`
      and no pairing sends status to `CORE_URL` (or the host of
      `FLUENT_BIT_URL` on `CORE_PORT`) with that token, as before. A paired
      Node accepts both its pairing token and `NODE_TOKEN`. A Node in this
      mode shows no LED colour (white).
    - LED pins: `LED_PINS=13,19,26` in `node.conf` (red, green, blue, header
      pins 33, 35, 37; GND on pin 39). Empty means no LED. GPIO 19 is also
      SPI1 MISO, so the LED and the `spi1` overlay cannot be used together.
      The driver closes the lines low if it fails. Never use GPIO 2 to 9, 14,
      15 or 20 (Capture, UART, loopback test).
    - Plain HTTP is accepted on the lab network: anyone on it can read a
      Node's token in `POST /pair` or a status report.
- **Hardware safety:** Raspberry Pi 5 GPIO is 3.3 V and not 5 V tolerant. Overvoltage destroys the RP1 chip, which is soldered to the board, so the Pi is lost. Connect the LEDs only between GPIO 13,
  19 and 26 and GND, each through a 330 Ω resistor. Never connect them to
  pin 2 or 4 (5 V).
- **Why:** every Node needed `CORE_URL` and a shared `NODE_TOKEN` typed into
  its `node.conf`, and each new address on the lab network meant editing every
  Pi. mDNS is the standard way to announce a service on a local network, needs
  no internet (BR-ENV-02) and was cheaper and sturdier than our own UDP
  broadcast format. A token per Node, given at pairing, replaces the shared
  one.
- **Date:** 2026-12-16.

### D-40. Protocols are the decoders the Node's sigrok has

- **Decision:** the protocols an analyst can pick for a bus are the protocol
  decoders of the sigrok-cli installed on that Node, and their options are
  sigrok's own. Updates D-34 (option names) and D-35 (decoding).
    - The agent reads the catalog once at start, in the capability watcher's
      thread, and again only when the sigrok-cli binary changes
      (`agent/decoders.py`): `sigrok-cli -V` for the versions, `-L` for the
      ids, and one `-P id1,id2,... --show` for every decoder's channels and
      options. Only decoders with `logic` input are kept; stacked decoders
      such as `eeprom24xx` need another decoder's output. sigrok-cli 0.7.2
      crashes on `cc1101`; the reader skips a crashing decoder and reads the
      rest. It takes about 1 s in the Node dev container and 1.6 s on a Pi 5
      (repi, 2026-12-17), and gives 60 decoders, 33 KB of JSON.
    - The catalog goes to Core as one more capability record (D-38):
      `id: sigrok`, `kind: decoders`, with `detail.decoders` (each
      `{id, name, long_name, channels: [{id, name, desc, required}],
      options: [{id, desc, default, values}]}`), `sigrok_cli`,
      `libsigrokdecode`, `source` and `skipped`. Without sigrok-cli the
      record has `source: builtin` and the UART, SPI and I2C descriptions
      recorded from sigrok-cli 0.7.2 (`agent/decoders_builtin.json`; Core and
      the web application keep copies, and tests check they agree).
    - A capture config's `protocol` is a sigrok decoder id or `raw`. A
      channel's `type` is one of the decoder's channel ids. A bus needs every
      required channel of its decoder. `options` use sigrok's ids and values
      (`baudrate`, `cpol`, `cpha`, `bitorder`, `cs_polarity`, ...); the agent
      fills in the defaults and refuses unknown options and values outside a
      decoder's list. `format` is set by sr2es and not offered.
    - Options saved before this decision are converted where they are read
      (Core's model, the agent, the web application, sr2es for version 1
      plans): uart `baud` -> `baudrate` and `stop_bits` 2 -> 1.0 (sigrok's
      UART has no 2.0; a receiver needs only the first stop bit); spi `mode`
      -> `cpol` and `cpha`, `bit_order` -> `bitorder`, `_` -> `-`; i2c
      `address_bits` is dropped. SPI no longer needs mosi or miso: sigrok's
      SPI requires only clk.
    - `capture_plan.json` is version 2: options are sigrok-native, and each
      bus carries `decoder_name`. sr2es still reads version 1.
    - sr2es keeps its detailed descriptions for UART, SPI and I2C. Any other
      decoder is decoded by a generic runner: one sigrok run with every
      annotation class, annotations grouped by idle gap into events with
      `protocol` set to the decoder's name and `psf.decoder`,
      `psf.annotations` (up to 64 texts, single-character bit values left
      out) and `psf.annotation_count`. Lines that are one hex byte form the
      payload. No top-level event field is added (D-29).
    - Core checks a saved config against the Node's own catalog when the Node
      has reported it, and answers 422 when it does not fit; otherwise it
      checks UART, SPI and I2C with the built-in catalog and leaves other
      decoders to the agent at Start.
- **Why:** the analyst should see exactly what the Node can decode, with the
  options sigrok actually takes, instead of a fixed list of three that has to
  be changed in three places for every new protocol. Using sigrok's names
  removes a translation layer that had already drifted (sigrok's UART has no
  2.0 stop bits; its SPI does not need a data line).
- **Date:** 2026-12-17.
