# Nodes tab: configure each node

- New Nodes tab: the detected nodes on the left (state, port, firmware); click one to
  open its Configure dialog (Settings, Capture, Actions). The gear opens Node settings to
  give every node a role (Capture or Snapshot) and a description.
- Settings tab: node name, max capture size limit (MB), keep-alive, DMA buffer size (KB),
  DMA periods (buffer must divide evenly by the periods; one period size is shown), colour,
  and the generated setup script with a Copy button.
- The dialogs reuse the session dialog styles (`features/session/session.css`).
- Not connected yet: there is no nodes endpoint in the Backend, so the six nodes are sample
  data and Apply sends nothing. The places to connect are marked `TODO(backend)` in
  `features/nodes/hooks/useNodes.js`. Setup script variable names and the numeric limits
  (`features/nodes/lib/nodeConfig.js`) are drafts.
- New: `features/nodes/`. Changed: `app/viewRegistry.js`.

Checks: `vite build` passes, `npm test` 25/25 pass.

---

# Live timeline shows only the session being recorded

- Packets are kept only if they carry the session_id of the session started from
  this UI (the ID the Core generated). The Backend already refuses events whose
  session_id or dut_id do not match the recording session.
- Packets of that session that arrive just after Stop (still in flight through
  Fluent Bit) are still added; the Backend stops sending them after 10 s.
- Changed: `features/liveTimeline/hooks/useCapture.js`.

Checks: `vite build` passes, `npm test` 18/18 pass.

---

# Session first, nodes later; a clear notice instead of a shaking button

- A session can be set up with no node connected. Confirm saves it; the Core sends
  it to each node when that node connects, and the node turns Ready in the list.
  The dialog says so after Confirm (Confirm -> Saving… -> Done).
- The page starts calm: the session button is a neutral, dashed "Configure session"
  button, not red.
- Start capture with no session only turns that button red (with a mark on the
  icon) and gives it one short soft glow, again on every press; nothing shakes or
  moves, and there is no glow with reduced motion. No reminder bar: the bar under
  the navbar is only for errors (capture errors, "Cannot reach the Backend").
  "Starting…" shows only while capture is really starting.
- Once configured, the session button shows the DUT, voltage and "n/m ready"
  (or "waiting for nodes").
- Session and node states refresh every 4 s while the tab is visible.
- New: `app/NoticeBar.jsx`. Changed: `app/Navbar.jsx`, `app/Navbar.css`,
  `features/session/session.css` (pulse removed), `SessionSetupDialog.jsx`,
  `NodeStateList.jsx`, `useSession.js`, `liveTimeline/hooks/useCapture.js`.

Checks: `vite build` passes, `npm test` 17/17 pass.

---

# Session setup: Start shows a reminder, Confirm sends to the nodes

- Start capture with no session no longer opens a pop-up. The session button
  turns red with a mark and "Needs configuration" (and pulses on each press);
  the analyst clicks it to set the session up.
- Confirm (in the Session setup dialog) sends the session + DUT info to every
  configured node right away. The dialog stays open and lists each node's state:
  Online -> Sending… -> Ready, or Error with the node's reason ("Send again" retries).
- The session button shows the DUT, its voltage and "2/2 ready" (or
  "n/n recording" while capturing, or the number of node errors).
- New: `features/session/components/NodeStateList.jsx`. Changed: `SessionSetupDialog.jsx`
  (no start mode), `useSession.js` (node states), `app/Navbar.jsx`, `session.css`.

Checks: `vite build` passes, `npm test` 17/17 pass.

---

# Session setup before capture

Start capture now needs a session. A session button in the navbar (DUT name and
voltage) opens the **Session setup** pop-up; Start capture opens the same pop-up
when no session is set up, and starts once it is saved.

- Pick a saved DUT or add a new one (name, model / board, voltage, notes). IDs come
  from the Core. Voltage: 1.8–5.0 V in 0.1 V steps, checked before sending.
- The pop-up lists the configured nodes the session will be sent to, or warns
  when there are none.
- Start / Stop call `POST /sessions/{id}/start|stop`; node errors (which node,
  why) show in the pop-up or the navbar. Session setup is locked while recording.
- New: `src/features/session/` (api, `useSession`, `SessionSetupDialog`,
  form rules + tests). Changed: `app/Navbar.jsx`, `App.jsx`, `AppContext.jsx`,
  `liveTimeline/hooks/useCapture.js` (start/stop are session calls; the empty
  `sendCaptureStart` / `sendCaptureStop` stubs were removed from `liveTimeline/api.js`).

Checks: `vite build` passes, `npm test` 17/17 pass.

---

# Folder restructure: feature-based layout

The frontend is now grouped by feature (see "Project structure" in
README.md). Only files moved and import paths changed; no behaviour changed.
Paths in the older entries below refer to the old layout.

| Old | New |
|---|---|
| `injection-ui/*` | `src/features/injection/*` |
| `injection-ui/services/api.ts` | `src/features/injection/api/networkApi.ts` |
| `injection-ui/services/{http,uartApi}.ts` | `src/features/injection/api/` |
| `src/views/injection/*` | `src/features/injection/` |
| `src/views/timeline/LiveTimeline.jsx`, `timeline.css` | `src/features/liveTimeline/LiveTimelineView.jsx`, `liveTimeline.css` |
| `src/views/timeline/{FilterBar,PacketTable,PacketDetails,PayloadView}.jsx` | `src/features/liveTimeline/components/` |
| `src/hooks/useCapture.js` | `src/features/liveTimeline/hooks/` |
| `src/lib/packetOrder.js` (+ test) | `src/features/liveTimeline/lib/` |
| `src/api/client.js` | split: `src/shared/api/http.js` (base URL, `readJson`), `src/features/liveTimeline/api.js` (stream, packets, search, capture), `src/features/analysis/api.js` (findings, context analysis) |
| `src/views/analysis/*` | `src/features/analysis/*` |
| `src/components/Navbar.*` | `src/app/` |
| `src/components/{BrandMark,LaneTag,TabBar}.*` | `src/shared/components/` |
| `src/hooks/useMeasuredWidth.js` | `src/shared/hooks/` |
| `src/lib/{format,eventJson}.js` | `src/shared/lib/` |
| `src/theme/` | `src/shared/theme/` |

Checks: `vite build` passes, `npm test` 9/9 pass, strict `tsc` passes on
`src/features/injection`.

---

# Frontend UI refresh: brand theme, coding rules, modular structure

## 1. Brand colours (dark mode)

All colours come from the Wiresploit Brand Manual v1.0, on-dark values.

| Token | Value | Use |
|---|---|---|
| `--bg` | `#121416` Ink | Page background |
| `--text` / `--text-dim` / `--text-faint` | Grey 100 / 300 / 400 | Text |
| `--border` / `--wire` | `#3A3F45` Grey 700 | Lines |
| `--signal` | `#F2614C` | Primary action (Start capture, Confirm and execute), critical findings, injected events |
| Lanes | Network `#3987E5`, UART `#C98500`, SPI `#199E70`, I2C `#9085E9`, Wireless `#D55181`, Snapshot `#A9AFB6` | Bus marks only |

- **Fonts:** Inter Tight for headlines, Inter for UI text, JetBrains Mono for data. They are bundled with `@fontsource`, so they also work offline on the lab network.
- **Lane colours** are defined once, in `src/theme/lanes.js`. At startup they are copied into CSS variables, so CSS and JS always agree.
- **Brand rules applied:**
  - Text is never written in lane colours. Lane tags are a coloured block plus a grey label.
  - Signal red is used about once per view.
  - Activity boxes in Context analysis stay neutral, because they are clusters, not buses.
- **One deliberate change:** sequence-diagram arrows are now coloured by bus (all network protocols are blue). The protocol name is still printed on every arrow. To colour by protocol instead, edit `getMarkColorForName()` in `lanes.js`.

## 2. Modular structure: how to add things

| To add… | Do this |
|---|---|
| A main tab | Create `src/views/<name>/<Name>View.jsx`, then add one entry to `VIEWS` in `src/app/viewRegistry.js` |
| An analysis engine | Create `src/views/analysis/<name>/<Name>Engine.jsx`, then add one entry to `ENGINES` in `engineRegistry.js` |
| An injection domain (for example SPI) | Create `injection-ui/pages/<Name>Injection.tsx`, then add one entry to `INJECTION_DOMAINS` in `src/views/injection/injectionDomains.js` |
| A colour or size | Change `src/theme/tokens.css` (lanes go in `lanes.js`) |

- Views take no props. They read capture state and navigation with `useAppContext()` (for example `navigation.showPacket(id)`).
- Shared building blocks are already styled in `src/theme/components.css`, so new screens usually need no new CSS:
  - `.panel`, `.btn` and `.btn-primary`, `.chip`, `.field`, `.status-badge`, `.data-table`, `.stat-tile`, `.view-header`
  - The `TabBar` and `LaneTag` components

```
src/
  app/            AppContext.jsx, viewRegistry.js
  theme/          tokens.css, lanes.js, base.css, components.css, index.js
  components/     BrandMark, Navbar, TabBar, LaneTag
  hooks/          useCapture, useMeasuredWidth
  api/ lib/       client.js, format.js
  views/
    timeline/     LiveTimeline, FilterBar, PacketTable, PacketDetails, PayloadView
    analysis/     AnalysisView, engineRegistry, findings/, context/
    injection/    InjectionView, injectionDomains
injection-ui/
  services/http.ts (shared), hooks/useActionHistory.ts, lib/format.ts,
  types/actionStage.ts, components/HistoryPanel.tsx (generic), Uart* split into 4 files
```

## 3. Coding rules applied

Agreed for the frontend: camelCase in JS and TS (the TypeScript exception in the rules) and PascalCase component files. Everything else follows the rules file:

- **Verb-first function names**, with I/O verbs (`read`, `send`, `write`) for network calls.
- **Booleans** start with `is`, `has` or `should`.
- **Constants** are in `UPPER_SNAKE_CASE`, with units in names (`SEARCH_DEBOUNCE_MS`, `rowHeightPx`, `timeoutS`).
- **No magic values.**
- **Module, Purpose and Owner header** in every file. Owners are set to "Full Stack team" or "Injection team"; adjust them as needed.
- **Comments** sit above the code they explain, with no trailing inline comments.
- **No silent failures:**
  - Failed capture start/stop and history loads now show an error.
  - Malformed stream frames are reported.

### Renamed functions (old → new)

| Old | New |
|---|---|
| `apiStart` / `apiStop` (client) | `sendCaptureStart` / `sendCaptureStop` |
| `getRecentPackets` | `readRecentPackets` |
| `getFindings` | `readFindings` |
| `getContextAnalysis` | `readContextAnalysis` |
| `searchPackets` | `readMatchingPackets` |
| `openStream` | `startPacketStream` |
| `fmtDuration` | `formatSessionClock` |
| `fmtTime` | `formatClockTime` / `formatDateTime` |
| `tsValue` | `getTimestampMs` |
| `psfPreview` | `buildPsfPreview` |
| `toHex` / `hexToBytes` | `formatHex` / `parseHexBytes` |
| `clear` (useCapture) | `clearPackets` |
| `setSelectedId` | `selectPacket` |
| `gotoPacket` | `navigation.showPacket` |
| `capturing`, `connected`, `loading`, `autoScroll`, `panelOpen` | `isCapturing`, `isConnected`, `isLoading`, `shouldAutoScroll`, `isPanelOpen` |
| `fetchInterfaces`, `fetchHistory`, `fetchNodeConfig`, `fetchNodeInterfaces` | `readInterfaces`, `readHistory`, `readNodeConfig`, `readNodeInterfaces` |
| `validateAction` / `executeAction` | `sendValidationRequest` / `sendExecutionRequest` |
| `saveNodeConfig` / `clearNodeConfig` / `checkNodeHealth` | `writeNodeConfig` / `deleteNodeConfig` / `readNodeHealth` |
| `fetchUartInterfaces`, `validateUartAction`, `executeUartAction`, `fetchUartHistory` | `readUartInterfaces`, `sendUartValidationRequest`, `sendUartExecutionRequest`, `readUartHistory` |
| prop `capturing` (injection pages) | `isCapturing` |

Backend JSON field names (`event_type`, `payload_hex`, `test_type`, …) are unchanged. They are the wire format.

## 4. Injection tab

- The Injection tab is now one page with three parts:
  - Start capture and Stop capture buttons, which drive the same capture as the navbar.
  - The live packet table, reusing the timeline's `PacketTable`.
  - The packet details, reusing `PacketDetails`.
- The Network and UART forms in `injection-ui/` are kept but hidden. To show them again, render the entries in `src/views/injection/injectionDomains.js`.

## 5. Checks run

- `vite build` passes.
- Strict `tsc` passes on all `injection-ui` files.
- Every tab was clicked through in a browser against a mocked API, with no console errors.
