# Core UI: navigation, theme, home cards and session export — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the way between Core's home screen and session screen, let the
theme switch without a restart, make the Node and DUT cards useful, and move
session export from the browser into Core's Backend.

**Architecture:** The two screens stay. The rules (routes, top bar contents,
card text, DUT summaries, the folder name) go into small pure modules with
`node --test` tests. The React components only render what those modules
return. The Backend gets one export module, hooked into the existing session
sync loop, and two routes.

**Tech Stack:** React 18 + Vite (`core/frontend`, tests with
`node --test`), FastAPI + pydantic (`core/backend`, tests with pytest). No new
dependencies.

**Spec:** `docs/superpowers/specs/2026-12-19-core-ui-navigation-and-home-design.md`

## Global Constraints

- Two separate screens: home (workspace) and session screen (Live timeline, Analysis, Injection). They're never merged.
- Home is unreachable while capture is running. The Home button stays disabled with the title "Stop capture to leave this page".
- Node states are written only as Online, Ready, Running, Unreachable. Removing a pairing is always called "Unpair".
- A Node's colour is its LED colour when it has one, otherwise its configured colour, in every view.
- Analysis Engines are not changed. No Pi metrics. No router library, no new npm or pip packages.
- Plain, exact, sentence-case UI text with units (`2 s ago`, `3.3 V`). No exclamation marks.
- One task branch per part, cut from `node-core-integration-1`, merged back with `git merge --no-ff` once tests pass: `core/home-navigation`, `core/theme-live-switch`, `core/home-cards`, `core/session-export`.
- Parts 1 and 2 both touch `App.jsx` and `main.jsx`: do Part 2 after Part 1 is merged.
- Frontend tests: `cd core/frontend && npm test`, 121 passing at the start. Backend tests: `cd core/backend && ../../.venv/bin/python -m pytest -q`.
- Frontend changes are also checked in the browser (`preview_start` `core-frontend` against the running Core).

## Review Focus

1. **A `#/duts/<id>` address for a DUT that no longer exists** (old bookmark, deleted data): expect the DUTs page with "This DUT was not found.", not a blank page. Test in Task 2.
2. **A reload on `#/session` with no open session and no stored tab:** expect home, not an empty timeline. Test in Task 1 (`resolveStartRoute`).
3. **"Close and continue" when Close fails** (Backend 409 or a Node error): expect the setup not to open, and the error shown in the confirmation. Test in Task 3 (`closeThenSetup`).
4. **Exporting a session with 0 events:** expect a folder with an empty `events.ndjson` and a `SHA256SUMS` that still checks. Test in Task 11.
5. **Session names unsafe for folders** (`/`, `:`, 200 characters, only dots): expect the same safe name the frontend makes today. Test in Task 11, using the same vectors as `sessionFolder.test.js`.

---

## Part 1: navigation (branch `core/home-navigation`)

### Task 1: Hash routes

**Files:**
- Create: `core/frontend/src/app/homeRoute.js`
- Test: `core/frontend/src/app/homeRoute.test.js`

**Interfaces:**
- Produces:
  - `ROUTE` = `{ WELCOME:'welcome', SESSIONS:'sessions', NEW_SESSION:'new-session', NODES:'nodes', DUTS:'duts', DUT_DETAILS:'dut-details', ENGINES:'engines', PLUGINS:'plugins', SETTINGS:'settings', SESSION:'session' }`
  - `parseRoute(hash: string) -> { name: string, dutId: string | null }`: unknown → WELCOME
  - `routeHash(route: { name, dutId? }) -> string`
  - `parentRoute(route) -> { name, dutId: null }`: DUT_DETAILS → DUTS, NEW_SESSION opened from SESSIONS is handled by history, everything else → WELCOME
  - `resolveStartRoute(route, { isRecording: boolean, hasOpenSession: boolean, hasStoredTab: boolean }) -> route`

- [ ] **Step 1: Write the failing tests**

```js
test('each page has its own address', () => {
  assert.equal(routeHash({ name: ROUTE.NODES }), '#/nodes')
  assert.equal(routeHash({ name: ROUTE.DUT_DETAILS, dutId: 'DUT-80b1' }), '#/duts/DUT-80b1')
  assert.equal(routeHash({ name: ROUTE.WELCOME }), '#/')
  assert.equal(routeHash({ name: ROUTE.SESSION }), '#/session')
})
test('addresses read back to the same page', () => {
  assert.deepEqual(parseRoute('#/duts/DUT-80b1'), { name: ROUTE.DUT_DETAILS, dutId: 'DUT-80b1' })
  assert.deepEqual(parseRoute('#/new-session'), { name: ROUTE.NEW_SESSION, dutId: null })
  assert.deepEqual(parseRoute(''), { name: ROUTE.WELCOME, dutId: null })
  assert.deepEqual(parseRoute('#/nonsense'), { name: ROUTE.WELCOME, dutId: null })
  assert.deepEqual(parseRoute('#/duts/bad id!'), { name: ROUTE.DUTS, dutId: null })
})
test('a DUT page goes up to the DUTs, other pages to the welcome page', () => {
  assert.equal(parentRoute({ name: ROUTE.DUT_DETAILS, dutId: 'D' }).name, ROUTE.DUTS)
  assert.equal(parentRoute({ name: ROUTE.SETTINGS }).name, ROUTE.WELCOME)
})
test('a recording always opens the session screen', () => {
  assert.equal(resolveStartRoute({ name: ROUTE.NODES }, { isRecording: true, hasOpenSession: true, hasStoredTab: false }).name, ROUTE.SESSION)
})
test('the session screen with nothing to show falls back to home', () => {
  assert.equal(resolveStartRoute({ name: ROUTE.SESSION }, { isRecording: false, hasOpenSession: false, hasStoredTab: false }).name, ROUTE.WELCOME)
  assert.equal(resolveStartRoute({ name: ROUTE.SESSION }, { isRecording: false, hasOpenSession: false, hasStoredTab: true }).name, ROUTE.SESSION)
})
```

- [ ] **Step 2: Run it and check it fails.** Run: `cd core/frontend && node --test src/app/homeRoute.test.js`. Expected: FAIL, module not found.
- [ ] **Step 3: Implement `homeRoute.js`.** DUT IDs use the Backend's ID rule `/^[A-Za-z0-9_-]{1,64}$/` (as in `sessionTabs.js`).
- [ ] **Step 4: Run it and check it passes.** Expected: PASS, 5 tests.
- [ ] **Step 5: Commit.** `git commit -m "Core UI: hash routes for home pages and the session screen"`

### Task 2: Use the routes in App and HomeScreen; Home button; no File menu

**Files:**
- Create: `core/frontend/src/app/useHashRoute.js`
- Modify: `core/frontend/src/App.jsx`, `core/frontend/src/features/start/HomeScreen.jsx`, `core/frontend/src/app/Navbar.jsx`, `core/frontend/src/app/AppContext.jsx` (JSDoc)
- Delete: `core/frontend/src/app/FileMenu.jsx`

**Interfaces:**
- Consumes: Task 1.
- Produces: `useHashRoute() -> { route, go(route), back() }`. `go` sets `location.hash`. `back` calls `history.back()` when the previous entry was in-app (track a depth counter in `sessionStorage` key `wiresploit.navDepth`), otherwise `go(parentRoute(route))`. `navigation` in AppContext gains `route`, `go`, `back`. `showStart` becomes `go({name: ROUTE.WELCOME})`.

- [ ] **Step 1: Replace `isStartShown` in `App.jsx`.** The session screen shows when `route.name === ROUTE.SESSION`. Apply `resolveStartRoute` once the first session read finishes. Keep the effect that sends a recording to the session screen.
- [ ] **Step 2: Drive `HomeScreen` from `route`.** Remove `rememberedSection` and the `section` state, and map `ROUTE` to the existing pages. The DUT details page gets the DUT from `listDuts` by `route.dutId`. If it isn't there, it shows the DUTs page with `This DUT was not found.` (`role="alert"`). The DUTs menu item is active on both `DUTS` and `DUT_DETAILS`. Back uses `navigation.back`.
- [ ] **Step 3: Navbar.** The back arrow becomes a Home button: icon `back` plus the text `Home`, class `btn btn-ghost`, same disabled rule and titles, calling `navigation.go({name: ROUTE.WELCOME})`. Remove `<FileMenu>` and its import, `showOpenSession` and the Open session dialog. Session setup from the session button stays.
- [ ] **Step 4: Run tests.** `npm test`: all pass (121 + 5).
- [ ] **Step 5: Check in the browser.**
  - Sessions → Create session → Home-screen Back returns to Sessions.
  - A reload on `#/duts/<id>` keeps the DUT page.
  - `#/duts/DUT-000000000000` shows "This DUT was not found."
  - The browser's back and forward buttons move between pages.
  - The Home button is disabled while capturing.
- [ ] **Step 6: Commit.** `git commit -m "Core UI: pages have addresses, Back goes back, Home replaces the File menu"`

### Task 3: Open-session strip on home and safe New session

**Files:**
- Create: `core/frontend/src/features/start/openSession.js`, `core/frontend/src/features/start/openSession.test.js`, `core/frontend/src/features/start/OpenSessionStrip.jsx`
- Modify: `core/frontend/src/features/start/HomeScreen.jsx`, `core/frontend/src/features/start/start.css`

**Interfaces:**
- Consumes: `session.current` (`{session_id, name, status}`, status `configured` | `running`), `capture.closeSession(sessionId)`, `session.refresh()`.
- Produces:
  - `openSessionStrip(current) -> null | { name: string, stateLabel: 'Ready' | 'Running' }`
  - `newSessionPrompt(current) -> null | string`
  - `closeThenSetup({ current, closeSession, refresh }) -> Promise<{ ok: true } | { ok: false, error: string }>`

- [ ] **Step 1: Write the failing tests**

```js
test('no strip when no session is open', () => {
  assert.equal(openSessionStrip(null), null)
})
test('the strip names the open session and its state', () => {
  assert.deepEqual(openSessionStrip({ name: 'Smart lock UART', status: 'configured' }), { name: 'Smart lock UART', stateLabel: 'Ready' })
  assert.deepEqual(openSessionStrip({ name: 'X', status: 'running' }), { name: 'X', stateLabel: 'Running' })
})
test('New session asks first while a session is open', () => {
  assert.equal(newSessionPrompt({ name: 'Smart lock UART', status: 'configured' }),
    'Smart lock UART is still open. Close it and set up a new session?')
  assert.equal(newSessionPrompt(null), null)
})
test('the setup opens only after Close succeeds', async () => {
  const calls = []
  const ok = await closeThenSetup({ current: { session_id: 'S-1' }, closeSession: async (id) => calls.push(id), refresh: async () => calls.push('refresh') })
  assert.deepEqual(ok, { ok: true }); assert.deepEqual(calls, ['S-1', 'refresh'])
})
test('a failed Close keeps the setup closed and says why', async () => {
  const result = await closeThenSetup({ current: { session_id: 'S-1' }, closeSession: async () => { throw new Error('Session S-1 is recording') }, refresh: async () => {} })
  assert.deepEqual(result, { ok: false, error: 'Session S-1 is recording' })
})
```

- [ ] **Step 2: Run it and check it fails.** Expected: FAIL, module not found.
- [ ] **Step 3: Implement `openSession.js`.**
- [ ] **Step 4: Run it and check it passes.**
- [ ] **Step 5: Render the strip on every home page.** It sits above the page content: `{name} · {stateLabel}` and a `btn` "Return to session" that calls `sessionTabs.selectLive()`, then `go({name: ROUTE.SESSION})`.
- [ ] **Step 6: New session.** When `newSessionPrompt` isn't null, the Welcome "New session" and Sessions "Create session" buttons open a small confirmation dialog (reuse `.modal` markup like `AddDutDialog`) with Cancel and `Close and continue` (`btn-primary`). On ok, go to `NEW_SESSION`. On error, show it in the dialog with `role="alert"`.
- [ ] **Step 7: Check in the browser.**
  - With the open "Decoder test" session, home shows the strip, and Return to session works.
  - New session asks first, and after Close and continue the old session appears in Sessions.
- [ ] **Step 8: Commit.** `git commit -m "Core UI: home shows the open session; New session closes it first after asking"`

### Task 4: The top bar follows the selected tab; Start capture needs a reachable Node

**Files:**
- Create: `core/frontend/src/app/topBar.js`, `core/frontend/src/app/topBar.test.js`
- Modify: `core/frontend/src/features/session/lib/sessionTabs.js` (+ its test), `core/frontend/src/app/Navbar.jsx`, `core/frontend/src/app/Navbar.css`

**Interfaces:**
- Consumes: `sessionTabs.activeTab` (`null` on Live), `session.current`, `session.nodes` (`[{node_id, state}]`, states `online|ready|recording|unreachable|error`).
- Produces:
  - Stored tabs gain `dutName: string | null` and `dutVoltage: number | null`, read in `openStoredTab` from `session.dut?.name` and `session.dut?.voltage_v`. Old saved tabs without them parse as `null`.
  - `topBarModel({ activeTab, current }) -> { mode: 'live' } | { mode: 'recorded', name, dutLabel, packetCount, liveLink: string | null }`. `dutLabel` is `"{dutName} · {voltage} V"` or `—`. `liveLink` is `current?.name ?? null`.
  - `canStartCapture(nodes) -> { ok: boolean, title: string }`

- [ ] **Step 1: Write the failing tests**

```js
test('the Live tab keeps the live bar', () => {
  assert.deepEqual(topBarModel({ activeTab: null, current: { name: 'Decoder test' } }), { mode: 'live' })
})
test('a recorded tab describes that session, read-only', () => {
  assert.deepEqual(
    topBarModel({ activeTab: { name: 'Session 2026-12-10 23:03', dutName: 'DUT 1', dutVoltage: 3.3, eventCount: 28 }, current: { name: 'Decoder test' } }),
    { mode: 'recorded', name: 'Session 2026-12-10 23:03', dutLabel: 'DUT 1 · 3.3 V', packetCount: 28, liveLink: 'Decoder test' })
})
test('no live link when no session is open', () => {
  assert.equal(topBarModel({ activeTab: { name: 'A', dutName: null, dutVoltage: null, eventCount: 0 }, current: null }).liveLink, null)
})
test('Start capture needs at least one reachable Node', () => {
  assert.deepEqual(canStartCapture([{ node_id: 'repi', state: 'unreachable' }]), { ok: false, title: 'No Node is reachable' })
  assert.deepEqual(canStartCapture([]), { ok: false, title: 'No Node is reachable' })
  assert.equal(canStartCapture([{ node_id: 'a', state: 'ready' }, { node_id: 'b', state: 'unreachable' }]).ok, true)
})
```

Add to `sessionTabs.test.js`:

```js
test('a stored tab keeps its DUT name and voltage', () => {
  const state = openStoredTab(initialTabsState(), { session_id: 'S-1', name: 'A', dut: { name: 'DUT 1', voltage_v: 3.3 } })
  assert.equal(state.tabs[0].dutName, 'DUT 1'); assert.equal(state.tabs[0].dutVoltage, 3.3)
})
```

- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement `topBar.js` and the `sessionTabs.js` fields.** `parseSavedTabs` fills missing fields with `null`.
- [ ] **Step 4: Run them and check they pass.**
- [ ] **Step 5: Navbar.**
  - In `recorded` mode, render the name, the DUT label, `{packetCount} packets`, a `status-badge is-idle` badge "Recorded · read-only", and, when `liveLink` is set, a `link-button` `Live: {liveLink} ›` that calls `sessionTabs.selectLive()`.
  - Hide the session button, the capture status, Start and Stop capture, Close session and Clear.
  - In `live` mode, nothing changes except Start capture: `disabled` when `!canStartCapture(session.nodes).ok`, with that title.
- [ ] **Step 6: Check in the browser.**
  - Load "Session 2026-12-10 23:03": the bar shows its DUT "DUT 1 · 3.3 V" and 28 packets, with no capture buttons.
  - The Live link returns to Decoder test.
  - Start capture is disabled while repi is Unreachable.
- [ ] **Step 7: Commit, then merge Part 1.** `git commit -m "Core UI: the top bar follows the selected tab; Start capture needs a reachable Node"`. Then `git checkout node-core-integration-1 && git merge --no-ff core/home-navigation`.

## Part 2: theme (branch `core/theme-live-switch`)

### Task 5: Switch theme without a restart; follow the system on first visit

**Files:**
- Modify: `core/frontend/src/shared/theme/theme.js`, `core/frontend/src/main.jsx`, `core/frontend/src/features/liveTimeline/components/TimelineLanes.jsx`, `core/frontend/src/features/nodes/components/CaptureChannels.jsx` (only if it caches colours)
- Test: `core/frontend/src/shared/theme/theme.test.js`

**Interfaces:**
- Produces: `initialTheme(saved: string | null, prefersDark: boolean) -> 'dark' | 'light'`. `readSavedTheme()` uses it with `localStorage` and `matchMedia('(prefers-color-scheme: dark)')`. The context value `theme.mode` is the redraw signal.

- [ ] **Step 1: Write the failing tests**

```js
test('a saved choice wins', () => {
  assert.equal(initialTheme('dark', false), 'dark')
  assert.equal(initialTheme('light', true), 'light')
})
test('with no saved choice the system setting decides, light by default', () => {
  assert.equal(initialTheme(null, true), 'dark')
  assert.equal(initialTheme(null, false), 'light')
  assert.equal(initialTheme('purple', false), 'light')
})
```

- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement.**
  - Remove `key={mode}` from `<App>` in `main.jsx`, and its comment.
  - Add `theme.mode` to the `useMemo` dependencies in `TimelineLanes.jsx` (line 29), read through `useAppContext()`. Do the same for any other `useMemo` or `useRef` that holds `LANES[..].color`. Find them with `grep -rn "LANES\[" src`.
  - `applyTheme` only saves when called from the toggle. The first visit doesn't save, so the system setting keeps deciding until the analyst picks.
- [ ] **Step 4: Run tests.** All pass.
- [ ] **Step 5: Check in the browser.**
  - Open a stored session tab, go home, switch theme, return: the tab is still open, and lane colours match the theme.
  - Clear `wiresploit.theme` with the emulated colour scheme set to light: the app opens light.
- [ ] **Step 6: Commit and merge.** `git commit -m "Core UI: switching theme keeps the app's state; first visit follows the system"`. Then `--no-ff` merge.

## Part 3: home cards (branch `core/home-cards`)

### Task 6: Core reports when each Node was last heard from

The spec's "Last report" needs a time, but `/nodes` only sends the fixed note "No status received for 15 seconds". The pairing store already keeps `last_seen` (updated by every heartbeat). This one-field Backend addition is the only Backend change in Part 3.

**Files:**
- Modify: `core/backend/app/models/node_configuration.py` (`NodeConfigurationResponse`), `core/backend/app/node/configuration_service.py:_views`
- Test: `core/backend/tests/test_pairing_router.py`

**Interfaces:**
- Produces: `NodeConfigurationResponse.last_seen: str | None` (ISO 8601 UTC, from `PairingStore.get(node_id).last_seen`; `None` for Nodes from `WIRESPLOIT_NODES` only).

- [ ] **Step 1: Write the failing test** `test_node_list_says_when_a_paired_node_was_last_heard_from`: pair a Node with the store's clock set to `2026-12-19T01:00:00Z`, send a heartbeat at `01:00:05Z`, and check that `GET /nodes` shows `last_seen == "2026-12-19T01:00:05Z"` for it. Follow the existing pairing tests' setup.
- [ ] **Step 2: Run it and check it fails.** `pytest tests/test_pairing_router.py -k last_heard -q`. Expected: FAIL, KeyError `last_seen`.
- [ ] **Step 3: Add the field and fill it in `_views`.**
- [ ] **Step 4: Run all Backend tests.** All pass.
- [ ] **Step 5: Commit.** `git commit -m "Core: the Node list says when each paired Node was last heard from"`

### Task 7: One word and one colour per Node; card text

**Files:**
- Modify: `core/frontend/src/features/nodes/lib/nodeList.js`, `core/frontend/src/features/nodes/lib/nodeList.test.js`

**Interfaces:**
- Consumes: Task 6 (`last_seen`).
- Produces:
  - `toUiNode` adds `lastSeen: string | null`.
  - `nodeColor(node) -> string`: `ledHex(node.ledColor) ?? node.config.color`.
  - `formatLastReport(lastSeenIso: string | null, nowMs: number) -> string`
  - `stateLabel` returns `'Unreachable'` (was `'Not heard from'`).
  - `listSummary` says `unreachable`.
  - `sessionNameFor(node, sessionNodes, current) -> string`: the open session's name when `sessionNodes` lists the Node with that `session_id`, else `—`.

- [ ] **Step 1: Write the failing tests.** Change the two existing assertions to `'Unreachable'` and `'3 paired, 1 unreachable'`, and add:

```js
test('the LED colour wins over the configured colour', () => {
  assert.equal(nodeColor({ ledColor: 'red', config: { color: '#c4a1ff' } }), ledHex('red'))
  assert.equal(nodeColor({ ledColor: null, config: { color: '#c4a1ff' } }), '#c4a1ff')
})
test('last report reads in seconds, then minutes, then hours', () => {
  const now = Date.parse('2026-12-19T01:10:00Z')
  assert.equal(formatLastReport('2026-12-19T01:09:58Z', now), '2 s ago')
  assert.equal(formatLastReport('2026-12-19T01:06:00Z', now), '4 min ago')
  assert.equal(formatLastReport('2026-12-18T22:10:00Z', now), '3 h ago')
  assert.equal(formatLastReport(null, now), '—')
  assert.equal(formatLastReport('2026-12-19T01:10:03Z', now), 'just now')
})
test('the session is named only for Nodes in it', () => {
  const current = { session_id: 'S-1', name: 'Smart lock UART' }
  assert.equal(sessionNameFor({ id: 'repi' }, [{ node_id: 'repi', session_id: 'S-1' }], current), 'Smart lock UART')
  assert.equal(sessionNameFor({ id: 'pi-c' }, [{ node_id: 'pi-c', session_id: null }], current), '—')
})
```

- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement.** A future time (clock skew) reads `just now`.
- [ ] **Step 4: Run them and check they pass.**
- [ ] **Step 5: Commit.** `git commit -m "Core UI: Node state words, colour rule and last-report text in one place"`

### Task 8: The Node card; Unpair; dialog wording; grid from the top

**Files:**
- Modify: `core/frontend/src/features/nodes/components/NodeTiles.jsx`, `core/frontend/src/features/nodes/components/NodesSidebar.jsx`, `core/frontend/src/features/nodes/components/NodeSettingsDialog.jsx` (lines ~400–420), `core/frontend/src/features/nodes/components/NodeList.jsx` (dot colour), `core/frontend/src/shared/components/TileGrid.jsx`, `core/frontend/src/shared/lib/tileColumns.js` (+ test, removed if unused), `core/frontend/src/features/start/start.css`

**Interfaces:**
- Consumes: Task 7, `useNodes().identifyNode(nodeId)`, `useNodes().forgetNode(nodeId)`, `useAppContext().session` for `sessionNameFor`.

- [ ] **Step 1: Card markup** (paired), per the spec and the mockup `node-card-v1-info.html`:
  - Head: a 30 px dot in `nodeColor(node)`, hollow when Unreachable, with a 13 px status light at the bottom right. The light is `--status-ok` for Online and Ready, `--text` for Running and `--status-err` for Unreachable. Then the name in mono and `stateLabel(node)` under it, in the state colour.
  - A `dl` with exactly three rows: `Last report` (`formatLastReport`, re-rendered every 1 s by a `useNow(1000)` tick in `NodeTiles`), `Address`, `Session`.
  - Footer: `Identify` (`btn`) on the left, `Unpair` (`btn btn-danger`) on the right. Both call `event.stopPropagation()`.
- [ ] **Step 2: Unpair.**
  - Disabled when the state is Running, with the title `Stop capture to unpair`.
  - The click opens the confirmation `Unpair {name}? It needs its pairing code to pair again.` (Cancel, and Unpair as `btn-danger`), then calls `forgetNode`.
  - Identify shows the existing `identifyNote` under the card.
- [ ] **Step 3: Faded Unreachable** (`.tile.is-offline`, kept). Unpaired cards: a dashed outline dot, `Not paired`, an Address row, Identify and Pair.
- [ ] **Step 4: Group headings** `Paired · {n}` and `Found on the network · {n}` (the second only when there's one or more). Replace the header `⚙` text with `<Icon name="gear" />`.
- [ ] **Step 5: Dialog.** "Forget Node" → "Unpair", and "Forgetting…" → "Unpairing…". The dot colour in `NodeList.jsx` and the dialog uses `nodeColor`.
- [ ] **Step 6: Grid.** `.tile-grid` becomes `display:grid; grid-template-columns:repeat(auto-fill, minmax(240px, 1fr)); justify-content:start`, and `.home-page-body` stops centring vertically for card pages. Remove `columnsFor` and its test if nothing else uses it.
- [ ] **Step 7: Run tests.** All pass.
- [ ] **Step 8: Check in the browser.**
  - repi's card and dialog dot are the same colour.
  - The card says Unreachable and is faded, and Last report counts up.
  - Unpair asks first, and is disabled on a Running Node.
  - Clicking the card opens settings, and clicking Identify does not.
- [ ] **Step 9: Commit.** `git commit -m "Core UI: Node cards show last report, address and session, with Identify and Unpair"`

### Task 9: DUT cards and the DUT details page

**Files:**
- Create: `core/frontend/src/features/session/lib/dutCards.js`, `core/frontend/src/features/session/lib/dutCards.test.js`
- Modify: `core/frontend/src/features/start/HomeScreen.jsx` (`DutsPage`, `DutDetailsPage`), `core/frontend/src/features/start/start.css`

**Interfaces:**
- Produces:
  - `summarizeDutSessions(storedSessions) -> Map<dut_id, { count: number, lastStartedAt: string }>`
  - `dutUsageLine(summary | undefined) -> string`
  - `dutSpecLine(dut) -> string`
  - `isListCut(duts, limit) -> boolean`

- [ ] **Step 1: Write the failing tests**

```js
test('sessions are counted per DUT with the latest start', () => {
  const map = summarizeDutSessions([
    { dut_id: 'D1', started_at: '2026-12-10T23:03:00Z' },
    { dut_id: 'D1', started_at: '2026-12-17T23:37:00Z' },
    { dut_id: 'D2', started_at: '2026-12-11T10:00:00Z' },
  ])
  assert.deepEqual(map.get('D1'), { count: 2, lastStartedAt: '2026-12-17T23:37:00Z' })
})
test('the usage line', () => {
  assert.equal(dutUsageLine({ count: 1, lastStartedAt: '2026-12-17T23:37:00Z' }), '1 session · last 2026-12-17')
  assert.equal(dutUsageLine({ count: 3, lastStartedAt: '2026-12-17T23:37:00Z' }), '3 sessions · last 2026-12-17')
  assert.equal(dutUsageLine(undefined), 'No sessions yet')
})
test('model and voltage on one line', () => {
  assert.equal(dutSpecLine({ model: 'esp32', voltage_v: 3.3 }), 'esp32 · 3.3 V')
  assert.equal(dutSpecLine({ model: null, voltage_v: 5 }), '— · 5.0 V')
})
test('the page says when the list stops at the limit', () => {
  assert.equal(isListCut(new Array(100), 100), true)
  assert.equal(isListCut(new Array(3), 100), false)
})
```

- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement.** The date is the UTC calendar date, as `formatRecorded` does. Voltages show one decimal.
- [ ] **Step 4: Run them and check they pass.**
- [ ] **Step 5: DUTs page.**
  - It loads `listDuts(DUT_LIMIT)` and `listStoredSessions()` together, with `DUT_LIMIT = 100`.
  - Each card shows: name, `dutSpecLine`, `dutUsageLine`, the ID in mono, and `See more ›`.
  - When `isListCut` is true, a hint says `Showing the newest 100 DUTs`.
  - If the sessions fail to load, the cards still show, with the usage line `—`.
- [ ] **Step 6: DUT details.**
  - Remove the `Description` row.
  - Content starts at the top (`is-top-left`).
  - Session links use `color: var(--text)` with underline on hover, not `--signal`.
- [ ] **Step 7: Check in the browser.** The two "Decoder test" cards differ by session count and date. The DUTs menu item stays active on the details page.
- [ ] **Step 8: Commit.** `git commit -m "Core UI: DUT cards show sessions and last use; DUT details tidied"`

### Task 10: Session details hide empty fields

**Files:**
- Modify: `core/frontend/src/features/session/lib/storedSessions.js` (+ test), `core/frontend/src/features/session/components/OpenSessionDialog.jsx` (details rows)

**Interfaces:**
- Produces: `splitDetails(rows: [label, value][]) -> { shown: [label, value][], missing: string[] }` (empty = `null`, `''` or `NO_VALUE`), and `missingLine(missing) -> string | null`.

- [ ] **Step 1: Write the failing test**

```js
test('empty details are named on one line instead of shown as dashes', () => {
  const { shown, missing } = splitDetails([['Operator', 'elansari'], ['Serial', '—'], ['Firmware', null], ['Clock domain', '']])
  assert.deepEqual(shown, [['Operator', 'elansari']])
  assert.equal(missingLine(missing), 'Not recorded yet: serial, firmware, clock domain')
  assert.equal(missingLine([]), null)
})
```

- [ ] **Step 2: Run it and check it fails.**
- [ ] **Step 3: Implement.** Labels are lowercased after the first word, as in the example.
- [ ] **Step 4: Run it and check it passes.**
- [ ] **Step 5: Use it in the Sessions page details panel.** `Packets 0` and `Bus errors 0` are real values and stay. Show `missingLine` as a `hint` under the rows.
- [ ] **Step 6: Check in the browser, commit, and merge Part 3.** `git commit -m "Core UI: session details hide fields with no value"`. Then the `--no-ff` merge.

## Part 4: session export (branch `core/session-export`)

### Task 11: Export module

**Files:**
- Create: `core/backend/app/session/export.py`
- Test: `core/backend/tests/test_session_export.py`

**Interfaces:**
- Consumes: `SessionService.read_stored_sessions()`, `SessionService.read_events_page(session_id, PageRequest)`.
- Produces:
  - `safe_name(text: str | None) -> str` and `session_folder_name(session: StoredSession) -> str`, matching `sessionFolder.js` exactly.
  - `class SessionExporter(service: SessionService, export_dir: Path)` with:
    - `async write(session_id: str) -> Path`: writes `session.json` (the `StoredSession` as JSON, indent 2), `events.ndjson` (pages of `EXPORT_PAGE_SIZE = 5000`, one event per line, `model_dump(mode="json")`) and `SHA256SUMS` (`"{hex}  session.json\n{hex}  events.ndjson\n"`). It writes into `export_dir/.{name}.partial/` first, then `os.replace`s it onto `export_dir/{name}/`, removing any older folder first.
    - `folder_for(session_id) -> Path | None`
  - It raises `NotFound` for an unknown or not-yet-stored session.

- [ ] **Step 1: Write the failing tests** (build the service as in `test_session_dut.py::build`, record sessions with the `record_session` and `stored_event` helpers, moved to `tests/session_helpers.py` and imported by both files):
  - `test_folder_names_match_the_frontend`: `safe_name('Door: test/1?') == 'Door_ test_1_'`, `safe_name('  ...') == 'session'`, `safe_name(None) == 'session'`, `len(safe_name('x'*200)) == 60`, `session_folder_name(name='Smart lock', id='S-1a2b') == 'Smart lock_S-1a2b'`.
  - `test_export_writes_details_events_and_checksums(tmp_path)`: 3 events. The folder has 3 lines in `events.ndjson`, `session.json["session_id"]` matches, and every line of `SHA256SUMS` equals `hashlib.sha256` of its file.
  - `test_export_of_a_session_with_no_events(tmp_path)`: `events.ndjson` is empty (0 bytes), and the checksum is the SHA-256 of empty bytes.
  - `test_export_leaves_no_partial_folder(tmp_path)`: make `read_events_page` raise `StorageUnavailable` on the second page. `write` raises, no `{name}/` folder exists, and no `.partial` folder is left.
  - `test_export_again_replaces_the_folder(tmp_path)`: export, add an event, export again: 4 lines.
  - `test_unknown_session_is_not_found(tmp_path)`.
- [ ] **Step 2: Run them and check they fail.** `pytest tests/test_session_export.py -q`. Expected: ImportError.
- [ ] **Step 3: Implement `export.py`.**
- [ ] **Step 4: Run them and check they pass, plus the full Backend suite.**
- [ ] **Step 5: Commit.** `git commit -m "Core: write a stored session to a folder with SHA256SUMS"`

### Task 12: Export when a session is counted or recounted; setting

**Files:**
- Modify: `core/backend/app/config.py` (docstring, `Settings.export_dir`, `load_settings`), `core/backend/app/session/service.py` (`run_sync`, constructor), `core/backend/app/main.py`
- Test: `core/backend/tests/test_session_export.py`

**Interfaces:**
- Consumes: Task 11.
- Produces:
  - `Settings.export_dir: Path` from `WIRESPLOIT_EXPORT_DIR`, default `data_dir / "sessions"`.
  - `SessionService(..., exporter: SessionExporter | None = None)`.
  - `count_stopped_sessions` and `recount_sessions` are unchanged. `run_sync` exports the IDs they return, and also exports each stored session that has no folder yet, once per Core start.

- [ ] **Step 1: Write the failing tests.**
  - `test_a_counted_session_is_exported(tmp_path)`: `record_session(counted=False)`, then run one `count_stopped_sessions` with `count_after_s=0` followed by the export step. The folder exists.
  - `test_a_recounted_session_is_exported_again(tmp_path)`: change the events and recount. The folder has the new line count.
  - `test_export_failure_does_not_stop_sync(tmp_path)`: an exporter that raises. The sync turn still completes and logs one warning.
  - `test_deleting_a_session_keeps_its_export(tmp_path)`: export, then `DELETE /sessions/{id}`, then check the folder still exists. This follows the spec's "left in place, may be evidence", which the team still has to confirm before merge.
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement.**
  - Make the sync steps return their IDs to a new `_export(ids)` step inside the same loop, with its own `try` so a failure is logged like the other steps.
  - Wire `SessionExporter(app.state.session_service, settings.export_dir)` in `main.py`, then pass it in after construction with `service.exporter = ...`, since the exporter needs the service.
  - Document `WIRESPLOIT_EXPORT_DIR` in the `config.py` docstring.
- [ ] **Step 4: Run all Backend tests.** All pass.
- [ ] **Step 5: Commit.** `git commit -m "Core: export each session when it is counted, to WIRESPLOIT_EXPORT_DIR"`

### Task 13: Export routes

**Files:**
- Modify: `core/backend/app/session/router.py`
- Test: `core/backend/tests/test_session_export.py`

**Interfaces:**
- Produces:
  - `GET /sessions/export-folder` → `{"folder": "<export_dir as text>"}`. It's declared **before** `/sessions/{session_id}`.
  - `GET /sessions/{session_id}/export` → `application/zip`, `Content-Disposition: attachment; filename="{folder name}.zip"`, containing the three files under `{folder name}/`. It writes the folder first when it's missing. Unknown session → 404. A session still open → 409 `Session {id} is not stored yet`.

- [ ] **Step 1: Write the failing tests.** These cover the zip names and content, the folder created on demand, 404, 409 on a configured session, and the export-folder route returning the configured path.
- [ ] **Step 2: Run them and check they fail.**
- [ ] **Step 3: Implement.** Build the zip with `zipfile` into a `SpooledTemporaryFile(max_size=32 MiB)` and return it with `StreamingResponse`.
- [ ] **Step 4: Run all Backend tests.**
- [ ] **Step 5: Commit.** `git commit -m "Core: download a stored session as a zip; report the export folder"`

### Task 14: Frontend uses Core's export; browser save folder removed; docs

**Files:**
- Delete: `core/frontend/src/features/session/lib/saveFolder.js`, `core/frontend/src/features/session/hooks/useAutoSave.js`, `core/frontend/src/features/session/lib/sessionFolder.js`, `core/frontend/src/features/session/lib/sessionFolder.test.js`
- Modify: `core/frontend/src/App.jsx` (remove `autoSave`), `core/frontend/src/app/AppContext.jsx` (JSDoc), `core/frontend/src/features/session/api.js` (`readExportFolder`, `sessionExportUrl`), `core/frontend/src/features/start/HomeScreen.jsx` (`SaveFolderSetting`), `core/frontend/src/features/session/components/OpenSessionDialog.jsx` (Download button)
- Create: `core/AGENTS.md` (first version), with a decision entry in it, or in a Core decisions file if the team has one by then.

**Interfaces:**
- Consumes: Task 13.
- Produces:
  - `readExportFolder() -> Promise<{folder: string}>`
  - `sessionExportUrl(sessionId: string) -> string` (`${API_BASE_URL}/sessions/${encodeURIComponent(id)}/export`)

- [ ] **Step 1: Write the failing test** in `core/frontend/src/features/session/api.test.js`, or the existing API test file: `sessionExportUrl('S-1a2b')` ends with `/sessions/S-1a2b/export`.
- [ ] **Step 2: Run it, implement, and run it again.**
- [ ] **Step 3: Settings.**
  - Replace `SaveFolderSetting` with a read-only panel: the title `Session files`, the hint `Core writes each finished session as a folder with session.json, events.ndjson and SHA256SUMS.`, and `Folder on Core` with the path in mono.
  - If the request fails, show `Cannot read the folder: {error}`.
- [ ] **Step 4: Sessions page.** Each row's actions and the details footer get a `Download` (`btn`). It's an `<a href={sessionExportUrl(id)} download>`, so the browser downloads the zip.
- [ ] **Step 5: Remove the deleted modules and every use.** `grep -rn "autoSave\|saveFolder\|sessionFolder" src` returns nothing.
- [ ] **Step 6: Docs.**
  - `core/AGENTS.md`: two screens and hash routes; where export lives and `WIRESPLOIT_EXPORT_DIR`; the Node colour and state-word rules.
  - The decision record: "Core writes session exports with SHA256SUMS (replaces the browser save folder)".
- [ ] **Step 7: Run all frontend and Backend tests.** Then check in the browser that Download gives a zip whose `SHA256SUMS` passes `sha256sum -c`.
- [ ] **Step 8: Commit and merge Part 4.** `git commit -m "Core UI: sessions download from Core; the browser save folder is removed"`. Then the `--no-ff` merge.
