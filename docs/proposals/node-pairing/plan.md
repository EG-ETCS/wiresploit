# Node pairing without IP addresses: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: use superpowers:subagent-driven-development
> to carry out this plan one task at a time. Steps use checkbox (`- [ ]`) syntax for tracking.
> Every task names the model to dispatch it on. All tasks run on **Sonnet**
> (`model: "sonnet"`). Reviewers run on Sonnet too, except the final
> whole-branch review, which runs on the session's own model.

**Goal:** Nodes find Core by mDNS with no IP addresses typed anywhere. An analyst pairs a new Node from Core with the code on its sticker, and an RGB LED on the Node shows its colour and state.

**Architecture:** Only Core advertises, as `_wiresploit-core._tcp`, carrying its `core_id`. The Node browses for it, announces itself while not paired, and sends status with its own per-Node token once paired. Core assigns the token and an LED colour at pairing and keeps them on its `/data` volume. The Node keeps its pairing in `pairing.json`, refuses every other Core, and drives an RGB LED from its state.

**Tech stack:** Python 3.11+, FastAPI and httpx (Core), FastAPI and the standard library (Node agent), `python-zeroconf` on both sides, `gpiod` v2 on the Pi, React with Vite and Vitest (web application).

**Spec:** [`index.html`](index.html) in this folder: the proposal, with every decision. Read sections 03 to 10 before starting a task. [`led.html`](led.html) shows the LED patterns moving.

## Branches

- Feature branch: `feature/node/BR-SEC-04-node-pairing`, cut from `node-core-integration-1`.
- Each task: its own branch `<area>/<task>` cut from the feature branch, for example `core/pairing-store`. Merge it back with `git merge --no-ff` once its tests pass.
- Commit only to the task branch. End every commit message with the co-author line the session gives.

## Global constraints

- Read `AGENTS.md`, then `node/AGENTS.md` or `core/AGENTS.md` for the side you change. Follow `docs/02_Engineering/01_Coding_Rules.md`: Black, Ruff, docstrings, errors that name the field at fault.
- Terminology: Core, Backend, Node, Capture, Actions, Online, Ready, Running, Unreachable. Never name a part `server`, `sniffer` or `probe`.
- UI and log text: plain, sentence case, units (`5 s`, `30 s`), no exclamation marks.
- mDNS service type: `_wiresploit-core._tcp.local.`. TXT keys: `core_id`, `api` (value `v1`), `events` (Fluent Bit HTTP input port).
- Timing: heartbeat 5 s. Core marks a paired Node Unreachable after 15 s without a heartbeat. A "Not paired" entry expires after 30 s without an announce. The Node treats Core as lost after 3 failed heartbeats in a row. Identify lasts 5 s.
- Pairing code: 10 characters from the RFC 4648 base32 alphabet (`A–Z`, `2–7`), shown and accepted as `XXXXX-XXXXX`. Compare it case-insensitively, ignore the dash, and use `hmac.compare_digest`.
- Per-Node token: `secrets.token_urlsafe(32)`.
- Palette, in this order: `red #FF2A2A`, `green #22E05A`, `blue #2F6BFF`, `yellow #FFD21F`, `cyan #1FE0E0`, `magenta #FF2FD0`, `orange #FF7A1A`, `purple #9B4DFF`. White (`#FFFFFF`) is never assigned. Messages carry the colour name, not the hex value.
- LED pins: `LED_PINS=13,19,26` (red, green, blue; header pins 33, 35, 37, GND on pin 39) in `node.conf`. Empty means no LED. Never use GPIO 2–9, 14, 15 or 20. GPIO 19 is SPI1 MISO, so the LED and the `spi1` overlay cannot be used together.
- File modes: `pairing.json` and `node.conf` are mode 600. Core's `/data/paired_nodes.json` is mode 600.
- No IP addresses, host names, user names or home folders in code, tests or docs. Write `<pi-host>`, `<core-host>`, `<install_dir>`.
- Never commit secrets. Tests use made-up tokens such as `"t" * 43`.

## Review focus

The five conditions the spec implies that are most likely to bite, and the task whose tests pin each one:

1. **Two Cores on one network.** A paired Node must ignore a second `_wiresploit-core._tcp` record with another `core_id`, even if that one answers first. Tested in Task 6 (`test_paired_node_ignores_other_core`) and Task 8 (`test_paired_reporter_never_sends_to_other_core`).
2. **Core comes back at a new address.** A paired Node must re-resolve by `core_id` and keep its pairing. Tested in Task 8 (`test_core_moves_keeps_pairing`).
3. **Pairing code typed by a person.** Lower case, the dash left out, or spaces around it must still match. Tested in Task 5 (`test_code_matches_ignores_case_dash_and_spaces`).
4. **Core restarts.** `core_id`, the paired Nodes, their tokens and colours must survive a restart of the Backend. Tested in Task 1 (`test_core_id_survives_restart`) and Task 2 (`test_store_survives_reload`).
5. **Core lost mid-capture.** The capture must stop and the session folder must close exactly once, even if more heartbeats fail afterwards. Tested in Task 8 (`test_core_lost_stops_capture_once`).

## Task map

| # | Task | Side | Depends on | Can run with |
|---|---|---|---|---|
| 1 | Core identity and mDNS advertiser | Core | none | 2, 5, 6, 9 |
| 2 | Pairing store and colour picker | Core | none | 1, 5, 6, 9 |
| 3 | Announce and status routes | Core | 1, 2 | 5, 6, 9 |
| 4 | Pair, identify and forget routes | Core | 1, 2, 3 | 7 |
| 5 | Node identity, pairing code and pairing record | Node | none | 1, 2, 6, 9 |
| 6 | Core finder | Node | none | 1, 2, 5, 9 |
| 7 | Node pairing routes | Node | 5 | 4 |
| 8 | Status reporter: announce, status, Core lost | Node | 5, 6, 7 | 10 |
| 9 | LED patterns and driver | Node | none | 1, 2, 5, 6 |
| 10 | Web application: Not paired, Pair, Identify, Forget | Core | 3, 4 | 8 |
| 11 | Wiring, docs and end-to-end check | Both | all | none |

Subagent-driven development runs one implementer at a time. Use the "Depends on" column for order: 1, 2, 5, 6, 9, then 3, 7, then 4, 8, then 10, then 11.

---

### Task 1: Core identity and mDNS advertiser

**Model:** Sonnet · **Branch:** `core/mdns-advertiser`

**Files:**
- Create: `core/backend/app/node/core_identity.py`
- Create: `core/backend/app/node/advertiser.py`
- Modify: `core/backend/app/config.py`: add `data_dir` (`WIRESPLOIT_DATA_DIR`, default `/data`), `mdns` (`WIRESPLOIT_MDNS`, `on` or `off`, default `on`), `events_port` (`WIRESPLOIT_EVENTS_PORT`, default the Fluent Bit HTTP input port already used in `core/backend/tools/fluent-bit/`), `api_port` (`WIRESPLOIT_API_PORT`, default `8000`)
- Modify: `core/backend/requirements.txt`: add `zeroconf`
- Test: `core/backend/tests/test_core_identity.py`, `core/backend/tests/test_advertiser.py`

**Interfaces:**
- Produces: `load_core_id(data_dir: Path) -> str` returns the UUID in `data_dir/core_id`, creating it (`uuid.uuid4()`, mode 600) when missing.
- Produces: `class CoreAdvertiser` with `__init__(self, core_id: str, api_port: int, events_port: int, zeroconf_factory=AsyncZeroconf)`, `async start() -> None`, `async stop() -> None`, and `service_info() -> ServiceInfo`. Instance name `Wiresploit Core <first 8 chars of core_id>`. TXT `core_id`, `api=v1`, `events=<events_port>`.

- [ ] **Step 1: Write the failing tests**
  - `test_core_id_created_once`: the first call creates the file and returns a UUID string; a second call returns the same value.
  - `test_core_id_survives_restart`: write the file, make a new call against the same folder, get the same value back.
  - `test_core_id_file_mode_600`: `stat.S_IMODE(os.stat(path).st_mode) == 0o600`.
  - `test_service_info_fields`: `service_info()` has type `_wiresploit-core._tcp.local.`, port `8000`, and `properties[b"core_id"] == core_id.encode()`, `properties[b"api"] == b"v1"`, `properties[b"events"] == b"<events_port>"`.
  - `test_start_registers_and_stop_unregisters`: with a fake `zeroconf_factory` that records calls, `start()` calls `async_register_service` once and `stop()` calls `async_unregister_service` and `async_close`.
- [ ] **Step 2: Run them and see them fail.** `cd core/backend && pytest tests/test_core_identity.py tests/test_advertiser.py -v`. Expected: ImportError.
- [ ] **Step 3: Implement** `core_identity.py` and `advertiser.py`. Let `zeroconf` pick the interfaces; do not put an address in the code.
- [ ] **Step 4: Wire it into the app.** In `core/backend/app/main.py`, store `app.state.core_id = load_core_id(settings.data_dir)`. When `settings.mdns` is on, start a `CoreAdvertiser` in the lifespan and stop it on shutdown. When it is off, log `mDNS advertising is off (WIRESPLOIT_MDNS=off)`.
- [ ] **Step 5: Run the tests and see them pass,** and also the full suite: `cd core/backend && pytest -q`.
- [ ] **Step 6: Commit.** `git commit -m "Core: keep a core_id and advertise _wiresploit-core._tcp by mDNS"`

---

### Task 2: Pairing store and colour picker

**Model:** Sonnet · **Branch:** `core/pairing-store`

**Files:**
- Create: `core/backend/app/node/pairing_store.py`
- Test: `core/backend/tests/test_pairing_store.py`

**Interfaces:**
- Produces: `PALETTE: tuple[str, ...] = ("red", "green", "blue", "yellow", "cyan", "magenta", "orange", "purple")`.
- Produces: `@dataclass(frozen=True) class PairedNode` with `node_id: str`, `name: str`, `address: str`, `token: str`, `led_color: str`, `paired_at: str` (ISO 8601 UTC), `last_seen: str` (ISO 8601 UTC).
- Produces: `class PairingStore` with `__init__(self, path: Path, clock=utc_now)`, `get(node_id) -> PairedNode | None`, `all() -> list[PairedNode]`, `by_token(token: str) -> PairedNode | None` (uses `hmac.compare_digest`), `add(node_id, name, address) -> PairedNode` (makes the token and colour, saves), `touch(node_id, address: str | None = None) -> None` (updates `last_seen` and moves the address; saves at most once every 30 s unless the address changed), `remove(node_id) -> bool`.
- Produces: `pick_color(paired: list[PairedNode]) -> str`.

- [ ] **Step 1: Write the failing tests**
  - `test_pick_first_free_color`: with red and green taken, `pick_color` returns `"blue"`.
  - `test_pick_reuses_longest_offline`: with all 8 taken and `last_seen` oldest on the `"orange"` Node, it returns `"orange"`.
  - `test_add_makes_token_and_color`: `len(node.token) >= 43`, and `node.led_color in PALETTE`.
  - `test_store_survives_reload`: `add`, then build a new `PairingStore` on the same path, and `get` returns an equal record.
  - `test_store_file_mode_600`.
  - `test_by_token_wrong_token_returns_none`.
  - `test_remove_unknown_returns_false`.
  - `test_write_is_atomic`: saving writes a temp file in the same folder and then calls `os.replace`. Patch `os.replace` to raise, and check that the old file is unchanged.
- [ ] **Step 2: Run them and see them fail.** `cd core/backend && pytest tests/test_pairing_store.py -v`
- [ ] **Step 3: Implement** `pairing_store.py`. The file is JSON, `{"version": 1, "nodes": [...]}`. Guard every write with a `threading.Lock`.
- [ ] **Step 4: Run the tests and see them pass.**
- [ ] **Step 5: Commit.** `git commit -m "Core: keep paired Nodes, their tokens and LED colours in /data"`

---

### Task 3: Announce and status routes

**Model:** Sonnet · **Branch:** `core/announce-status`

**Files:**
- Create: `core/backend/app/node/unpaired.py`
- Modify: `core/backend/app/node/status_router.py`
- Modify: `core/backend/app/node/directory.py`: add `PairedNodeDirectory`
- Modify: `core/backend/app/models/node.py`: `NodeTarget` gains `token: str | None = None`
- Modify: `core/backend/app/node/client.py`: send `node.token` when set, otherwise the shared token
- Modify: `core/backend/app/main.py`: build the store and the directories
- Test: `core/backend/tests/test_announce_status.py`, and update `core/backend/tests/test_node_agent.py` where the status contract changed

**Interfaces:**
- Consumes: `PairingStore`, `PairedNode` (Task 2).
- Produces: `class UnpairedNodes` with `__init__(self, ttl_s: float = 30.0, clock=time.monotonic)`, `announce(node_id, name, address) -> None`, `list() -> list[dict]` (keys `node_id`, `name`, `address`, `seen_s_ago`), `remove(node_id) -> None`, `get(node_id) -> dict | None`.
- Produces: `class PairedNodeDirectory(store: PairingStore)` implementing `NodeDirectory`: `configured_nodes()` returns a `NodeTarget(node_id, address, token)` for each paired Node.
- Produces: the route `POST /api/v1/nodes/announce` with body `{"node_id", "name", "address"}` → `200 {"core_id", "paired": false}`.
- Produces: `PUT /api/v1/nodes/{node_id}/status` now also returns `led_color`.
- Produces: `GET /api/v1/nodes/unpaired` → `{"nodes": UnpairedNodes.list()}` for the web application.

- [ ] **Step 1: Write the failing tests** with FastAPI's `TestClient` and a temp `data_dir`:
  - `test_announce_lists_node_as_unpaired`: after an announce, `GET /api/v1/nodes/unpaired` lists the Node.
  - `test_unpaired_entry_expires_after_30_s`: with a fake clock moved 31 s ahead, the list is empty.
  - `test_announce_bad_address_400`: the message names `address`.
  - `test_announce_from_paired_node_drops_pairing`: after an announce, `store.get(node_id) is None`, and the Node is in the unpaired list.
  - `test_status_with_node_token_ok_and_returns_color`: 200, and the body has `led_color == store.get(id).led_color`.
  - `test_status_with_wrong_token_401`.
  - `test_status_with_other_nodes_token_401`: Node A's token on Node B's path gets 401.
  - `test_status_moves_address`: a new `address` in the status updates the store.
  - `test_shared_token_still_works_for_env_nodes`: a Node in `WIRESPLOIT_NODES` with `WIRESPLOIT_NODE_TOKEN` gets 200.
  - `test_client_sends_per_node_token`: `NodeClient` sends `Authorization: Bearer <node.token>` when `NodeTarget.token` is set.
- [ ] **Step 2: Run them and see them fail.** `cd core/backend && pytest tests/test_announce_status.py -v`
- [ ] **Step 3: Implement.** In `main.py`, replace `AnnouncedNodeDirectory` with `PairedNodeDirectory`, in `CompositeNodeDirectory(PairedNodeDirectory(store), environment_nodes)`. Keep `AnnouncedNodeDirectory` only if a test still needs it; otherwise delete it. The status route accepts a Node's own token, or the shared token for a Node listed in `WIRESPLOIT_NODES`.
- [ ] **Step 4: Run the tests and see them pass,** then `cd core/backend && pytest -q`.
- [ ] **Step 5: Commit.** `git commit -m "Core: Nodes announce themselves until paired, then report with their own token"`

---

### Task 4: Pair, identify and forget routes

**Model:** Sonnet · **Branch:** `core/pair-routes`

**Files:**
- Create: `core/backend/app/node/pairing_router.py`
- Modify: `core/backend/app/node/client.py`
- Modify: `core/backend/app/main.py`: include the router
- Test: `core/backend/tests/test_pairing_router.py`

**Interfaces:**
- Consumes: `PairingStore` (Task 2), `UnpairedNodes` (Task 3), `app.state.core_id` (Task 1).
- Produces on `NodeClient`:
  - `async pair(address: str, code: str, token: str, core_id: str, led_color: str) -> None`
  - `async identify(address: str, color: str, seconds: int, token: str | None) -> None`
  - `async unpair(node: NodeTarget) -> None`
  - All three raise `NodeClientError` with the Node's status code.
- Produces these routes:
  - `POST /api/v1/nodes/{node_id}/pair`, body `{"code"}`. Returns 200 with the `PairedNode` minus the token. Returns 404 when the Node is not in the unpaired list, 403 when the Node says the code is wrong, and 409 when it is already paired. The record is saved only after the Node answers 200. When the Node refuses, nothing is kept.
  - `POST /api/v1/nodes/{node_id}/identify`. An unpaired Node is sent this Core's next free colour; a paired Node, its own colour and its token.
  - `DELETE /api/v1/nodes/{node_id}/pairing`. Calls `unpair`, then removes the record even when the Node cannot be reached, and returns `{"node_reached": bool}`.

- [ ] **Step 1: Write the failing tests** with a fake `NodeClient`:
  - `test_pair_saves_after_node_accepts`
  - `test_pair_wrong_code_403_saves_nothing`
  - `test_pair_already_paired_409_saves_nothing`
  - `test_pair_unknown_node_404`
  - `test_pair_sends_core_id_and_color`: the fake client received `core_id == app.state.core_id` and a colour in `PALETTE`.
  - `test_pair_response_has_no_token`
  - `test_identify_unpaired_uses_next_free_color`
  - `test_forget_removes_even_if_node_unreachable`: the fake raises `httpx.ConnectError`; the response says `node_reached: false`, and the store no longer has the Node.
- [ ] **Step 2: Run them and see them fail.** `cd core/backend && pytest tests/test_pairing_router.py -v`
- [ ] **Step 3: Implement** the router and the client methods. The Node routes are listed in Task 7.
- [ ] **Step 4: Run the tests and see them pass,** then `pytest -q`.
- [ ] **Step 5: Commit.** `git commit -m "Core: pair, identify and forget Nodes"`

---

### Task 5: Node identity, pairing code and pairing record

**Model:** Sonnet · **Branch:** `node/pairing-identity`

**Files:**
- Create: `node/agent/pairing.py`
- Create: `node/scripts/unpair.sh`: deletes `<install_dir>/pairing.json` after asking, then restarts the agent's systemd unit if there is one
- Modify: `node/lib/node_config.py`: add `PAIRING_CODE` (default empty), `LED_PINS` (default empty), `PAIRING_FILE` (default `<install_dir>/pairing.json`)
- Modify: `node/node.conf.example`: document the three settings, with no real values
- Modify: `node/scripts/setup_pi.sh`: create `PAIRING_CODE` when it is empty and print it as `Pairing code (write it on the sticker): XXXXX-XXXXX`
- Test: `node/agent/tests/test_pairing.py`

**Interfaces:**
- Produces: `read_node_id(path="/sys/firmware/devicetree/base/serial-number", fallback: str = "") -> str` returns the serial with whitespace and NUL removed, in lower case. When the file is missing, it returns `fallback` (the agent passes `NODE_NAME`, so dev machines still work).
- Produces: `new_pairing_code() -> str` in the form `XXXXX-XXXXX`.
- Produces: `code_matches(expected: str, given: str) -> bool`.
- Produces: `@dataclass class Pairing` with `core_id: str`, `token: str`, `led_color: str`, `paired_at: str`.
- Produces: `class PairingFile(path)` with `load() -> Pairing | None` (returns None for a missing or corrupt file, and logs which), `save(p: Pairing) -> None` (atomic, mode 600), and `clear() -> None`.

- [ ] **Step 1: Write the failing tests**
  - `test_read_node_id_strips_nul_and_lowercases`: given a file holding `b"10000000ABCDEF12\x00"`, it returns `"10000000abcdef12"`.
  - `test_read_node_id_missing_uses_fallback`
  - `test_new_code_format`: matches `^[A-Z2-7]{5}-[A-Z2-7]{5}$`, and 100 codes are all different.
  - `test_code_matches_ignores_case_dash_and_spaces`: `code_matches("ABCDE-FGH23", " abcdefgh23 ")` is True, and `code_matches("ABCDE-FGH23", "ABCDE-FGH24")` is False.
  - `test_code_matches_empty_expected_is_false`
  - `test_pairing_file_roundtrip_and_mode`
  - `test_pairing_file_corrupt_returns_none`
  - `test_clear_missing_file_is_fine`
- [ ] **Step 2: Run them and see them fail.** `cd node && python -m pytest agent/tests/test_pairing.py -v`
- [ ] **Step 3: Implement** `pairing.py` (use `secrets.choice` over the base32 alphabet), the config keys, the `setup_pi.sh` step and `unpair.sh`. Run `bash -n` on both scripts.
- [ ] **Step 4: Run the tests and see them pass,** then `node/scripts/test.sh` (or `cd node && python -m pytest -q`).
- [ ] **Step 5: Commit.** `git commit -m "Node: serial number as node_id, a pairing code and a pairing record"`

---

### Task 6: Core finder

**Model:** Sonnet · **Branch:** `node/core-finder`

**Files:**
- Create: `node/agent/core_finder.py`
- Modify: `node/agent/requirements.txt`: add `zeroconf`
- Test: `node/agent/tests/test_core_finder.py`

**Interfaces:**
- Produces: `@dataclass(frozen=True) class CoreRecord` with `core_id: str`, `url: str` (`http://<host>:<port>`), and `events_url: str | None` (`http://<host>:<events>` when TXT has `events`).
- Produces: `record_from_info(info) -> CoreRecord | None` returns None when `core_id` is missing or `api` is not `v1`. It prefers an IPv4 address.
- Produces: `class CoreFinder` with:
  - `__init__(self, zeroconf_factory=Zeroconf, clock=time.monotonic)`
  - `start()` and `stop()`
  - `cores() -> list[CoreRecord]`: every Core seen, newest first
  - `find(core_id: str) -> CoreRecord | None`
  - `on_change: Callable[[], None] | None`
- Produces: `fixed_core(core_url: str) -> CoreRecord` for the `CORE_URL` override. Its `core_id` is `""`, which means it is unknown until the first reply from that Core.

- [ ] **Step 1: Write the failing tests.** Build `ServiceInfo` objects by hand; no network.
  - `test_record_from_info_reads_txt`
  - `test_record_without_core_id_ignored`
  - `test_record_wrong_api_ignored`
  - `test_two_cores_both_listed`
  - `test_paired_node_ignores_other_core`: with two records, `find("A")` returns A's record and never B's.
  - `test_removed_service_disappears`
  - `test_updated_address_replaces_old`
- [ ] **Step 2: Run them and see them fail.** `cd node && python -m pytest agent/tests/test_core_finder.py -v`
- [ ] **Step 3: Implement** with `zeroconf.ServiceBrowser` and a listener's `add_service`, `update_service` and `remove_service`. Keep the records in a dict keyed by service name, behind a lock.
- [ ] **Step 4: Run the tests and see them pass.**
- [ ] **Step 5: Commit.** `git commit -m "Node: find Cores on the network by mDNS"`

---

### Task 7: Node pairing routes

**Model:** Sonnet · **Branch:** `node/pairing-routes`

**Files:**
- Modify: `node/agent/agent_api.py`
- Modify: `node/agent/agent_state.py`: `NodeAgent` gains `pairing: Pairing | None` and `name`. `node_id` becomes the serial. `node_info()` adds `paired: bool` and `name`.
- Modify: `node/agent/agent_models.py`: the body models below
- Test: `node/agent/tests/test_agent_pairing.py`

**Interfaces:**
- Consumes: `PairingFile`, `Pairing`, `code_matches` (Task 5).
- Produces: `create_app(agent, token, pairing_file, pairing_code, identify=None)`. `token` stays the `NODE_TOKEN` override. `identify(color: str, seconds: int)` is a callable that Task 9 supplies. When it is None, identify is accepted and does nothing.
- Produces: `NodeAgent.on_pairing_change: Callable[[], None] | None`, called after pairing and after unpairing.
- Produces these routes:
  - `POST /api/v1/pair`, body `PairBody{code, token, core_id, led_color}`. Returns 200 `{"paired": true}`. Returns 403 `{"error": "wrong pairing code"}`, and 409 `{"error": "already paired with another Core"}` (same `core_id` with the right code gives 200, so the call can be repeated). `led_color` must be in the palette, otherwise 422 naming `led_color`.
  - `DELETE /api/v1/pairing`. Needs the paired token. Returns 200 `{"paired": false}`.
  - `POST /api/v1/identify`, body `{color, seconds}` (1–30). No token while not paired; the paired token once paired.
  - Every existing route that needs a token accepts the paired token, or `NODE_TOKEN` when one is set.

- [ ] **Step 1: Write the failing tests** with `TestClient`:
  - `test_pair_right_code_saves_pairing`: `pairing.json` exists, and `GET /api/v1/node` shows `paired: true`.
  - `test_pair_wrong_code_403_nothing_saved`
  - `test_pair_again_same_core_200`
  - `test_pair_other_core_409`
  - `test_pair_bad_color_422`
  - `test_paired_token_opens_session_routes`
  - `test_unpair_needs_token`: with no token, 401.
  - `test_unpair_clears_file_and_calls_hook`
  - `test_identify_unpaired_no_token_ok`
  - `test_identify_paired_without_token_401`
  - `test_identify_seconds_out_of_range_422`
- [ ] **Step 2: Run them and see them fail.** `cd node && python -m pytest agent/tests/test_agent_pairing.py -v`
- [ ] **Step 3: Implement.** Update `node_agent.build()` to read `node_id` with `read_node_id(fallback=NODE_NAME)`, load the `PairingFile`, and pass both on.
- [ ] **Step 4: Run the tests and see them pass,** then run every Node test: `cd node && python -m pytest -q`.
- [ ] **Step 5: Commit.** `git commit -m "Node: pair, unpair and identify routes"`

---

### Task 8: Status reporter: announce, status, Core lost

**Model:** Sonnet · **Branch:** `node/reporter-pairing`

**Files:**
- Modify: `node/agent/status_reporter.py`
- Modify: `node/agent/node_agent.py`: build the reporter from `CoreFinder` and the pairing, not from `CORE_URL` and `NODE_TOKEN` alone
- Modify: `node/agent/agent_state.py`: add `on_core_lost()`, which stops the capture and closes the open session
- Test: `node/agent/tests/test_status_reporter.py` (extend it), `node/agent/tests/test_core_lost.py`

**Interfaces:**
- Consumes: `CoreFinder`, `CoreRecord`, `fixed_core` (Task 6). `PairingFile`, `Pairing` (Task 5). `NodeAgent.on_pairing_change` (Task 7).
- Produces: `StatusReporter.__init__(self, get_status, finder, get_pairing, address_for, clock, send_put=http_put_json, send_post=http_post_json, heartbeat_s=5, lost_after=3, on_core_lost=None, on_led_color=None, on_revoked=None)`.
  - `get_pairing() -> Pairing | None`
  - `address_for(core: CoreRecord) -> str` (the agent's own URL as seen from that Core)
  - `on_led_color(name: str)` is called with the `led_color` from each status reply
  - `on_revoked()` is called on a 401 from the paired Core; the agent then clears `pairing.json`
- Produces: `StatusReporter.mode -> "looking" | "unpaired" | "paired" | "lost"`, read by Task 9's LED.
- Produces: `http_post_json(url, body, timeout=...) -> (status, body)`.

Behaviour, once per tick:
- **No pairing:** POST `/api/v1/nodes/announce` to every Core in `finder.cores()`. With none found, `mode = "looking"`; otherwise `"unpaired"`.
- **Paired:** `core = finder.find(pairing.core_id)`, or the `CORE_URL` override. With no Core, the tick counts as failed. Otherwise PUT status with the pairing token. After `lost_after` failures in a row, set `mode = "lost"` and call `on_core_lost()` **once**, then keep looking. The next success sets `mode = "paired"` again.
- **401 from the paired Core:** call `on_revoked()`, then continue as not paired. This replaces today's "stop reporting".

- [ ] **Step 1: Write the failing tests** with a fake finder and fake senders, so no threads run. Call `tick()` directly.
  - `test_unpaired_announces_to_every_core`: with two Cores, two POSTs, each with `node_id`, `name` and `address`.
  - `test_unpaired_no_core_mode_looking`
  - `test_paired_reporter_never_sends_to_other_core`: with Cores A and B and pairing on A, only A gets a request.
  - `test_core_moves_keeps_pairing`: after A's record changes address, the next PUT goes to the new URL.
  - `test_led_color_from_reply_passed_on`
  - `test_401_unpairs_and_announces_next_tick`
  - `test_core_lost_stops_capture_once`: after 5 failed ticks, `on_core_lost` was called exactly once and `mode == "lost"`.
  - `test_core_back_after_lost_mode_paired`
  - In `test_core_lost.py`: `test_on_core_lost_stops_capture_and_closes_session`, using the fake pi5la already in `node/agent/tests/fake_pi5la.py`. The session folder is closed, and `state` is Ready.
- [ ] **Step 2: Run them and see them fail.** `cd node && python -m pytest agent/tests/test_status_reporter.py agent/tests/test_core_lost.py -v`
- [ ] **Step 3: Implement.** Split the loop into `tick()` (one round, used by the tests) and `_run()` (a thread that calls `tick()`, then waits `heartbeat_s`, or less when `notify()` fires). Keep the capabilities behaviour from D-38 as it is.
- [ ] **Step 4: Run the tests and see them pass,** then every Node test.
- [ ] **Step 5: Commit.** `git commit -m "Node: announce until paired, report to its own Core, stop the capture when Core is lost"`

---

### Task 9: LED patterns and driver

**Model:** Sonnet · **Branch:** `node/led`

**Files:**
- Create: `node/agent/led.py`
- Test: `node/agent/tests/test_led.py`

**Interfaces:**
- Produces: `PALETTE_RGB: dict[str, tuple[int, int, int]]` holding the 8 palette colours and `"white": (255, 255, 255)`.
- Produces: `brightness(pattern: str, t: float) -> float` (0.0–1.0), for these patterns:
  - `"breathing"`: `0.12 + 0.88 * (0.5 - 0.5 * cos(2π t / 3))`
  - `"slow_blink"`: on for 0.5 s, off for 1.5 s
  - `"identify"`: on for 0.25 s, off for 0.25 s
  - `"identify_fast"`: on for 0.15 s, off for 0.15 s
  - `"steady"`: 1
  - `"pulse"`: `0.35 + 0.65 * (0.5 - 0.5 * cos(2π t / 1.2))`
  - `"off"`: 0
- Produces: `choose(mode: str, agent_state: str, led_color: str | None, identify: tuple[str, float] | None, now: float) -> tuple[str, str]`, which returns `(color_name, pattern)` following this table:

  | Input | Output |
  |---|---|
  | identify active (`now < until`), not paired | (identify colour, `"identify"`) |
  | identify active, paired | (`led_color`, `"identify_fast"`) |
  | mode `looking` or `lost` | (`"white"`, `"breathing"`) |
  | mode `unpaired` | (`"white"`, `"slow_blink"`) |
  | paired, `Running` | (`led_color`, `"pulse"`) |
  | paired, any other state | (`led_color`, `"steady"`) |

- Produces: `class GpiodPwmDriver(pins: tuple[int, int, int], chip="/dev/gpiochip0", hz=200)` with `set(rgb: tuple[float, float, float])` (each 0–1) and `close()`. It uses software PWM in its own thread and refuses pins in `{2,3,4,5,6,7,8,9,14,15,20}` with a `ValueError` naming the pin.
- Produces: `class NullDriver`, with the same methods doing nothing.
- Produces: `class LedController(driver, get_mode, get_state, clock=time.monotonic, fps=50)` with `start()`, `stop()`, `set_color(name)`, and `identify(color: str, seconds: int)`.
- Produces: `make_driver(led_pins: str) -> GpiodPwmDriver | NullDriver`, which returns `NullDriver` for an empty string or when `gpiod` cannot be imported, and logs which.

- [ ] **Step 1: Write the failing tests** (no hardware):
  - `test_breathing_range`: over 100 samples in 0–3 s, min ≥ 0.12 and max ≤ 1.0.
  - `test_slow_blink_timing`: `brightness("slow_blink", 0.2) == 1`, `brightness("slow_blink", 1.0) == 0`, `brightness("slow_blink", 2.2) == 1`.
  - `test_pulse_never_off`: min ≥ 0.35.
  - One test per row of the `choose` table: `test_choose_identify_unpaired`, `test_choose_identify_paired`, `test_choose_looking`, `test_choose_lost`, `test_choose_unpaired`, `test_choose_running`, `test_choose_ready`.
  - `test_identify_expires`: at `until + 0.01` it is back to the normal pattern.
  - `test_driver_refuses_capture_pins`: `GpiodPwmDriver((2, 19, 26))` raises `ValueError` mentioning `GPIO 2`.
  - `test_make_driver_empty_is_null`
- [ ] **Step 2: Run them and see them fail.** `cd node && python -m pytest agent/tests/test_led.py -v`
- [ ] **Step 3: Implement** `led.py`.
- [ ] **Step 4: Run the tests and see them pass.**
- [ ] **Step 5: Commit.** `git commit -m "Node: RGB LED patterns and a gpiod driver"`

---

### Task 10: Web application: Not paired, Pair, Identify, Forget

**Model:** Sonnet · **Branch:** `core/pairing-ui`

**Files:**
- Modify: `core/frontend/src/features/nodes/lib/nodeList.js`: map `pairing` and `ledColor`
- Modify: `core/frontend/src/features/nodes/hooks/useNodes.js`: also poll `GET /api/v1/nodes/unpaired` every 5 s
- Modify: `core/frontend/src/features/nodes/components/NodesSidebar.jsx`, `NodeList.jsx`: a colour dot before each paired Node's name, and the "Not paired" group with Identify and Pair buttons
- Create: `core/frontend/src/features/nodes/components/PairNodeDialog.jsx`
- Modify: `core/frontend/src/features/nodes/components/NodeSettingsDialog.jsx`: a "Forget Node" button with a confirm step
- Create: `core/frontend/src/features/nodes/lib/pairingCode.js`
- Test: `core/frontend/src/features/nodes/lib/nodeList.test.js`, `core/frontend/src/features/nodes/lib/pairingCode.test.js`

**Interfaces:**
- Consumes: the Core routes from Tasks 3 and 4.
- Produces: `normalizeCode(text: string) -> string` returns `XXXXX-XXXXX` in upper case, or `''`. `isCompleteCode(text: string) -> boolean`.
- Produces: `LED_HEX` in `nodeList.js`, mapping the 8 colour names to the hex values in the global constraints.

UI text (exact):
- Group heading: `Not paired`
- Buttons: `Identify`, `Pair`, `Forget Node`
- Dialog title: `Pair <name>`
- Field label: `Pairing code`, placeholder `XXXXX-XXXXX`, help `On the sticker on the Node.`
- Errors:
  - 403: `That code does not match this Node.`
  - 409: `This Node is paired with another Core. Reset it on the Node first.`
  - 404: `This Node is no longer announcing. Check it is on and on this network.`
- Forget confirm: `Forget <name>? It goes back to Not paired and needs its sticker code to pair again.`

- [ ] **Step 1: Write the failing tests**
  - `normalizeCode`: `" abcde fgh23 "` gives `"ABCDE-FGH23"`, `"abc"` gives `""`, and characters outside the base32 set give `""`.
  - `nodeList`: an unpaired entry gets `pairing: 'none'` and lands in the not-paired group; `ledColor: 'cyan'` maps to `#1FE0E0`.
- [ ] **Step 2: Run them and see them fail.** `cd core/frontend && npm test -- --run nodes`
- [ ] **Step 3: Implement.** Follow `docs/02_Engineering/02_Design_System.md`: the dot is 10 px, with a 1 px `--ws-line` ring so yellow and white stay visible on a light background, and the Node's name always sits next to the dot.
- [ ] **Step 4: Run the tests and see them pass,** then `npm test -- --run` and `npm run build`.
- [ ] **Step 5: Check in the browser.** Run `core/backend/tools/dev_with_agents.py` and `npm run dev`. A dev agent with no pairing appears under Not paired. Pair it with its `PAIRING_CODE`; it moves to the paired group with a colour dot. Forget it; it returns to Not paired.
- [ ] **Step 6: Commit.** `git commit -m "Web application: pair, identify and forget Nodes, colour dots"`

---

### Task 11: Wiring, docs and end-to-end check

**Model:** Sonnet · **Branch:** `node/pairing-docs`

**Files:**
- Modify: `node/agent/node_agent.py`: build `CoreFinder`, `LedController` (from `make_driver(LED_PINS)`), and the reporter. Connect `reporter.on_led_color → led.set_color`, the API's `identify → led.identify`, `reporter.on_core_lost → agent.on_core_lost`, `reporter.on_revoked → pairing_file.clear`, and `agent.on_pairing_change → reporter.notify`.
- Modify: `node/agent/fake_core.py` and `core/backend/tools/dev_with_agents.py`: dev agents get a `PAIRING_CODE`, print it, and use `CORE_URL`, because mDNS may not work in the dev container.
- Modify: `docs/03_Documentation/Node/decisions.md`: add D-39 from the proposal, and mark D-37's registration part as replaced by D-39.
- Modify: `docs/03_Documentation/Core/decisions.md`: add C-24 from the proposal.
- Modify: `node/AGENTS.md`, `core/AGENTS.md`, `node/agent/README.md`, `core/README.md`: the new settings (`PAIRING_CODE`, `LED_PINS`, `WIRESPLOIT_DATA_DIR`, `WIRESPLOIT_MDNS`), host networking for the Backend container, the `/data` volume, `unpair.sh`, and the LED wiring with the hardware safety paragraph copied from the proposal.
- Test: `node/agent/tests/test_node_agent_build.py`

- [ ] **Step 1: Write the failing test** `test_build_wires_reporter_led_and_identify`: with `LED_PINS=""` and a fake finder, `build()` returns an app whose `POST /api/v1/identify` reaches `LedController.identify`, and whose reporter's `on_core_lost` is `agent.on_core_lost`.
- [ ] **Step 2: Run it and see it fail,** then implement the wiring, then see it pass.
- [ ] **Step 3: Write the docs.** Copy the D-39 and C-24 text from the proposal's section 12.
- [ ] **Step 4: Run the full check.** `cd node && python -m pytest -q`, `cd core/backend && pytest -q`, `cd core/frontend && npm test -- --run && npm run build`, `black --check` and `ruff check` on the changed Python.
- [ ] **Step 5: End-to-end on the dev setup.** With `dev_with_agents.py` running, check by hand: an agent announces → it shows under Not paired → Pair → `PUT status` returns `led_color` → stop the Backend for 20 s during a capture → the agent's session folder is closed and its log says the capture stopped because Core was lost → start the Backend → the Node is Ready again with the same colour.
- [ ] **Step 6: Commit.** `git commit -m "Wire pairing, the Core finder and the LED into the Node agent; D-39, C-24 and docs"`

**Not covered by these tasks** (report it in the final review): mDNS across the real lab network, the real LED on a Pi 5, and Docker host networking on each teammate's machine. These need the hardware and are checked by a person. Until the RGB LED arrives, the bench has three single-colour LEDs (red on GPIO 13, green on GPIO 19, blue on GPIO 26): check every pattern and its timing on them, but not mixed colours such as yellow or cyan, which show as separate lights.

> **Hardware safety, for whoever wires the LED:** Raspberry Pi 5 GPIO is 3.3 V and not 5 V tolerant. Overvoltage destroys the RP1 chip, which is soldered to the board, so the Pi is lost. Connect the LED only between GPIO 13, 19 and 26 (header pins 33, 35, 37) and GND (pin 39), each colour through a 330 Ω resistor. Never connect it to pin 2 or 4 (5 V).
