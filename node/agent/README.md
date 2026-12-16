# Node agent

The HTTP API Core uses to control this Node (D-33). It opens sessions, starts
and stops Capture, and sends the Node's status to Core. It is the only
program that starts `pi5la`.

The full API, with request and response examples, is in the proposal:
`docs/proposals/core-node-control/index.html`.

## Run it

On the Pi (`setup_pi.sh` writes `node.conf`, including `PAIRING_CODE`):

```bash
python3 <install_dir>/agent/node_agent.py
```

It listens on `0.0.0.0:8701` (`AGENT_HOST`, `AGENT_PORT`). It finds Core by
mDNS and announces itself every 5 s; the analyst pairs it in Core's web
application with the code on its sticker (`PAIRING_CODE`). Core then gives it
its token, its `core_id` and an LED colour, and the agent saves them in
`pairing.json` (`PAIRING_FILE`, mode 600) and sends its status every 5 s to
that Core only (D-39). `scripts/unpair.sh` deletes the pairing. Needs `fastapi`,
`uvicorn` and `pydantic` (`requirements.txt`; on Debian Trixie,
`python3-fastapi python3-uvicorn python3-pydantic`), `zeroconf` (`python3-zeroconf`)
and, for the LED, `gpiod` (`python3-libgpiod`). `setup_pi.sh` does not install them.

Settings (see `node.conf.example`):

| Setting | Meaning |
|---|---|
| `PAIRING_CODE` | The sticker code, `XXXXX-XXXXX`. Empty: the Node cannot be paired |
| `PAIRING_FILE` | Where the pairing is kept (default `pairing.json`) |
| `CORE_URL` | Optional. Use only this Core, no mDNS and no `core_id` check; for networks that block multicast |
| `NODE_TOKEN` | Legacy bearer token shared with Core. Orders need the pairing token or this one. With it and no pairing, status goes to `CORE_URL` as before (D-37). Such a Node never announces and cannot be paired from the web application: clear `NODE_TOKEN` to pair it |
| `LED_PINS` | `13,19,26` (red, green, blue). Empty: no LED |

When Core is lost (3 failed 5 s heartbeats in a row) the agent stops Capture
and closes the open session once; the state becomes Online and the pairing is
kept.

## The identify LED

Wire the LED to the Pi's header and set `LED_PINS=13,19,26`:

| LED leg | Pi pin | Through |
|---|---|---|
| Red | GPIO 13, header pin 33 | 330 Ω resistor |
| Green | GPIO 19, header pin 35 | 330 Ω resistor |
| Blue | GPIO 26, header pin 37 | 330 Ω resistor |
| Common cathode | GND, header pin 39 | direct |

GPIO 19 is also SPI1 MISO: the LED and the `spi1` overlay cannot be used
together. Without the `gpiod` library or with `LED_PINS` empty the LED stays
off and the agent runs normally.

**Hardware safety.** Raspberry Pi 5 GPIO is 3.3 V and not 5 V tolerant. Overvoltage destroys the RP1 chip, which is soldered to the board, so the Pi is lost. Connect the LEDs only between GPIO 13, 19
and 26 and GND, each through a 330 Ω resistor. Never connect them to pin 2
or 4 (5 V).

Don't start captures from the test page while the agent runs a session:
both need `/dev/pio0`.

## Capabilities

The agent scans `/sys` every 2 s for network interfaces, Bluetooth adapters,
serial ports, SPI and I2C devices and other USB devices, and checks the
onboard analyzer (`pi5la` binary and `/dev/pio0`, `id: onboard`) (D-38).
`GET /api/v1/node` returns `capabilities` and `capabilities_rev` next to the
`capture` block, which stays for older Cores. Every status has
`capabilities_rev`; the list is added on `reason: start` and whenever the
rev in Core's last 2xx reply differs, so Core must echo `capabilities_rev` in
that reply. The uplink interface is found once, at agent start. To test without hardware, set `SYS_ROOT` and `DEV_ROOT` in
`node.conf` to a fake tree.

## Try it without Core

`fake_core.py` accepts the status PUT with a shared token and prints each
status. It is only for the legacy `NODE_TOKEN` mode: it has no announce or
pairing routes. To try pairing, run `core/backend/tools/dev_with_agents.py`.

```bash
python3 node/agent/fake_core.py --port 8000 --token <token>
```

Then drive the agent with `curl`:

```bash
curl -H "Authorization: Bearer <token>" http://<pi-host>:8701/api/v1/node
```

## The API description for the Core team

```bash
python3 node/agent/node_agent.py --print-openapi > openapi.json
```

## Hardware safety

Raspberry Pi 5 GPIO is 3.3 V and not 5 V tolerant; overvoltage destroys the
RP1 chip and the Pi. Wire any external target through a 74LVC245 buffer with
series resistors (100–330 Ω) and a shared ground. Bare wires are safe only for
a loopback jumper between Pi header pins.

## Files

| File | Job |
|---|---|
| `node_agent.py` | Entry point: loads `node.conf`, builds everything, runs uvicorn |
| `agent_api.py` | Routes, token check, error format |
| `agent_state.py` | State machine and session folders; no HTTP |
| `agent_models.py` | Pydantic models for the request bodies |
| `agent_errors.py` | `AgentError` and the error codes |
| `capture_plan.py` | Checks channels against buses and the rate against the recorded block; builds `capture_plan.json` (D-34) |
| `capture_runner.py` | Builds the pi5la arguments from the plan with `web_ui/args.py`, starts and stops pi5la |
| `capabilities.py` | Scans `/sys` for hardware, reports changes with a rev (D-38) |
| `status_reporter.py` | Sends the status to Core on change and every 5 s |
| `fake_core.py` | Stand-in for Core's status endpoint; not installed on the Pi |
| `tests/` | Unit tests with a fake pi5la and the fake Core |
