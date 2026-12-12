# Testing

The Node is tested at three levels. Levels 1 and 2 run on any laptop or in the
dev container, with no Pi. Level 3 runs on a Raspberry Pi 5 with loopback
jumpers.

| Level | Where | What it proves | Command |
|---|---|---|---|
| 1. Unit | laptop, container | each module on its own: C core, record/monitor logic, Python helpers | `node/scripts/test.sh unit` |
| 2. Integration | laptop, container | committed sample captures pass through the real pipeline and the real exporter | `node/scripts/test.sh integration` |
| 3. Pi hardware | Raspberry Pi 5 | the capture hardware path works: PIO, DMA, channel map, throughput, UART decode | `<install_dir>/bin/test_pi.sh` |

`node/scripts/test.sh all` runs levels 1 and 2 together.

## The merge rule

**A phase branch is merged only when `node/scripts/test.sh all` passes**, that
is, every unit and integration test. Run it in the dev container, which has
`sigrok-cli`, so that no integration test is skipped. A change that touches the
capture hardware path (`src/capture.c`, `src/dmacyclic.c`, `src/fdebug.c`,
`src/generator.c`, the `.pio` programs) also needs a passing `test_pi.sh` run on
a Pi before it is merged.

## How the tests are wired

All tests are registered with CTest in `node/capture/CMakeLists.txt`. Each test
has exactly one label:

- `unit`: level 1. `ctest -LE integration` runs these.
- `integration`: level 2. `ctest -L integration` runs these.

`ctest` with no option runs both. `node/scripts/test.sh` is a wrapper around
these three commands.

Python tests run through `python3 -m pytest` when pytest is installed, and as
plain `python3 <file>` (unittest) when it is not. CMake decides this once, when
the build folder is configured, and prints which one it chose. All Python test
files are written with `unittest`, so they give the same result either way.
pytest is configured in `node/pyproject.toml`.

To run the tests by hand on a laptop, without the wrapper:

```bash
cmake -S node/capture -B node/capture/build-host -DPI5LA_TESTS_ONLY=ON
cmake --build node/capture/build-host -j
cd node/capture/build-host
ctest --output-on-failure                  # levels 1 and 2
ctest -L unit --output-on-failure          # level 1 only
ctest -L integration --output-on-failure   # level 2 only
```

`-DPI5LA_TESTS_ONLY=ON` builds the tests without piolib or pioasm, so it works
on any Linux machine. Every `build*/` folder is ignored by git.

The Python tests can also run on their own, from `node/`:

```bash
cd node
python3 -m pytest                          # every Python test in pyproject.toml
python3 -m pytest exporter/tests           # one folder
```

## Level 1: unit tests

### What they cover

C tests, in `node/capture/tests/unit/`:

| Test | Module |
|---|---|
| `test_unpack` | `src/unpack.c`: FIFO word to one byte per sample, the channel map |
| `test_srzip` | `src/srzip.c`: the `.sr` file and its metadata |
| `test_srwriter` | `src/srwriter.c`: streaming `.sr` writer, truncate, abort |
| `test_analyze` | `src/analyze.c`: run-length statistics |
| `test_progbuild` | `src/progbuild.c`: PIO program builder, trigger parsing |
| `test_util` | `src/util.c`: SI number parsing, clock dividers, clock helpers |
| `test_idle` | `src/idle.c`: activity scan on packed words |
| `test_burst` | `src/burst.c`: the monitor-mode burst state machine |
| `test_record` | `src/record.c` and `src/shipper.c`: continuous and monitor recording, index and sidecar files, that any well-formed http or https Fluent Bit URL turns forwarding on whatever its path, that a URL with a query, fragment, other scheme, empty host, credentials, whitespace, a bad port or a length past the 1024-byte buffer is refused, how `node.conf` duplicate and overlong lines are read, and the DUT ID: 1 to 64 valid characters accepted and 65 or one needing JSON escaping refused, `dut_id` written to every sidecar, `index.json` and the `--out` `.meta.json`, and `""` written when none was given |

`test_record` compiles `record.c` and `shipper.c` directly and replaces
`capture_stream()` with a stub that feeds synthetic periods. The header
`tests/unit/stubs/piolib.h` stands in for the real piolib header and only
declares the `PIO` type. That is why `test_record` builds and runs on a laptop.

Python tests:

| Test (CTest name) | File |
|---|---|
| `test_web_args` | `node/capture/tools/web_ui/tests/test_args.py` |
| `test_sr2es` | `node/exporter/tests/test_sr2es.py` |
| `test_node_config` | `node/lib/tests/test_node_config.py` |
| `test_agent_state` | `node/agent/tests/test_agent_state.py` |
| `test_status_reporter` | `node/agent/tests/test_status_reporter.py` |
| `test_agent_api` | `node/agent/tests/test_agent_api.py` |

What the Python tests check about event identity:

- `test_web_args`: a valid DUT ID becomes `--dut-id`, an empty field passes
  nothing, and an invalid one is refused.
- `test_sr2es`: `node_id`, `session_id` and `dut_id` are top level and in
  order, and empty ones are left out; `session_id` comes from the path (a
  session folder, a `burst-NNNN.sr` in it, a standalone `.sr`); the sidecar's
  `dut_id` wins over `--dut-id`, a recorded `""` is not filled in from a later
  `DUT_ID`, an invalid sidecar value is an error, and `index.json` is used
  when there are no sidecars; `--node-id` and `--dut-id` override `node.conf`
  and the environment, and a bad `DUT_ID` is a usage error; `psf.event_id`
  covers the identity fields, is stable and is the last key in `psf`; a legacy
  top-level `event_id` moves into `psf` keeping its value, and an event without
  one gets one in `psf`.
- `test_node_config`: `DUT_ID` defaults to empty and is read from `node.conf`,
  then the environment.

What the Node agent tests check (D-33). They run a fake pi5la
(`node/agent/tests/fake_pi5la.py`) and a fake Core (`node/agent/fake_core.py`),
so no Pi and no Core are needed:

- `test_agent_state`: every order against the real `capture_command()`:
  create, start, stop and close give the right state and can be repeated with
  the same answer; a second session, another config while running, or a
  closed session ID is `409 wrong_state`; an unknown session is `404`; a
  refused value is `400 invalid_config`; pi5la failing at start is
  `500 start_failed` with its last log line; pi5la exiting by itself is
  reported; a pi5la that ignores SIGINT is killed after the grace period;
  `session.json` and `capture.json` are written as described.
- `test_status_reporter`: the status PUT's URL, token, body and `reason`
  (`start`, `change`, `heartbeat`), retry until Core answers, and stopping on
  `401`.
- `test_agent_api`: the routes, the token check, `GET /node` with and without
  the token, the one error format with `field` for a bad body, and the
  OpenAPI paths. Skipped without FastAPI and httpx.

### Run

```bash
node/scripts/test.sh unit
```

### Add a unit test

C:

1. Create `node/capture/tests/unit/test_<module>.c`. Include `check.h`, use
   `CHECK(condition)` for each assertion and end `main()` with `CHECK_DONE();`.
2. Add `test_<module>` to the `foreach(t ...)` list in the Level 1 part of
   `node/capture/CMakeLists.txt`. It is then built, linked with `pi5la_core`,
   registered and labelled `unit`.
3. If the module needs a piolib function, do not add it to `stubs/piolib.h`.
   Stub the function in the test file, the way `test_record.c` stubs
   `capture_stream()`, and compile the module's `.c` file into the test
   directly.

Python:

1. Create `tests/test_<module>.py` next to the module. Write it with
   `unittest`, end it with `if __name__ == "__main__": unittest.main()`, and
   give it a file name no other test file uses.
2. Register it in `node/capture/CMakeLists.txt` with
   `pi5la_python_test(test_<module> <path to file> unit)`.
3. If it lives in a new folder, add that folder to `testpaths` in
   `node/pyproject.toml`.

Unit tests must not need Elasticsearch, `sigrok-cli`, network access or a Pi.
Name each test by its condition and expected result, as the coding rules say.

## Level 2: integration tests

### What they cover

Integration tests run committed sample captures through the real code: the
same C functions pi5la runs while capturing, and the real `sr2es` command line.
The files are in `node/capture/tests/integration/`:

```
make_samples.c     builds the synthetic samples
samples/           the .sr captures and their .sr.meta.json sidecars
expected/          what each test must get from them
test_pipeline.c    C: pack, unpack, idle scan and burst state machine
test_decode.py     Python: sr2es (and sigrok-cli) to event documents
```

The samples. Each is 8 channels at 1 MSa/s, idle level 0x01 (channel 0 high,
the rest low), with probes named `GPIO2` to `GPIO9` and a sidecar with a fixed
start time:

| Sample | Length | Content | Declared protocol |
|---|---|---|---|
| `uart_hello.sr` | 4096 samples | `hello`, UART 8N1 at 115200 baud on channel 0, start bit at sample 1000 | `uart` |
| `two_bursts.sr` | 8192 samples | two 100-sample low pulses on channel 0, at samples 2000 and 4200 | `raw` |
| `all_idle.sr` | 4096 samples | nothing moves | `uart` |

The tests:

| Test (CTest name) | What it checks |
|---|---|
| `test_samples_current` | `make_samples --check`: the committed samples are exactly what `make_samples.c` builds today |
| `test_pipeline` | every case in `expected/*.bursts`: burst start, first edge and end, sample for sample |
| `test_decode_raw` | `two_bursts.sr` gives one RAW document, timestamped at its first edge, equal to `expected/two_bursts.docs.json` |
| `test_decode_uart` | `uart_hello.sr` decodes to one document with payload `hello`, equal to `expected/uart_hello.docs.json`; `all_idle.sr` decodes to nothing and `sr2es` exits 1 |

Both decode tests run `sr2es` with `--node-id test-node` and `--dut-id=`, so a
developer's own `node.conf` or environment cannot change the documents. Each
expected document has `node_id` `test-node`, `session_id` set to the sample's
file name (`uart_hello.sr`, `two_bursts.sr`), no `dut_id`, no top-level
`event_id`, and a `psf.event_id` that the expected file pins.

`test_pipeline` feeds the samples to the idle scan and the burst state machine
period by period, as `src/record.c` does. The two `two_bursts` cases put a quiet
stretch of exactly the gap length on a period boundary: with `gap 1992` the
pulses become two bursts, with `gap 1993` one. An off-by-one error in the gap
test, in either direction, fails one of the two cases.

`test_decode_uart` needs `sigrok-cli`. Without it, its cases are skipped with
the reason `sigrok-cli not found on PATH`, and CTest reports the test as
skipped, not passed. The dev container has `sigrok-cli`. `test_decode_raw` runs
no decoder, so it always runs.

`exporter/tests/test_sr2es_plan.py` checks decoding from a capture plan
(D-35). Its unit tests replay annotation lines recorded from sigrok-cli 0.7.2.
Its `TestRealSigrok` cases draw bursts with `exporter/tests/srgen.py` (UART
with parity and 2 stop bits, SPI with and without chip select, I2C writes and
reads) and decode them with the real sigrok-cli; they are skipped when none is
found. `SIGROK_CLI` names one that is not on `PATH`, for example a wrapper
around a container, and `SR2ES_TEST_TMP` puts the bursts in a folder that
container can see.

No test requires a Fluent Bit or Elasticsearch service. `test_decode.py` runs
`sr2es` with an empty `--fluent-bit-url`, so it writes event NDJSON without
forwarding. `test_sr2es` replaces the HTTP opener with a fake that records each
request. It checks that a burst goes as one JSON-array request holding all its
events, that a burst above the size cap is split into several requests in event
order and never splits an event, that an array exactly at the cap is not split
and an oversized event goes alone, that a URL with any path is accepted, `/`
and no path included, while a malformed URL is rejected, that an empty
`.ndjson` beside its `.sr` is decoded again, that a corrupt sidecar does not stop the sweep, that the sidecar
baud wins over `--baud`,
that no `Idempotency-Key` header is sent, and that connection failures and
HTTP 5xx are retried while HTTP 400 and redirects are not, with the burst's
`.sr` and `.ndjson` kept after any failure.

### Run

```bash
node/scripts/test.sh integration
```

### Add a pipeline case

Add a file `node/capture/tests/integration/expected/<name>.bursts`. No code
changes. Format:

```
# Comment lines start with #. Say how the expected numbers were worked out.
sample two_bursts.sr      a file in samples/
samples 8192              its length in samples; a short or empty file fails
period_words 256          FIFO words fed to the state machine per period
pre 100                   lengths in samples
post 200
gap 1992
burst 1900 2000 2304      start, first edge, end; one line per burst
burst 4100 4200 4504
```

A case with no `burst` line expects no burst. Work the numbers out from the
sample's definition by hand, then run the test. Do not copy them from the
program's output: then the test checks nothing.

### Add or change a synthetic sample

1. Edit the `samples[]` table and the build functions in `make_samples.c`.
   Keep samples small (a few thousand samples each) and describe each one in the
   comment at the top of the file.
2. Rebuild the files: `cmake --build <build folder> --target integration_samples`.
3. Add or update its `expected/*.bursts` case, and its documents (below).
4. Commit `make_samples.c`, `samples/` and `expected/` together.
   `test_samples_current` fails if the committed samples and `make_samples.c`
   disagree.

A zip file records the time each member was written, so two builds of the same
`.sr` never have identical bytes. `make_samples --check` therefore compares
each zip member's name and contents, and the sidecars byte for byte.

### Update the expected documents

After an intended change to what `sr2es` writes:

```bash
cd node
PI5LA_UPDATE_EXPECTED=1 python3 -m pytest capture/tests/integration
git diff capture/tests/integration/expected
```

Review the diff before committing it. The same applies when a new `sigrok-cli`
version moves the sample positions of decoded bytes.

### Add a real capture from the Pi

1. Capture something short on the Pi, on the loopback rig only. For example,
   with the UART loopback wired (see level 3):
   `pi5la --rate 1M --duration 2s --silence-timeout 200ms --out uart_real.sr`
   while sending a known line on `/dev/ttyAMA0`. Keep each file well under
   100 KB.
2. Copy both files into `samples/`: the `.sr` and the `.sr.meta.json` sidecar
   pi5la writes next to it. Without the sidecar `sr2es` falls back to the
   file's modification time, and the documents change on every checkout.
3. Add a `.bursts` case for it if burst boundaries matter, and a test method in
   `test_decode.py` that checks the decoded payload against the text you sent.
   Then write its `expected/*.docs.json` with `PI5LA_UPDATE_EXPECTED=1`.
4. Commit only test traffic you sent yourself. Never commit a capture of a real
   target's bus: it can hold credentials or other private data.

Real captures are not built by `make_samples`, so `test_samples_current` does
not check them.

## Level 3: Pi hardware tests

### What they cover

`test_pi.sh` runs the loopback self-tests from the pi5la README and prints one
PASS or FAIL line for each, then a summary:

| Check | Wiring | Passes when |
|---|---|---|
| `fdebugtest` | none | stall detection (FDEBUG RXSTALL) is seen and cleared |
| `bitprobe-map` | pin 38 (GPIO 20) to pin 3 (GPIO 2) | `bitprobe --probe` finds channel 0 in word bits 0 8 16 24, in that order |
| `bitprobe-verify` | same | `bitprobe --verify 0 --generator 100k --rate 10M --samples 16M` prints PASS |
| `ratesweep` | same | `ratesweep --channels 8 --dividers 20 --samples 40M`: 10 MSa/s, 0 violations, 0 stalls, status `ok` |
| `uart-loopback` | pin 8 (GPIO 14) to pin 3 (GPIO 2) | 50 lines sent on `/dev/ttyAMA0` at 115200 baud, captured by `pi5la --channels 1 --rate 2M` and decoded by `sigrok-cli`, match byte for byte |

Before it captures anything, the script prints the hardware-safety warning and
the wiring, and asks you to confirm each wiring step from `pinctrl lev` output.
It continues only when you type `yes`.

Between the two steps the script sets GPIO 20 back to an input
(`pinctrl set 20 ip pd`), because the generator leaves it driving. Before the
UART sends anything, it checks that GPIO 20 reads low: if the step A jumper is
still on, GPIO 20 reads high through pin 3, and the UART check fails without
driving the line. You then confirm the step B wiring before any byte is sent.

If a step cannot run (for example `stty` is refused because you are not in the
`dialout` group), that check is recorded as FAIL with the reason, and the
summary is still printed.

**Hardware safety.** Pi 5 GPIO is 3.3 V and not 5 V tolerant. Overvoltage
destroys RP1 and, with it, the Pi. These tests use loopback jumpers between Pi
header pins only, one jumper at a time, with nothing external connected. Never
connect a 3.3 V, 5 V or ground pin to a GPIO.

### Run

On the Pi, after deploying:

```bash
<install_dir>/bin/test_pi.sh            # or --keep to keep every log and capture
```

In the repo on a Pi, after a native build (`node/scripts/test.sh --pi` builds
into `node/capture/build-pi-tests/`), run `node/capture/build-pi-tests/test_pi.sh`;
the build copies it next to `pi5la`. `node/capture/tools/test_pi.sh` works too.
The script looks for the programs in this order: its own folder (the installed
`bin/`, or a build folder), then `../build-pi-tests/`, then `../build/`.

It needs `pinctrl`, `sigrok-cli` and `stty`. The UART check needs
`dtparam=uart0=on` in `/boot/firmware/config.txt` (then reboot) so that
`/dev/ttyAMA0` exists, and write access to it (membership of the `dialout`
group). Exit status is 0 when every check passes and 1
otherwise. When a check fails, the work folder with every log is kept and its
path is printed.

### Last full run

| Date | Pi | OS and kernel | Result |
|---|---|---|---|
| 2026-11-28 | Raspberry Pi 5 | Raspberry Pi OS Trixie (Debian 13), 6.18.50+rpt-rpi-2712 | 5 of 5 PASS: `fdebugtest`, `bitprobe-map`, `bitprobe-verify`, `ratesweep`, `uart-loopback` (2900 bytes) |

Checked by hand on the same run, outside `test_pi.sh`:

- `pi5la --monitor` at 2 MSa/s, 0 stall events, 3 UART bursts. With `--es-url`,
  `pi5la` ran the `sr2es` next to it, each burst arrived decoded at a local
  stand-in for the `_bulk` endpoint, and the accepted `.sr` files were deleted.
- The web test page answers `GET /` with 200 from `<install_dir>/web_ui/`, and
  its defaults point into `<install_dir>`.

!!! note "The monitor check predates D-26"
    The `pi5la --monitor` check above used the direct Elasticsearch path
    (`--es-url`, `_bulk`) that
    [D-26](../03_Documentation/Node/decisions.md#d-26-nodes-forward-events-through-core-side-fluent-bit)
    replaced. It is kept as history. It does not validate forwarding to Fluent
    Bit (`--fluent-bit-url`, batched JSON-array requests), which
    has not yet run on a Pi against the Core PC.

Add a row when a change to the capture path is checked on a Pi.

### Add a hardware check

1. Add a block to `node/capture/tools/test_pi.sh` that runs the tool with flags
   from its own `--help`, writes its output to `"$work/<check>.log"`, and calls
   `record <check> PASS|FAIL "<detail>"`.
2. Add the check's name to the `checks=(...)` list, so the summary shows it as
   `NOT RUN` when the script stops early.
3. If it needs different wiring, add a wiring step with a `pinctrl` reading and
   a `confirm` question before it, and add the wiring to the safety banner.
   Only use loopback jumpers between Pi header pins.
4. Run `shellcheck node/capture/tools/test_pi.sh`. It must report nothing.
