# Core UI: navigation, theme, home cards and session export

Date: 2026-12-19
Status: draft, for approval
Builds on: Radwa's home screen (`3b1f578`) and Sessions page (`f9a15f8`)

## Intent

Radwa's work added a home screen to Core's web application. It has two aims,
and this design keeps both:

1. **The session comes first.** The analyst picks or creates a session before
   they see the timeline.
2. **Wiresploit is a workspace, not only a capture tool.** Nodes, DUTs,
   analysis engines and plugins exist outside any one recording, and the home
   screen is where they live.

A review of that work found a few problems. The way between home and the
timeline is a dead end. Some things appear in two places. Node health is
hidden. The DUT cards can't tell two DUTs apart. Switching theme restarts the
app. Session export depends on an open browser tab. This design fixes those
problems and keeps Radwa's structure.

## Goals

- Keep **two separate screens**: home (the workspace) and the session screen
  (Live timeline, Analysis, Injection).
- The analyst can go home and back **without closing the open session**.
- Node cards on home show whether each Node is usable right now, and let the
  analyst pair new Nodes.
- DUT cards make two DUTs with the same name easy to tell apart.
- Switching theme doesn't restart the app.
- Every finished session is written to files by Core, with checksums, whether
  or not a browser is open.

## Non-goals

- **Analysis engines are not changed.** The Analysis Engines page on home stays
  as it is (a mock) until that feature starts. Running an engine on one
  recorded session is a later piece of work.
- No Pi health metrics (temperature, disk, uptime, clock offset). They need
  the Node agent to report them, and they come later as a follow-up.
- The Nodes side panel and the Node settings dialog on the session screen are
  not changed.
- No new dependencies (no router library).
- The Injection tab's "Could not load history: Request failed with status
  500" is a separate problem in the Injection Backend. It isn't fixed here.

## Anti-goals

- Merging home and the session screen into one layout. It was considered and
  rejected (see Approaches).
- Letting the analyst leave the session screen **while capture is running**.
  Home stays locked during capture, as it is today.
- Showing a column of dashes that makes missing data look like a fault.

## Constraints

- Coding rules, design system and terminology: `docs/02_Engineering/`. Use
  Node, Core, Capture and the defined Node states (Online, Ready, Running,
  Unreachable).
- Frontend tests use `node --test` (`npm test` in `core/frontend`), and all
  121 tests pass today. Backend tests use pytest.
- Events reach Elasticsearch through Fluent Bit after capture stops. The
  Backend already waits a grace period before it counts a stopped session
  (`count_stopped_sessions`), and recounts it when late events arrive
  (`recount_sessions`, C-21).
- The Backend runs in Docker on the Core machine. It can't write to the
  analyst's laptop, and only the browser can.
- Work happens on task branches merged with `--no-ff`, one per part below.

## Approaches

### Navigation

| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | One left menu on every page, with the open session as a group inside it | One layout, workspace always one click away | Rejected: the team wants home separate from the timeline |
| B | Icon rail for the workspace, session bar on top | More room for the timeline, but icons must be learned, and it still feels like two systems | Rejected |
| C | Keep two screens, open Nodes and DUTs as drawers over the timeline | Smallest change, but the workspace is split and drawers are cramped | Rejected |
| **D** | **Keep two screens and fix the way between them** | Keeps Radwa's structure; needs a "return to session" path and an open-session indicator on home | **Chosen** |

### Node health

| | Approach | Decision |
|---|---|---|
| **A** | **Show only what Core already knows** | **Chosen**: frontend only, answers "is this Node usable now?". Several card designs were tried; the chosen one keeps the card small (state, last report, address, session). |
| B | Also add Pi metrics reported by the agent | Later follow-up |

### DUTs page

A sortable table was proposed and rejected. **The page keeps cards**, with
more facts on each card.

### Session export

| | Approach | Decision |
|---|---|---|
| A | Keep the browser export and fix its bugs | Rejected: still needs an open Chrome or Edge tab, and gives no proof the files are unchanged |
| **B** | **The Backend writes each session's files on the Core machine, with `SHA256SUMS`; the app offers a Download** | **Chosen**: the session writes its own files when it finishes |

## Design

### Part 1: navigation between home and the session screen

**Session screen**
- The back arrow in the navbar becomes a **Home** button (icon and the label
  "Home"). It's disabled while capture is running, with the existing title
  "Stop capture to leave this page".
- Going home **keeps the session open**: its session tabs, capture state and
  selected packet are all still there on return.
- The **File menu is removed**. New session and Open session live on home.
- The Nodes side panel stays as it is.

**The top bar follows the selected tab (decided: A)**
- Today, when a recorded session is open in a tab at the bottom, the timeline
  shows that session's packets, but the top bar still describes the other,
  still-open session (its DUT, its packet count, Start capture, Close
  session). Found in the second review.
- **On the Live tab**, the top bar stays as it is: the open session's DUT,
  packet count, state and clock, and the capture buttons.
- **On a recorded tab**, the top bar shows that session's name, DUT and packet
  count, and a `Recorded · read-only` badge. Start capture, Stop capture,
  Close session and Clear are hidden. While a session is open, a small link
  `Live: Decoder test ›` selects the Live tab.
- **Start capture** is disabled when no Node of the open session is
  reachable, with the title `No Node is reachable`. Today it stays a bright
  primary button.

**Home**
- While a session is open (status Ready or Running), a strip across the top of
  the home page shows the session name, its state and a **Return to session**
  button: `Smart lock UART · Ready · Return to session`. The strip isn't shown
  when no session is open.
- **Back** goes to the page the analyst came from, for example Sessions →
  Create session → Back returns to Sessions. The welcome page has no Back.
- Each home page and the session screen get an address in the URL hash, so a
  reload or the browser's back and forward buttons keep the analyst's place:
  `#/`, `#/sessions`, `#/new-session`, `#/nodes`, `#/duts`, `#/duts/<dut_id>`,
  `#/engines`, `#/plugins`, `#/settings`, `#/session`.
- A recording found after a page reload still goes straight to the session
  screen, as today.

**New session while a session is open (decided: ask, then close)**
- Today the Backend silently **cancels** an open session that isn't recording
  when a new one is set up (`SessionService.create`). That includes a session
  that recorded earlier and is back in Ready.
- When a session is open in Ready, New session on home first asks:
  `Smart lock UART is still open. Close it and set up a new session?`
  (buttons: Cancel, Close and continue).
- On "Close and continue", the frontend calls the existing Close for the open
  session, which keeps it as a recorded session, and only then shows the
  session setup.
- A session in Running can't reach this point, because home is locked during
  capture.
- The Backend keeps its cancel-on-create behaviour for setups that never
  started. Changing it isn't part of this design.

### Part 2: theme without a restart

- Switching theme no longer remounts `<App>` (remove the `key={mode}` in
  `main.jsx`). Session tabs, capture state and the auto-save timer survive.
- Everything that reads lane or signal colours while drawing redraws when the
  theme changes.
- On first visit the theme follows the system's `prefers-color-scheme`. That's
  light by default, as the design system says. An explicit choice in Settings
  is saved and wins after that.

### Part 3: home cards

**Shared layout**
- `TileGrid` lays cards out from the top left in a normal responsive grid that
  fills the page width. They're no longer centred in the middle of the screen.
  The same grid is used for Nodes and DUTs.

**Nodes page**
- Paired Nodes come first. Unpaired Nodes come under their own heading, "Found
  on the network".
- Each **paired** card shows (decided with mockups, card "1"):
  - **Head:** a 30 px dot in the Node's colour (its LED colour when it has
    one), with a small **status light** on the dot's bottom-right corner, then
    the name (mono) with the state written under it in the state's colour.
    The status light is green for Online and Ready, white for Running and red
    for Unreachable.
  - **Three facts**, as label and value rows, like the DUT cards:
    `Last report` (for example `2 s ago`, from the same data that drives
    "No status received for N seconds" in the side panel), `Address` (mono)
    and `Session` (the session name, or `—`). Nothing else.
    *Found while planning:* `/nodes` doesn't send a last-report time yet,
    only a fixed note. The Backend adds one field, `last_seen`, from the
    pairing store's heartbeat time (plan Task 6).
  - **Footer:** **Identify** on the left (the normal `btn`; it lights the
    Node's LED for 5 s through the existing `identifyNode`, and shows the same
    short note as today's unpaired cards). **Unpair** is on the right, in the
    red outline style (`btn-danger`).
    It asks for confirmation first:
    `Unpair repi? It needs its pairing code to pair again.` It's disabled
    while the Node is Running, with the title "Stop capture to unpair". It
    uses the existing `forgetNode`.
- Clicking anywhere else on a paired card opens the existing Node settings
  dialog. The Identify and Unpair buttons don't open it.
- An **Unreachable** Node's card is faded, as today, and its dot is hollow even
  when the Node has an LED colour. This fixes the solid-dot bug in
  `NodeTiles.jsx`.
- No coloured card border. A border was tried and rejected.
- Each **unpaired** card has a dashed outline dot, the name, `Not paired`, its
  address, and the **Identify** and **Pair** buttons.
- Mockup: `.superpowers/brainstorm/*/content/node-card-v1-info.html`, with only
  Last report, Address and Session ticked. It's local and not committed.

**Same words and colour for a Node everywhere** (home cards, side panel,
Node settings dialog)
- The state is always one of the defined words: Online, Ready, Running,
  Unreachable. The dialog's "Not heard from" becomes "Unreachable", and its
  heading count reads `1 paired, 1 unreachable`.
- Removing a pairing is always called **Unpair**. The dialog's "Forget Node"
  button becomes "Unpair", with the same confirmation as the card.
- A Node's colour is its LED colour when it has one, otherwise its configured
  colour, in every view. Today the card shows the LED colour (red) while the
  dialog shows the configured colour (purple). Put the rule in one helper in
  `features/nodes/lib/nodeList.js` and use it everywhere.

**DUT details page**
- The DUTs menu item stays highlighted while a DUT's details are open.
- The details and the sessions panel start at the top of the page, not
  centred vertically.
- The "Description" row is removed, since the Backend keeps no description
  for a DUT. "Notes" stays.
- Session links use the normal text or link colour, not the alarm red, so
  they don't read as errors.
- The `⚙` text glyph in the page header is replaced by the SVG gear icon.

**DUTs page**
- Each card shows:
  - name
  - model and voltage on one line: `esp32 · 3.3 V`
  - the session count and last-used date: `1 session · last 2026-12-17`, or
    `No sessions yet`
  - the DUT ID, in mono
- Cards are listed newest first. When the list reaches the Backend's limit,
  the page says so: `Showing the newest 100 DUTs`.
- Clicking a card opens Radwa's DUT details page, unchanged.

**Session details (Sessions page)**
- Fields with no value are hidden. One muted line underneath names them:
  `Not recorded yet: serial, firmware, integrity, clock domain`.

### Part 4: session export by Core

**Backend**
- A new setting, `WIRESPLOIT_EXPORT_DIR`, sets where sessions are written
  (default `<WIRESPLOIT_DATA_DIR>/sessions`).
- When a stopped session is counted (after the existing grace period), the
  Backend writes the folder `<export_dir>/<session folder name>/` with:
  - `session.json`: the stored session with its DUT
  - `events.ndjson`: one event per line, in the order the timeline pages use
  - `SHA256SUMS`: the checksums of the two files, in `sha256sum` format
- The files are written to a temporary folder first and renamed into place
  when complete, so a half-written folder is never left behind.
- When a recount changes a session's event count (late events), its folder is
  written again.
- `GET /sessions/{session_id}/export` returns the folder as a `.zip`. If the
  folder doesn't exist yet (sessions recorded before this change), it's
  written first.
- When a session is deleted, its export folder is left in place, since it may
  be evidence. *Builder: confirm this with the team before merging.*

**Frontend**
- Settings → Session save folder shows where Core saves sessions. It no longer
  has the folder picker, the permission prompt or "Save earlier sessions now".
- The Sessions page gets a **Download** button for each session, which calls
  the export endpoint.
- `saveFolder.js` and `useAutoSave.js` are removed, along with their uses.

## Order of work

Each part gets its own task branch, cut from `node-core-integration-1`:

1. `core/home-navigation` (Part 1)
2. `core/theme-live-switch` (Part 2)
3. `core/home-cards` (Part 3)
4. `core/session-export` (Part 4, Backend first, then the frontend)

Parts 1 and 2 both touch `main.jsx` and `App.jsx`, so they run one after the
other, not in parallel.

## Docs to update in the same pull request

- `core/AGENTS.md` (or its first version, since none exists yet): navigation
  model and export folder.
- Backend `config.py` docstring: `WIRESPLOIT_EXPORT_DIR`.
- A decision record for "Core writes session exports with SHA256SUMS", since
  it replaces the browser save folder.

## Left to the builder

- Exact visual styling of the open-session strip and the card details, within
  the design system.
- How the timeline redraws on theme change (context value, an event, or a
  hook), as long as nothing remounts.
- Zip streaming versus building in memory, sized for sessions up to the 10,000
  packet tab limit and beyond.

## Calls made in this design, not discussed

- Hash addresses instead of a router library.
- Settings is reachable only from home, so it's locked while capture runs.
- The export runs after the existing count grace period, not at the moment of
  Close, because events are still arriving then.
- Exports of deleted sessions are kept (to be confirmed with the team).
- The export folder name follows the frontend's existing
  `sessionFolderName` rule (`features/session/lib/sessionFolder.js`), moved
  to the Backend, so folders look the same as Radwa's.
