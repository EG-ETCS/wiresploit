# node/AGENTS.md

Agent context for the Wiresploit **Node**: everything under `node/`. Read the
root `AGENTS.md` first for terminology, branches and the update rule.

Core and web application owners can copy this file as a template for their own
component. Keep the headings, replace the content. See "Using this file as a
template" at the end.

## What this is

A Node is the device attached to the DUT. It has two functions:

- **Capture** (`node/capture/`): **pi5la**, an 8-channel logic analyzer for the
  Raspberry Pi 5. It samples GPIO 2–9 with a PIO state machine inside the Pi's
  RP1 chip, moves the packed samples to RAM by cyclic DMA over PCIe, and writes
  sigrok `.sr` files that open in PulseView. Target: 10 MSa/s on 8 channels with
  zero dropped samples. The target is met; the sustained 8-channel ceiling is
  50 MSa/s.
- **Actions** (`node/actions/`): performs configured actions on the DUT. Not
  started; the folder is a placeholder.

The **Node agent** (`node/agent/`, D-33) is how Core controls the Node: an
HTTP API on port 8701 (FastAPI) that opens sessions and starts and stops
Capture, and a thread that sends the Node's status to Core. It is the only
program that starts pi5la in production. The API and the two kinds of
configuration are described in `docs/proposals/core-node-control/`.

Around the C core: live UART listening (`--stream` and `uart-listen`), unbounded
and monitor recording (`src/record.c`), the Fluent Bit HTTP exporter
(`node/exporter/sr2es.py`), and a Flask monitor test page
(`node/capture/tools/web_ui/`). The test page is a **local Pi testing tool
only**. Real capture commands will come from Core, so don't build product
features on it. It starts monitor sessions only and follows the Wiresploit
design system, with the brand tokens, fonts and logos copied into
`web_ui/static/brand/` so it makes no external request (D-31). Read
`docs/02_Engineering/02_Design_System.md` before changing its look.

## Build and test

Build and test in the dev container, or on a laptop prepared by
`setup_host.sh`. The Pi only receives finished binaries; it never builds.

- **Dev container:** in VS Code, open the repo and choose "Reopen in Container".
  It uses `.devcontainer/node/devcontainer.json`, built from
  `node/docker/Dockerfile` (Debian Trixie, the Pi's release, with the arm64 cross toolchain,
  pioasm and piolib pinned). The repo is mounted at `/work` and the container
  runs as your own uid.
- **Without VS Code**, from the repo root:

  ```bash
  docker build -t wiresploit-node -f node/docker/Dockerfile .
  docker run --rm -it -u "$(id -u):$(id -g)" -v "$PWD":/work -w /work \
      wiresploit-node node/scripts/test.sh all
  ```

- **Without Docker:** `node/scripts/setup_host.sh` checks for or installs the
  same packages and creates `.venv/`. `setup_host.sh --check` only reports what
  is missing.

All scripts are in `node/scripts/`, start with `set -euo pipefail`, find the
repo from their own location, take `--help`, and never run `sudo` without
asking.

| Script | Runs on | What it does |
|---|---|---|
| `test.sh [unit\|integration\|all]` | container or host | Runs the tests. `all` is the default, and is what every gate runs |
| `build_pi.sh` | container | Cross-compiles for the Pi into `node/capture/build-arm64/` and checks the result is "ARM aarch64" |
| `deploy_to_pi.sh` | container or host | Copies the install folder to the Pi with `rsync` over ssh. Asks for `<pi-host>`, the ssh user and `<install_dir>` on first run and saves them in the gitignored `node/.deploy.conf`. `--dry-run` prints the rsync command |
| `setup_pi.sh` | the Pi | Installs the Pi's packages after asking, checks `/dev/pio0` and the `gpio` group, asks for each setting and writes `node.conf`, optionally enables UART on GPIO 14. `--check` only reports; `--config <file>` skips the dialogs |
| `unpair.sh [--yes]` | the Pi | Deletes `pairing.json` after asking, then offers to restart the agent's systemd unit. `setup_pi.sh` makes `PAIRING_CODE` (sticker code) when `node.conf` has none |
| `docs.sh [build\|serve]` | container or host | Builds or serves the MkDocs site |
| `setup_host.sh [--check]` | host | Prepares a laptop that has no Docker |

Test levels (details in `docs/02_Engineering/04_Testing.md`):

1. **Unit** (`test.sh unit`): C tests in `node/capture/tests/unit/`
   (`test_record` builds on the host with `tests/unit/stubs/piolib.h`), plus the
   Python tests in `exporter/tests/`, `capture/tools/web_ui/tests/`,
   `lib/tests/` and `agent/tests/`. pytest is configured in `node/pyproject.toml`.
2. **Integration** (`test.sh integration`): synthetic `.sr` samples in
   `node/capture/tests/integration/samples/` run through the real pipeline
   (`test_pipeline`) and the real exporter (`test_decode.py`), compared with
   `expected/`. No Pi needed.
3. **Pi hardware** (`<install_dir>/bin/test_pi.sh` on the Pi; source in
   `node/capture/tools/test_pi.sh`): loopback checks with PASS or FAIL for
   each. It asks you to confirm the wiring with `pinctrl` first.

Every test is registered with CTest and labelled `unit` or `integration`;
`ctest` runs the Python tests through pytest, or plain unittest when pytest is
missing. **`test.sh all` must pass before a task branch is merged.** A change to
the capture hardware path (`src/capture.c`, `src/dmacyclic.c`, `src/fdebug.c`,
`src/generator.c`, the `.pio` programs) also needs a passing `test_pi.sh` run.

Running tests by hand, without the wrapper:

```bash
cmake -S node/capture -B node/capture/build-host -DPI5LA_TESTS_ONLY=ON
cmake --build node/capture/build-host -j4
ctest --test-dir node/capture/build-host -L unit --output-on-failure
ctest --test-dir node/capture/build-host -R test_unpack --output-on-failure
```

- `-DPI5LA_TESTS_ONLY=ON` builds the tests without piolib or pioasm, so it works
  on any Linux machine.
- Requires CMake 3.16 or newer, a C11 compiler, `libzip-dev` and `python3`.
- At run time on the Pi, `/dev/pio0` needs the user in the `gpio` group. Never
  run pi5la with `sudo`.

## Paths and settings

Nothing may depend on a home folder or a fixed path. No `~`, home-folder or
machine-specific path in code, scripts or docs.

- **The Node root** is the nearest folder above a program that holds
  `node.conf.example`. In the repo that is `node/`; on a Pi it is
  `<install_dir>`, wherever it was copied. Every program finds its files by
  walking up from its own location (`node/lib/node_config.py`, and
  `scripts/lib/config.sh` for the shell scripts). Moving the folder keeps it
  working.
- **`node.conf`** in the Node root holds every per-machine setting as plain
  `KEY=value` lines. It is parsed, never executed, and is gitignored. Copy it
  from `node/node.conf.example`, which documents each key. Keep it at mode 600.
- **Precedence**, highest first: command-line flag > environment variable >
  `node.conf` > built-in default.
- `FLUENT_BIT_URL` is the Pi's Fluent Bit HTTP input URL, for example
  `http://<core-host>:9880/`. It has no default. Any path is accepted, `/`
  included: Fluent Bit's HTTP input turns the path into the record tag, and
  routing on it is Core's job (D-28 in `decisions.md`). A path such as
  `/wiresploit.events` also works and only sets the tag. `sr2es.py`
  (`validate_fluent_bit_url`), `src/shipper.c` (`shipper_url_is_usable`) and
  `web_ui/args.py` (`url_is_usable`) apply the same check: `http://` or
  `https://`, a host, and no whitespace, credentials, query or fragment.
  Change all three together. On a refused URL `sr2es.py` exits with an error
  and `pi5la` warns once and leaves forwarding off. In `node.conf` the last
  `FLUENT_BIT_URL` line wins, in C as in Python and shell. Environment
  overrides `node.conf`, and the `--fluent-bit-url` flag overrides both. An empty flag
  (`--fluent-bit-url=`) turns forwarding off for that run even when a URL is
  configured; the test page passes it when its forwarding switch is off.
- `NODE_NAME` (default `wiresploit-node`) becomes every event's `node_id`;
  `sr2es --node-id` overrides it for one run.
- `DUT_ID` is the device under test, sent as `dut_id`. It has no default: empty
  means events carry no `dut_id`. `pi5la --dut-id`, `sr2es --dut-id` and the
  test page's "DUT ID" field override it, and an empty `--dut-id=` means none
  for that run. A DUT ID is 1 to 64 characters of `[A-Za-z0-9._:-]`; `pi5la`
  (`record_dut_id_is_valid`), `sr2es.py` (`valid_dut_id`), `web_ui/args.py`
  (`DUT_ID_RE`) and `setup_pi.sh` (`is_dut_id`) apply the same rule. Change
  them together.
- Relative paths in `node.conf` resolve against the Node root.
- The Node agent reads these (D-39):
    - `CORE_URL`: Core's base URL, for example `http://<core-host>:8000`.
      Empty (normal): the Node finds Core by mDNS. Set: the Node uses only
      that Core, with no `core_id` check; for networks that block multicast.
    - `PAIRING_CODE`: the sticker code, `XXXXX-XXXXX`, made by `setup_pi.sh`.
      Empty: the Node cannot be paired. Keep it secret.
    - `PAIRING_FILE` (default `pairing.json`): the Core this Node is paired
      with, mode 600. `scripts/unpair.sh` deletes it.
    - `LED_PINS`: GPIO pins of the identify LED, `13,19,26` (red, green,
      blue). Empty: no LED. See "The identify LED" below.
    - `NODE_TOKEN`: legacy bearer token shared with Core. Orders need the
      pairing token or `NODE_TOKEN`. With `NODE_TOKEN` and no pairing, status
      goes to `CORE_URL` (or `FLUENT_BIT_URL`'s host on `CORE_PORT`) as before.
      Such a Node never announces and cannot be paired from the web
      application: clear `NODE_TOKEN` in `node.conf` to pair it.
    - Events go to the Fluent Bit of the Core the Node is paired with: with
      `FLUENT_BIT_URL` empty, the agent starts pi5la with `FLUENT_BIT_URL`
      set to `http://<core-host>:<events>/` from Core's mDNS record (or
      `CORE_URL`'s host on 9880), and sr2es inherits it; `pi5la.log` says
      which. A `FLUENT_BIT_URL` in `node.conf` or the environment wins (D-39).
    - The agent needs `zeroconf` and, for the LED, `gpiod`. On the Pi install
      `python3-zeroconf` and `python3-libgpiod` (or the pip packages);
      `setup_pi.sh` installs neither. The dev container has `zeroconf`.
    - `AGENT_HOST` and `AGENT_PORT` (default `0.0.0.0:8701`).

  `NODE_TOKEN`, `PAIRING_CODE` and `pairing.json` are credentials: only in
  `node.conf`, `pairing.json` or the environment, never in the repo or a log.
  When Core is lost (3 failed 5 s heartbeats) the agent stops Capture and
  closes the session. On recovery it reports Online; Core will not reopen that
  session, so the analyst must open a new one; see D-39 and C-20.
- `pi5la` finds the exporter in this order (`src/shipper.c`): the path given
  with `--sr2es PATH`; `sr2es.py` next to its own binary (the build folder);
  `sr2es` next to its own binary (an install folder); then `sr2es` on `PATH`.

The install folder on a Pi:

```
<install_dir>/
    bin/        pi5la ratesweep bitprobe fdebugtest sr2es uart-listen test_pi.sh
    web_ui/     monitor test page
    agent/      Node agent (node_agent.py and its modules)
    lib/        node_config.py
    scripts/    setup_pi.sh lib/
    node.conf.example  node.conf  captures/
```

## Architecture

Never touch RP1 registers directly. Everything is an **ioctl to `/dev/pio0`**,
which the kernel relays to RP1 firmware over PCIe. That round trip takes about
10 µs, and this one fact dictates the whole capture design.

```
RP1 silicon:  GPIO 2–9 → PIO state machine (in pins, 8) → RX FIFO → DMA
Linux kernel: rp1-pio driver, /dev/pio0, cyclic DMA, FDEBUG register
Userspace:    pi5la (C11) + piolib
On top:       web_ui/app.py (Flask) · sigrok-cli / PulseView · exporter/sr2es.py → Fluent Bit on Core
```

CMake targets (`node/capture/CMakeLists.txt`):

- `pi5la_core` (static library): host-safe logic, no piolib. Sources: `analyze`,
  `burst`, `idle`, `srwriter`, `progbuild`, `srzip`, `unpack`, `util`.
- `pi5la_hw` (static library): needs piolib and the generated `.pio` headers:
  `capture`, `dmacyclic`, `record`, `shipper`, `fdebug`, `generator`.
- Executables: `pi5la`, `ratesweep`, `bitprobe`, `fdebugtest`. The build copies
  `exporter/sr2es.py` and `tools/uart-listen.sh` next to them, and the install
  step names them `sr2es` and `uart-listen`.
- `pioasm` assembles the `.pio` files into headers at build time: `la8`,
  `la8_trig`, `sqwave`, `sqwave_slow`.

## Critical constraints: read before changing the capture path

These are load-bearing. Breaking one silently loses samples or corrupts data.
Background: the original brief (`docs/03_Documentation/Node/spec.md`, §3) and
the findings report (`docs/03_Documentation/Node/findings_report.md`).

1. **Never poll the FIFO word by word for bulk data.** Each piolib call is a
   PCIe message (about 10 µs). A read loop tops out at about 250–400 kB/s. All
   bulk data goes through DMA. `run_naive` exists only as the deliberately slow
   M2 baseline (`--mode naive`). Keep it, and don't "fix" it.
2. **Pack 4 samples per 32-bit word**: `sm_config_set_in_shift(right,
   autopush, 32)`. Skipping this wastes 75% of the PCIe bandwidth.
3. **Use cyclic DMA, not queued buffers.** Queued receives drop samples at
   every buffer hand-over; the kernel's cyclic ring is gapless
   (`RP1_PIO_SM_CONFIG_XFER_FL_DMA_CYCLE`). The rp1-pio ring holds at most
   4 periods.
4. **Drop detection is manual.** The Pi's RP1 firmware lacks
   `PIO_SM_GET_FLAGS`, so read the PIO **FDEBUG** register (`0xf0000008`,
   RXSTALL = bit `sm`) through READ_HW / WRITE_HW. Don't reintroduce
   `pio_sm_get_flags()`: it panics on this firmware.
5. **The bit-order map in `unpack.c` was measured on hardware** (M4, with
   `bitprobe`), not derived. The 8-channel table is verified; the 1, 2 and
   4-channel tables follow the same rule but are unverified. If you change the
   shift configuration, re-run `bitprobe`. Don't hand-edit the tables from
   theory.
6. **Capture pins are consecutive** from the input base. There is no remapping.
7. **`progbuild` output is self-checked** against the pioasm-built `la8` and
   `la8_trig` references (`capture_selftest_programs`). Keep the `.pio` files
   and the runtime encoder in sync.
8. **Kernel 6.18 or newer** is required for cyclic DMA.
9. **Nothing slow may run inside `burst_close()`.** Live forwarding spawns
   `sr2es` (`shipper.c`, `posix_spawn`) and never waits for it until teardown:
   a `sigrok-cli` run or a stalled HTTP POST in the capture path overruns the
   four-period ring. One shipper runs at a time; a burst that closes while it
   is busy is left on disk for the next sweep. Disk state is the queue.
10. **A burst is timestamped when its first edge arrives**, not when it is
    decoded. `burst_action_t::first_edge` is the unadjusted change (the
    pre-roll is subtracted only from `start`), and `record.c` stamps it on the
    spot, anchored to the wall clock read as that DMA period landed.
    `t0 + n/rate` would drift with the PIO crystal (±20 ppm is about
    72 ms/hour) and would not follow NTP. Wall-clock times are integer
    nanoseconds everywhere: a double holds only about 240 ns at epoch scale.
11. **The protocol is declared before a run** (`--protocol`) and recorded in
    every `burst-NNNN.sr.meta.json`. Nothing infers it from the data. The
    capture path stays protocol-blind: it detects edges.
12. **The per-burst sidecar is written after the `.sr` is final**, so its
    presence means the burst is complete. The shipper keys off the sidecar,
    never off `index.json`, which is rewritten on every burst.
13. **Burst numbering resumes from what the directory already holds**
    (`next_burst_index`). The directory is the shipper's queue, so unshipped
    bursts and shipped bursts' sidecars persist across runs; numbering from 1
    again overwrites data that was never sent. Covered by `test_record`.

## Hardware safety

State this in any user-facing output that involves connecting hardware.

- Pi 5 GPIO is **3.3 V and not 5 V tolerant**. Overvoltage destroys RP1, which
  is soldered to the board, so the Pi is lost.
- External targets need a **74LVC245 buffer, series resistors (100–330 Ω) and a
  shared ground**.
- The only safe bare-wire test is a **loopback jumper** between Pi header pins,
  for example GPIO 20 (pin 38) → GPIO 2 (pin 3).
- Never connect pin 1 (3.3 V) or pins 2 and 4 (5 V) to a GPIO.
- Have the user confirm the wiring with `pinctrl` before any loopback test.

Wiring diagram and buffer pinout: the capture guide's "Hardware safety" section.

## Conventions

- C11, built as **gnu11** (piolib uses GNU statement expressions), clean under
  `-Wall -Wextra`. Small single-purpose modules, each with a `.h` and a host
  unit test where the logic does not need hardware.
- Functions return `0` or `-1` with a message on `stderr`; `capture_*` fill a
  result struct. **Exit codes:** `0` OK, `1` error, `2` dropped samples.
- The kernel ABI lives only in `src/rp1_ioctl.h` (it mirrors `rp1_pio_if.h`).
- Python follows the coding rules (`docs/02_Engineering/01_Coding_Rules.md`):
  Black, Ruff, Google-style docstrings, module headers.
- `web_ui/args.py`, `web_ui/app.py`, `exporter/sr2es.py` and
  `lib/node_config.py` have their own tests (`web_ui/tests/test_args.py`,
  `web_ui/tests/test_app.py`, `exporter/tests/test_sr2es.py`,
  `lib/tests/test_node_config.py`). Keep them passing.
- `sr2es.py` writes `burst-NNNN.sr.preview.json` for each burst it decodes
  (first 256 decoded bytes, `bytes_hex` and `ascii`, event count, protocol,
  `truncated`), and never deletes it, so the test page can show a sent burst's
  bytes. It is not work for the sweep: `pending_bursts` keys off the sidecar
  and `.ndjson` only. A failed preview write never fails the burst (D-31).
- `FLUENT_BIT_URL` is loaded by `pi5la` from CLI, environment or `node.conf`;
  `sr2es.py` uses the same precedence. Elasticsearch credentials and index
  settings stay on the Core PC. No direct Elasticsearch client or credentials
  remain in the Node exporter.
- `sr2es.py` sends each burst's events as **one JSON array per HTTP request**,
  split into several requests only when one would pass
  `FLUENT_BIT_MAX_REQUEST_BYTES` (512 KiB, half the Fluent Bit input's 1 MiB
  buffer). Never split an event across requests. A burst counts as accepted
  only when every request got a 2xx answer; any failure keeps its `.sr` and
  `.ndjson`, and the whole burst is sent again later. There is no
  `Idempotency-Key` header: Fluent Bit ignores it. See D-27 in `decisions.md`.
- **A resend can duplicate events.** Core's Fluent Bit has no `Id_Key`, so
  Elasticsearch generates each `_id`, and events of a burst sent again are
  stored again. Copies share their `psf.event_id`, which is how Core finds
  them. Keep `psf.event_id` stable: the same capture must always give the same
  document (D-29).
- `sr2es.py` fsyncs each `.ndjson` before renaming it. A sweep that finds an
  empty or unparsable `.ndjson` beside its `.sr` decodes the `.sr` again rather
  than marking the burst shipped with 0 events. A re-shipped burst decodes at
  its sidecar's baud and channel. A sidecar that cannot be parsed fails only
  that burst for that sweep.
- `web_ui/args.py` has two protocol lists with similar names and different
  jobs: `PROTOCOLS` (uart, i2c, spi) picks a **sigrok decoder** for the burst
  decode view; `SHIP_PROTOCOLS` (uart, raw) matches `sr2es.py`'s table and
  decides what a **forwarded event** looks like.
- `sr2es.py` documents have a **flat `psf`**: a common core plus the declared
  protocol's fields, no sub-objects. A new protocol is a `PROTOCOLS` entry and
  must not shadow a core field name; an import-time assert enforces this.
- When a session folder has `capture_plan.json` (written by the Node agent),
  `sr2es.py` decodes every bus in it from each burst (D-35): one generic
  sigrok runner (`run_sigrok`, `decode_bus`) and one `BUS_DECODERS`
  description per protocol for UART, SPI and I2C. Any other sigrok decoder
  is decoded by `generic_messages` (annotations grouped by idle gap into
  `psf.annotations`, D-40); a description is only needed for richer events.
  Plans are version 2 (sigrok option ids); version 1 options are converted
  by `legacy_options`, which matches `agent/decoder_rules.py`. sigrok-cli 0.7
  prints annotations without their class, so ask for one direction per run.
  `exporter/tests/srgen.py` draws bursts with known UART, SPI and I2C
  traffic; `test_sr2es_plan.py` decodes them with the real sigrok-cli when
  `SIGROK_CLI` or `sigrok-cli` on `PATH` is found, and replays recorded
  annotations otherwise.
- **Event shape is Core's strict mapping.** Top-level fields, in order:
  `timestamp`, `node_id`, `session_id`, `dut_id`, `event_type`, `protocol`,
  `duration`, `length_bytes`, `payload_hex` (UART only), `psf`. The index
  `wiresploit-event` is `dynamic: strict` and rejects any other top-level field
  with `strict_dynamic_mapping_exception`. Put a new field in `psf`, or agree a
  mapping change with Core first. Empty `node_id`, `session_id` or `dut_id`
  are left out, not sent as `""`.
- **`event_id` lives in `psf`**, as its last key: `psf.event_id` is the
  SHA-256 of the canonical document without it, so it covers the identity
  fields. Never send a top-level `event_id`; an older event file that has one
  is converted on read (`stamp_event_id`). `session_id` is derived from the
  path only (`session_id_for`), and `pi5la` always records `dut_id` in the
  sidecar, `""` when none, which wins in `sr2es.py`, so a resend keeps the same
  fields and the same `psf.event_id`.
- `sr2es.py` timestamps are UTC ISO 8601 with zero-padded date/time fields and
  nine fractional digits. Validate timestamps before HTTP forwarding; never
  replace an invalid capture timestamp with the current time.
- **Node agent** (D-33). `agent_state.py` holds the state machine and has no
  HTTP; `agent_api.py` maps routes to it and turns `AgentError` into the one
  error body `{"error", "detail", "state", ...}`. Keep that split so the state
  machine stays testable without FastAPI. Every order must stay repeatable
  with the same answer, because Core retries after a timeout. Capture
  arguments come only from `web_ui/args.py capture_command()`; a capture rule
  changes there, for the agent and the test page together. Request bodies are
  Pydantic models in `agent_models.py` that refuse unknown fields; change
  them together with the proposal page and tell the Core team. Rules that
  need several fields of the capture body (channels against buses, rate
  against the recorded block) live in `capture_plan.py`, the same rules as
  Core's channel screen (D-34); the plan it builds is written to
  `capture_plan.json` in the session folder for sr2es. The status
  reporter uses only the standard library. Route functions are plain `def`,
  so a 10 s stop never blocks other requests.
- **Capabilities** (D-38). `capabilities.py` scans `/sys` device classes (no
  device table) and the onboard analyzer (`pi5la` binary plus `/dev/pio0`,
  `id: onboard`); `CapabilityWatcher` polls every 2 s and calls
  `NodeAgent.set_capabilities`. Set `SYS_ROOT` and `DEV_ROOT` in `node.conf`
  to scan a fake tree in tests. `GET /node` returns `capabilities` and
  `capabilities_rev`, and keeps `capture` for older Cores. Every status
  carries `capabilities_rev`; the list is added on `reason: start` and when
  the rev in Core's last 2xx reply differs. Core must echo the rev in that
  reply, and an older Core without it gets the list each time. Capture
  functions and `Start` depend on the onboard record, so keep that id.
- **Decoder catalog** (D-40). `decoders.py` reads the decoders of
  `SIGROK_CLI` (`-V`, `-L`, one combined `-P ... --show`), keeps those with
  `logic` input, skips any that crash sigrok-cli (`cc1101` in 0.7.2), and
  caches the result until the binary changes. It is reported as the
  capability record `id: sigrok`, `kind: decoders`. Without sigrok-cli it
  reports `decoders_builtin.json` (UART, SPI and I2C as sigrok-cli 0.7.2
  describes them); Core and the web application keep copies of that file,
  and their tests check the copies agree. `decoder_rules.py` checks a bus
  against the catalog (wire types, required wires, sigrok option ids and
  values) for `capture_plan.py`; Core's `app/models/decoder_rules.py` and the
  web application's `captureConfig.js` apply the same rules. Change the three
  together. Parser tests use sigrok-cli output recorded in
  `agent/tests/fixtures/sigrok/`; re-record it from the dev container when
  sigrok-cli is upgraded.
- New hardware behaviour should be verifiable by loopback (generator → a
  channel), so it can be checked without an external target.
- Usage examples and docs write commands as `<install_dir>/bin/…` and hosts as
  `<pi-host>`.

## File map

| Area | Files | Role |
|---|---|---|
| Settings | `node.conf.example`, `lib/node_config.py` | Every per-machine setting; Node root lookup and precedence |
| Python config | `pyproject.toml` | pytest test paths and options |
| Scripts | `scripts/*.sh`, `scripts/lib/config.sh` | Setup, test, build, deploy, docs; shared shell helpers |
| Container | `docker/Dockerfile`, `docker/requirements-dev.txt`, `../.devcontainer/node/devcontainer.json`, `capture/cmake/aarch64-linux-gnu.cmake` | Dev container, its Python packages, cross-compile toolchain |
| Build | `capture/CMakeLists.txt` | Targets, the test-only build, CTest registration and labels, install rules |
| Capture overview | `capture/README.md` | Short summary, safety warning, links to the docs |
| CLI | `capture/src/main.c` | Flag parsing, signals, dispatch, reporting |
| Capture | `capture/src/capture.c/.h` | PIO setup; `run_dma`, `run_naive`, `capture_stream` |
| DMA | `capture/src/dmacyclic.c/.h`, `capture/src/rp1_ioctl.h` | Cyclic-DMA ioctls, kernel ABI structs |
| Drop check | `capture/src/fdebug.c/.h` | Read and clear FDEBUG RXSTALL through READ_HW / WRITE_HW |
| PIO builder | `capture/src/progbuild.c/.h` | Encode `in` / `wait` opcodes at run time, parse triggers |
| Recording | `capture/src/record.c/.h`, `burst.c/.h`, `idle.c/.h` | Unbounded, monitor and silence-timeout capture, burst gating, arrival timestamps |
| Live forwarding | `capture/src/shipper.c/.h` | Spawn `sr2es` per burst, outside the capture path |
| Output | `capture/src/srzip.c/.h`, `srwriter.c/.h` | Build and stream sigrok `.sr` files (libzip) |
| Unpack | `capture/src/unpack.c/.h` | Packed word → 1 byte per sample (measured bit map) |
| Support | `capture/src/analyze.c/.h`, `generator.c/.h`, `util.c/.h` | Run-length checks, test signal, rate and divider maths |
| PIO | `capture/pio/*.pio` | Capture, triggered capture, generator programs |
| Tools | `capture/tools/ratesweep.c`, `bitprobe.c`, `fdebugtest.c`, `uart-listen.sh`, `test_pi.sh` | Rate sweep, bit-order finder, stall check, live decode, Pi hardware tests |
| Test page | `capture/tools/web_ui/` | Flask monitor page that runs `pi5la --monitor` as a subprocess; `static/brand/` holds the copied brand assets. Local testing only, no authentication |
| Exporter | `exporter/sr2es.py` | Decode with sigrok-cli, build stable-ID events, forward to Fluent Bit |
| Tests | `capture/tests/unit/`, `capture/tests/integration/`, `*/tests/` | C and Python unit tests, sample-based integration tests |
| Node agent | `agent/node_agent.py`, `agent_api.py`, `agent_state.py`, `agent_models.py`, `agent_errors.py`, `capture_plan.py`, `capture_runner.py`, `status_reporter.py`, `capabilities.py`, `decoders.py`, `decoder_rules.py` | HTTP API for Core, state machine, pi5la runner, status push (D-33), capability scan (D-38), sigrok decoder catalog and bus rules (D-40) |
| Fake Core | `agent/fake_core.py` | Accepts the status PUT like Core; for tests and the bench, not installed |
| Actions | `actions/README.md` | Placeholder for the Actions function |

## Documentation

All Node docs are on the MkDocs site under `docs/03_Documentation/Node/`:

- `index.md`: overview, status, pin map summary.
- `capture_guide.md`: build, install, usage, Fluent Bit forwarding, test page,
  design notes.
- `monitor_mode.md`: `--monitor` in full.
- `cheatsheet.md`: day-to-day commands.
- `findings_report.md`: every measurement, and how each milestone was tested.
- `spec.md`: the original brief, kept as written.
- `decisions.md`: technical decisions and why. Add to it when you make one.
- `docs/onboarding/index.html` (outside the Node folder, on the site at
  `onboarding/`): the onboarding guide for new team members. It explains the
  concepts above with diagrams and links each one to its D-number. It is a
  static HTML page with its own copy of the brand assets in
  `docs/onboarding/brand/` (D-32). Update it when a change makes it wrong.
- `reference/`: the code reference (Node › Reference), generated by
  `docs.sh build` from the `/** */` comments in `capture/src/*.h` (Doxygen and
  mkdoxy) and the docstrings of `sr2es.py`, `web_ui/args.py` and
  `lib/node_config.py` (mkdocstrings). `docs.sh build` fails on any Doxygen
  warning, so every public declaration in a header needs a doc comment. How
  to write them: "Writing doc comments" in the coding rules.

## Status

M0–M7 are verified on Pi 5 hardware, plus live listening, unbounded and monitor
capture and the silence timeout. The Fluent Bit forwarding path has host tests
but has not yet been exercised on a Pi against the Core PC deployment. Open:
the PulseView visual check (M6), an external target through the 74LVC245
buffer, M8 (RLE and pre-trigger ring buffer, skipped by agreement), and the
Core output integration after its ingestion interface is defined. The Node
agent (D-33) has its first step: sessions, Capture start and stop, and the
status push, tested on a laptop with a fake pi5la and a fake Core. Capture
start takes channels and buses and writes a capture plan (D-34), and sr2es
decodes every bus in it (D-35), checked against the real sigrok-cli 0.7.2 with
generated bursts, not yet on a Pi. Core's Node client speaks this API and
takes the status push (D-36); `core/backend/tests/test_node_agent.py` runs
Core against the real agent. Pairing is built (D-39): the Node finds Core by
mDNS, announces itself, is paired with its sticker code and shows its colour on
the LED; it is tested on a laptop with fakes, not yet on the lab network, a Pi
or a real LED. Not yet: running the agent on the Pi as a systemd service,
Actions.

## The identify LED

The LED shows which Node is which: the colour is the Node's own, the pattern
says what it is doing (white breathing: looking for Core or Core lost; white
slow blink: not paired; steady: Ready; pulsing: Running; fast blink for 5 s:
identify). Wiring, with `LED_PINS=13,19,26` in `node.conf`:

| LED leg | Pi pin | Through |
|---|---|---|
| Red | GPIO 13, header pin 33 | 330 Ω resistor |
| Green | GPIO 19, header pin 35 | 330 Ω resistor |
| Blue | GPIO 26, header pin 37 | 330 Ω resistor |
| Common cathode | GND, header pin 39 | direct |

GPIO 19 is also SPI1 MISO, so the LED and the `spi1` overlay cannot be used
together. Until the RGB LED arrives, three single-colour LEDs on these pins
show every pattern and its timing, but not mixed colours such as yellow or
cyan.

**Hardware safety.** Raspberry Pi 5 GPIO is 3.3 V and not 5 V tolerant. Overvoltage destroys the RP1 chip, which is soldered to the board, so the Pi is lost. Connect the LEDs only between GPIO 13, 19
and 26 and GND, each through a 330 Ω resistor. Never connect them to pin 2
or 4 (5 V). An addressable LED such as a WS2812 runs on 5 V: do not drive it
straight from the Pi.

## Using this file as a template

For a new component, copy this file to `<component>/AGENTS.md` and keep these
headings: what this is, build and test, paths and settings, architecture,
critical constraints, safety (if it touches hardware or a DUT), conventions,
file map, documentation, status. Link it from the table in the root
`AGENTS.md`, and start a `decisions.md` beside the component's docs.
