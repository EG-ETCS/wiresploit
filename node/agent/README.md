# Node agent

The HTTP API Core uses to control this Node (D-33). It opens sessions, starts
and stops Capture, and sends the Node's status to Core. It is the only
program that starts `pi5la`.

The full API, with request and response examples, is in the proposal:
`docs/proposals/core-node-control/index.html`.

## Run it

Set these in `node.conf` (see `node.conf.example`):

```
CORE_URL=http://<core-host>:8000
NODE_TOKEN=<the token Core made for this Node>
```

Then, on the Pi:

```bash
python3 <install_dir>/agent/node_agent.py
```

It listens on `0.0.0.0:8701` (`AGENT_HOST`, `AGENT_PORT`). Its first status
report adds this Node to the Core at `CORE_URL`, under `NODE_NAME` (D-37). Needs `fastapi`,
`uvicorn` and `pydantic` (`requirements.txt`; on Debian Trixie,
`python3-fastapi python3-uvicorn python3-pydantic`).

Don't start captures from the test page while the agent runs a session:
both need `/dev/pio0`.

## Try it without Core

`fake_core.py` accepts the status PUT the way Core will and prints each
status:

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
| `status_reporter.py` | Sends the status to Core on change and every 5 s |
| `fake_core.py` | Stand-in for Core's status endpoint; not installed on the Pi |
| `tests/` | Unit tests with a fake pi5la and the fake Core |
