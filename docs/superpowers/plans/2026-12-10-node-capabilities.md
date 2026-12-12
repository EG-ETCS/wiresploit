# Node Capabilities Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each Node detects what is attached when it starts and on every plug or
unplug. It reports its **capabilities** to Core once per change. Core shows them
in a Capabilities tab, limits capture settings to them, and refuses a start that
needs one that is missing.

**Architecture:** A stdlib thread in the Node agent polls Linux's `/sys` every
2 s. It reads the device class folders (`net`, `bluetooth`, `tty`, `spi_master`,
`i2c-adapter`) plus every USB device that no class claims, and builds a list and a
hash rev. The status reporter sends the full list on `start` and whenever Core's
acknowledged rev differs. Otherwise heartbeats carry only the rev. Core stores the
list in memory on `NodeStatus`, echoes its rev, guards Start, and the React Node
dialog gets a Capabilities tab.

**Tech Stack:** Python 3 stdlib (Node agent, unittest or pytest), FastAPI and
pydantic (Core backend, pytest), React with Vite and vitest (Core frontend).

**Spec:** the Context and Design sections at the end of this file. The first
execution step copies them to
`docs/superpowers/specs/2026-12-10-node-capabilities-design.md`, and copies this
plan to `docs/superpowers/plans/2026-12-10-node-capabilities.md`.

## Global Constraints

- Branch: task branch `node/capabilities` cut from `node-core-integration-1`, merged back with `git merge --no-ff` when every test passes.
- Node agent code uses the **stdlib only**. No new dependency in `node/agent/requirements.txt`.
- Detection is **universal**: no VID:PID or brand table anywhere. Unclassed USB devices are shown by name only.
- UI word: **Capabilities**. Never "Hardware". Capabilities appear **only** in the Capabilities tab of the Node dialog. They are not in the node list row and not in Overview.
- Poll interval `CAPS_POLL_S = 2.0`.
- `capture_supported` is `true` only for `id == "onboard"`.
- Core keeps capabilities **in memory** only, with no Elasticsearch change.
- A Node whose capabilities are unknown (`None`, an older agent) is **never** blocked from starting.
- Coding rules `docs/02_Engineering/01_Coding_Rules.md`: module docstring header (Module/Purpose/Owner), Black and Ruff, and sentence-case UI text with no exclamation marks.
- Never commit hostnames, IPs or home paths. Test fixtures use `tmp_path` trees.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Scan while a device is being unplugged.** A sysfs file vanishes mid-read. Expect no crash, a partial or previous list, and correction on the next scan. (Task 1: `test_vanishing_file_is_skipped`.)
2. **USB device with no `product` or `serial` file**, which cheap clones often lack. Expect name `"unknown USB device"` and id `usb-<usb_path>`. (Task 1: `test_usb_without_product`.)
3. **Core restarts while a Node keeps running.** Core answers `capabilities_rev: null`, and the Node must resend the full list on its next send, not wait for a hardware change. (Task 3: `test_resends_list_when_core_forgot`.)
4. **Rev-only heartbeat before Core has any list**, for example after a lost first send. Core must not wipe or invent a list and must echo `null`. (Task 4: `test_rev_only_without_list_keeps_none`.)
5. **Old agent with no capabilities fields.** Start must still work and the tab must show "This Node did not report its capabilities." (Task 5: `test_start_allowed_when_capabilities_unknown`. Task 6: `shows unknown message`.)

---

## Phase 1: Node detection

### Task 1: Capability scan (`capabilities.py`)

**Files:**
- Create: `node/agent/capabilities.py`
- Test: `node/agent/tests/test_capabilities.py`

**Interfaces:**
- Produces:
  - `scan(sys_root: str = "/sys", dev_root: str = "/dev", pi5la_bin: str = "", channels: list[int] = (), max_rate: str = "", uplink_ifname: str | None = None) -> tuple[list[dict], str]` returns `(records sorted by id, rev)`.
  - `compute_rev(records: list[dict]) -> str` returns the first 12 hex digits of the sha256 of `json.dumps(records, sort_keys=True, separators=(",", ":"))`.
  - Record shape: `{"id", "kind", "name", "available": bool, "capture_supported": bool, "detail": dict}`. `kind` is one of `logic_analyzer|network|bluetooth|serial|spi|i2c|usb`.

The test tree mimics the kernel layout. Folder `sys/devices/pci0/usb1/1-1.2/` holds
the files `idVendor`, `idProduct`, `product`, `serial`, `bDeviceClass`, and a
`driver` symlink. `sys/class/net/eth1` is a symlink to
`.../1-1.2/1-1.2:1.0/net/eth1`, and its `device` symlink points to the interface
folder. `sys/bus/usb/devices/1-1.2` is a symlink to the device folder. Write one
helper `make_usb(tree, path, vid, pid, product=None, serial=None, cls="00")` and
one helper `make_class(tree, cls, name, parent=None, files={})`.

- [ ] **Step 1: Write the failing tests**
  - `test_onboard_available`: binary file exists and `dev/pio0` exists. Expect the record `{"id":"onboard","kind":"logic_analyzer","available":True,"capture_supported":True,"detail":{"channels":[1,2,4,8],"base_gpio":2,"max_rate":"200M"}}`.
  - `test_onboard_missing_pio`: no `dev/pio0`. Expect `available is False` and `detail["reason"] == "/dev/pio0 missing"`.
  - `test_onboard_missing_binary`: expect `detail["reason"] == "pi5la binary missing"`.
  - `test_network_classes`: `lo` is skipped. `wlan0` with a `wireless/` dir gives `detail["wireless"] is True`. `operstate` is read. `uplink_ifname="eth0"` gives `detail["uplink"] is True` on eth0 only.
  - `test_usb_nic_gets_usb_fields`: eth1 under USB `0bda:8153` has `detail["usb_id"] == "0bda:8153"` and `detail["usb_path"] == "1-1.2"`, and **no** separate `usb-1-1.2` record.
  - `test_bluetooth_skips_connections`: `hci0` and `hci0:256` give only `bluetooth-hci0`.
  - `test_serial_filter`: `ttyUSB0`, `ttyACM0` and `ttyAMA0` are kept. `tty1` and `ttyS0` are dropped.
  - `test_unclaimed_usb_by_name`: `1d50:6002` with product "Ubertooth One" gives `{"id":"usb-1-1.3","kind":"usb","name":"Ubertooth One","capture_supported":False}` with `detail["usb_id"] == "1d50:6002"`.
  - `test_hubs_skipped`: `bDeviceClass` "09" and `usb1` give no record.
  - `test_usb_without_product`: name is "unknown USB device".
  - `test_vanishing_file_is_skipped`: monkeypatch the read helper so it raises `FileNotFoundError` for one device. `scan` still returns the other records.
  - `test_rev_stable_and_changes`: the same tree gives the same rev twice, and adding a USB device changes it.
- [ ] **Step 2: Run** `cd node/agent && python3 -m pytest tests/test_capabilities.py -v`. Expected: FAIL, `ModuleNotFoundError: capabilities`.
- [ ] **Step 3: Implement** `scan`, `compute_rev`, and the private helpers `_read(path) -> str | None` (catches `OSError`), `_usb_parent(path) -> tuple[str | None, dict]`, `_driver(path) -> str | None`, `_detect_onboard`, `_detect_classes` and `_detect_unclaimed_usb`. Class walking is one generic loop over a table of `(folder, kind, name_filter)`. `id` is `f"{kind}-{name}"`. Every class record has `available: True` and `capture_supported: False`. A USB device is "claimed" when any class entry's realpath is under its realpath.
- [ ] **Step 4: Run** the same command. Expected: all PASS.
- [ ] **Step 5: Commit** `git commit -m "Detect Node capabilities from /sys device classes"`

### Task 2: Watcher and agent wiring

**Files:**
- Modify: `node/agent/capabilities.py` (add the watcher)
- Modify: `node/agent/agent_state.py:115-127,170-184,234-252`
- Modify: `node/agent/node_agent.py:88-110`
- Test: `node/agent/tests/test_capabilities.py`, `node/agent/tests/test_agent_state.py`

**Interfaces:**
- Consumes: `scan`, `compute_rev` (Task 1).
- Produces:
  - `CapabilityWatcher(scan_fn: Callable[[], tuple[list, str]], on_change: Callable[[list, str], None], poll_s: float = CAPS_POLL_S)`, with `.start()`, `.stop(timeout=5.0)` and `.scan_now() -> bool` (True when the rev changed).
  - `NodeAgent.set_capabilities(records: list[dict], rev: str) -> None`, `NodeAgent.capabilities_rev: str | None`.
  - `node_info(full=True)` gains `"capabilities"` and `"capabilities_rev"`, and keeps `"capture"` = the onboard record's `detail`. `"functions"` lists `"capture"` only when onboard is available.
  - `status()` gains `"capabilities_rev"`. It never carries the list.
  - `interface_for_ip(ip: str) -> str | None` in `capabilities.py`: stdlib `fcntl.ioctl(SIOCGIFADDR=0x8915)` over `socket.if_nameindex()`.

- [ ] **Step 1: Write the failing tests**
  - `test_watcher_fires_on_change_only`: give the watcher a fake `scan_fn` that returns rev "a", then "a", then "b". `on_change` is called twice: once for the initial "a" and once for "b".
  - `test_watcher_keeps_last_on_error`: `scan_fn` raises `OSError`. `on_change` is not called and the watcher keeps running.
  - In `test_agent_state.py`, `test_node_info_carries_capabilities`: after `set_capabilities([...onboard...], "abc")`, `node_info()["capabilities_rev"] == "abc"` and `node_info()["capture"] == onboard["detail"]`.
  - In `test_agent_state.py`, `test_status_has_rev_not_list`: `"capabilities" not in status()` and `status()["capabilities_rev"] == "abc"`.
- [ ] **Step 2: Run** `cd node/agent && python3 -m pytest tests/test_capabilities.py tests/test_agent_state.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the watcher (a daemon thread with an `Event` wait, the same pattern as `StatusReporter`), the `NodeAgent` changes, and `interface_for_ip`. In `node_agent.py`, replace the hardcoded `capabilities = {...}` dict. Build `scan_fn` with `functools.partial(scan, sys_root=config.get("SYS_ROOT") or "/sys", dev_root=config.get("DEV_ROOT") or "/dev", pi5la_bin=config.get_pi5la_bin(), channels=list(args_module.VALID_CHANNELS), max_rate=f"{int(args_module.PIO_CLOCK_HZ/1e6)}M", uplink_ifname=interface_for_ip(<ip from local_address>))`. Set `on_change = lambda recs, rev: (agent.set_capabilities(recs, rev), reporter and reporter.notify())`. Call `watcher.scan_now()` **before** `reporter.start()` so the `start` send carries the list. Add `SYS_ROOT` and `DEV_ROOT` (empty by default) to `node/node.conf.example`.
- [ ] **Step 4: Run** the whole Node suite: `cd node/agent && python3 -m pytest tests -v`. Expected: all PASS, including the existing 68.
- [ ] **Step 5: Commit** `git commit -m "Watch /sys for capability changes and expose them on GET /node"`

## Phase 2: Reporting protocol

### Task 3: Status reporter sends the list on start and on rev mismatch

**Files:**
- Modify: `node/agent/status_reporter.py:108-128,195-215`
- Modify: `node/agent/fake_core.py` (store the list and rev, echo the rev)
- Test: `node/agent/tests/test_status_reporter.py`

**Interfaces:**
- Consumes: `NodeAgent.status()["capabilities_rev"]`, plus a new constructor argument `get_capabilities: Callable[[], list[dict]]` (pass `lambda: agent.capabilities`).
- Produces:
  - `http_put_json(...) -> tuple[int, dict]`: the body is parsed JSON, or `{}` on a parse error.
  - `StatusReporter.acked_rev: str | None`, updated from each 2xx body's `capabilities_rev`.
  - `build(reason)` adds `"capabilities"` when `reason == "start"` or `acked_rev != body["capabilities_rev"]`.
  - `FakeCore.capabilities: dict[node_id, list]`. Its reply is `{"node_id", "state", "capabilities_rev"}`.

- [ ] **Step 1: Write the failing tests**
  - `test_start_send_carries_list`: the first body FakeCore receives has `"capabilities"` in it.
  - `test_heartbeat_omits_list_after_ack`: the later heartbeat bodies have no `"capabilities"` key.
  - `test_resends_list_when_core_forgot`: clear FakeCore's stored rev in the middle of the run, so it answers `null`. The next send carries the list.
  - `test_change_sends_list`: change the rev in the get_status stub and call `notify()`. The next body has `reason == "change"` and the new list.
  - Update the existing tests that stub `send` to return `(code, {})`.
- [ ] **Step 2: Run** `cd node/agent && python3 -m pytest tests/test_status_reporter.py -v`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement** the changes to `http_put_json`, `send_once` (store `acked_rev` from the body on 2xx) and `build`, plus the FakeCore echo. Pass `get_capabilities` in `node_agent.py`.
- [ ] **Step 4: Run** the whole Node suite. Expected: all PASS.
- [ ] **Step 5: Commit** `git commit -m "Send Node capabilities on start and when Core's rev differs"`

## Phase 3: Core backend

### Task 4: Store capabilities and echo the rev

**Files:**
- Modify: `core/backend/app/models/node.py:51-55`
- Modify: `core/backend/app/node/service.py:75-90`
- Modify: `core/backend/app/node/status_router.py:34-60`
- Test: `core/backend/tests/test_node_agent.py`

**Interfaces:**
- Produces:
  - `NodeStatus.capabilities: list[dict[str, Any]] | None = None`, `NodeStatus.capabilities_rev: str | None = None`. They reach the frontend through the existing node status list.
  - `NodeService.record_status` keeps the stored list and rev when the body has only `capabilities_rev`. It replaces both when the body has `capabilities`.
  - `NodeService.capabilities(node_id) -> list[dict] | None`.
  - The router response is `{"node_id", "state", "capabilities_rev": <stored or None>}`.

Note: `record()` rebuilds `NodeStatus`, so the capabilities must be carried across
that call, not lost on every state change.

- [ ] **Step 1: Write the failing tests**
  - `test_status_with_list_is_stored`: PUT a status with `capabilities` and rev `"r1"`. The response has `capabilities_rev == "r1"` and the node list shows the list.
  - `test_rev_only_keeps_list`: a second PUT with only `capabilities_rev: "r1"` keeps the list.
  - `test_rev_only_without_list_keeps_none`: the first PUT has only a rev. The response has `capabilities_rev is None` and the list is `None`.
  - `test_state_change_keeps_capabilities`: after `send_session` moves the node to READY, the list is still there.
- [ ] **Step 2: Run** `cd core/backend && python -m pytest tests/test_node_agent.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the model fields, the service storage (a `self._capabilities: dict[str, tuple[list, str]]` merged into `NodeStatus` in `record` and `statuses`), and the router echo.
- [ ] **Step 4: Run** `cd core/backend && python -m pytest -v`. Expected: all PASS, including the existing 104.
- [ ] **Step 5: Commit** `git commit -m "Keep Node capabilities in Core and echo their rev"`

### Task 5: Refuse Start when a Node cannot capture

**Files:**
- Modify: `core/backend/app/node/service.py`
- Modify: `core/backend/app/session/service.py:197-225`
- Test: `core/backend/tests/test_session_dut.py`

**Interfaces:**
- Consumes: `NodeService.capabilities(node_id)` (Task 4).
- Produces: `NodeService.missing_capability(node_id: str) -> str | None`. It returns the reason when the stored list has `onboard` with `available: False` ("pi5la binary missing", "/dev/pio0 missing") or has no `onboard`. It returns `None` when the list is `None` (unknown) or onboard is available.

- [ ] **Step 1: Write the failing tests**
  - `test_start_refused_when_onboard_unavailable`: Start raises `Conflict` with the message `"Node pi5la-02 cannot capture: /dev/pio0 missing"`, and no node got `POST /start`.
  - `test_start_allowed_when_capabilities_unknown`: no capabilities are stored, and Start proceeds as before.
- [ ] **Step 2: Run** `cd core/backend && python -m pytest tests/test_session_dut.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `missing_capability`. In `SessionService.start`, after `targets` is known and **before** `_send_pending`, collect the reasons and raise `Conflict` joined by `"; "`.
- [ ] **Step 4: Run** the whole Core suite. Expected: all PASS.
- [ ] **Step 5: Commit** `git commit -m "Refuse Start on a Node whose logic analyzer is unavailable"`

## Phase 4: Core frontend

### Task 6: Capabilities tab

**Files:**
- Create: `core/frontend/src/features/nodes/components/CapabilitiesTab.jsx`
- Create: `core/frontend/src/features/nodes/lib/capabilities.js`
- Create: `core/frontend/src/features/nodes/lib/capabilities.test.js`
- Modify: `core/frontend/src/features/nodes/components/NodeSettingsDialog.jsx:88,310-360` (the `TABS` constant gets `{id:'capabilities', label:'Capabilities'}` last)
- Modify: `core/frontend/src/features/nodes/nodes.css`

**Interfaces:**
- Consumes: `node.capabilities` (an array or null) from the node status (Task 4).
- Produces:
  - `groupCapabilities(list) -> Array<{kind, label, items}>`. The order is `logic_analyzer, network, bluetooth, serial, spi, i2c, usb`. The labels are `Logic analyzer, Network, Bluetooth, Serial, SPI, I2C, USB`.
  - `capabilityStatus(item) -> {tone: 'ok'|'muted'|'error', text}`. That is "Available" for an available item that supports capture, "Detected, capture not supported yet" for an available item that doesn't, and `detail.reason` when unavailable.

- [ ] **Step 1: Write the failing tests** (vitest):
  - `groups in fixed kind order` (an empty kind is omitted).
  - `status text for onboard, detected, unavailable`.
  - `shows unknown message`: `groupCapabilities(null)` returns `null`. The tab renders "This Node did not report its capabilities."
- [ ] **Step 2: Run** `cd core/frontend && npx vitest run src/features/nodes/lib/capabilities.test.js`. Expected: FAIL.
- [ ] **Step 3: Implement** the lib and the tab. Each row shows the name, a secondary line (`usb_id` or `driver`, plus an "Uplink to Core" tag when `detail.uplink`), and the status. Follow `docs/02_Engineering/02_Design_System.md` and the existing `nodes.css` tokens. Nothing is added to the node list row or Overview.
- [ ] **Step 4: Run** `cd core/frontend && npx vitest run`. Expected: all PASS, including the existing 34.
- [ ] **Step 5: Commit** `git commit -m "Add a Capabilities tab to the Node dialog"`

### Task 7: Capture tab follows the logic analyzer's capability

**Files:**
- Modify: `core/frontend/src/features/nodes/lib/captureConfig.js` (`recordedWidth`, `allowedRates` and `MAX_RATE_MSA` stay; add a filter)
- Modify: `core/frontend/src/features/nodes/components/CaptureChannels.jsx`
- Test: `core/frontend/src/features/nodes/lib/captureConfig.test.js`

**Interfaces:**
- Consumes: `node.capabilities` (Task 4).
- Produces: `onboardLimits(capabilities) -> {available: boolean|null, reason?: string, widths: number[]}`. `null` capabilities give `{available: null, widths: [1,2,4,8]}`, which is unknown and so unchanged.

- [ ] **Step 1: Write the failing tests**
  - `onboardLimits with channels [1,2,4]` gives `widths` `[1,2,4]`.
  - `unavailable onboard` gives `available: false` and the reason.
  - `null capabilities keep today's behaviour`.
- [ ] **Step 2: Run** `npx vitest run src/features/nodes/lib/captureConfig.test.js`. Expected: FAIL.
- [ ] **Step 3: Implement** `onboardLimits`. `CaptureChannels` refuses to place a channel that would need a width not in `widths`. When `available === false` it shows "No logic analyzer on this Node: <reason>" and disables editing.
- [ ] **Step 4: Run** `npx vitest run`. Expected: all PASS.
- [ ] **Step 5: Commit** `git commit -m "Limit capture settings to the Node's logic analyzer capability"`

## Phase 5: Docs and end-to-end check

### Task 8: Decision, context docs and live check

**Files:**
- Modify: `docs/03_Documentation/Node/decisions.md` (append **D-38. Nodes detect their capabilities and report them to Core**, covering the Decision, Why and Date 2026-12-10, in D-37's format)
- Modify: `node/AGENTS.md`, `node/agent/README.md` (the module, the `GET /node` and status fields, `SYS_ROOT`/`DEV_ROOT`)
- Create: `docs/superpowers/specs/2026-12-10-node-capabilities-design.md`, `docs/superpowers/plans/2026-12-10-node-capabilities.md`

- [ ] **Step 1:** Write the docs.
- [ ] **Step 2:** Run all three suites: Node, Core and the frontend. Expected: all PASS.
- [ ] **Step 3:** Live check. Build a fake tree in the scratchpad (onboard plus eth0 and one USB "Ubertooth One"). Start the Core dev server with the agents (`core/backend/tools/dev_with_agents.py`, with `SYS_ROOT`/`DEV_ROOT` pointed at the tree) and `npm run dev` through `.claude/launch.json` and `preview_start`. Open the Node dialog's Capabilities tab and take a screenshot. Then remove the USB folder and confirm the row disappears within 7 s. Then remove `dev/pio0` and confirm Start shows the 409 message.
- [ ] **Step 4: Commit** `git commit -m "Record D-38: Node capabilities"`, then merge `node/capabilities` into `node-core-integration-1` with `--no-ff`.
- Not verifiable here: a real Ubertooth or UART cable on the Pi. Report this as open.

---

# Spec (design approved in conversation)

## Context
A Node can do more than onboard bus capture: USB Bluetooth, UART cables, Wi-Fi
dongles and Ubertooth can add more. Today `GET /api/v1/node` sends a hardcoded
`capture` block (`node/agent/node_agent.py:93`). Nothing detects hardware, and
Core ignores capabilities. Goal: detect at start and on plug or unplug, and report
once per change. Core uses the list to (1) show it in a Capabilities tab, (2) limit
the capture settings, and (3) refuse a start that needs missing capability.

Decisions with the user:
- Universal detection by Linux device class, with no device table.
- Unclassed USB devices (Ubertooth) are shown by name only.
- Poll `/sys` every 2 s. pyudev and udev rules were rejected after a comparison.
- All three Core uses are in scope.
- UI word "Capabilities", in a dedicated tab only.
- Only onboard capture exists. Everything else is shown with
  `capture_supported: false`.

## Detection sources
| Linux folder | `kind` |
|---|---|
| `/sys/class/net/<if>` (not `lo`); `wireless/` gives Wi-Fi | `network` |
| `/sys/class/bluetooth/hciN` (skip names with `:`) | `bluetooth` |
| `/sys/class/tty/ttyUSB*`, `ttyACM*`, `ttyAMA*` | `serial` |
| `/sys/class/spi_master/*`, `/sys/class/i2c-adapter/*` | `spi`, `i2c` |
| `/sys/bus/usb/devices/*` not claimed above, hubs skipped | `usb` (name only) |
| pi5la binary plus `/dev/pio0` | `logic_analyzer`, `id: onboard` |

USB fields (`usb_id`, `product`, `serial`, `usb_path`) come from following the
`device` symlink up to the folder with `idVendor`. `driver` comes from the
`driver` symlink. `uplink` is matched from `local_address()`'s IP. A spike on a
real Linux PC found eth, Wi-Fi, Intel BT (`8087:0aaa` via btusb), and unclassed
USB devices (Logitech receiver, webcam) correctly.

## Protocol
`capabilities_rev` is the first 12 hex digits of the sha256 of the canonical list.
The Node status always carries the rev. The full list goes with `reason: start`,
and whenever Core's 2xx reply `capabilities_rev` differs from the current one.
Core keeps the list in memory, so after a restart it answers `null` and gets the
list again. `GET /node` returns the list too.
