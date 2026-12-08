# Node settings panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One "Node settings" dialog, with the Node list on the left grouped into Paired and Not paired, and the selected Node on the right with Overview, Settings and Capture tabs and one Save per Node.

**Architecture:** Pure functions in `lib/nodeList.js` decide grouping, state wording and whether there are unsaved changes. The dialog `NodeSettingsDialog.jsx` is rewritten as two panes and absorbs the old Configure dialog. Today's Settings tab body moves to its own component, and the Capture tab reuses `CaptureChannels.jsx`. Saving calls the existing Core routes `PUT /nodes/{id}/config` and `PUT /nodes/roles`. Core does not change.

**Tech Stack:** React 18 + Vite, plain CSS with `shared/theme/tokens.css`, tests with `node --test` (`npm test` in `core/frontend`).

**Spec:** `docs/superpowers/specs/2026-12-08-node-settings-panel-design.md`. Mockup: `.superpowers/brainstorm/1872597-1796705919/content/node-settings-one-dialog.html` (local, not committed).

## Global Constraints

- No Core API changes. No "paired at" or "last heard" fields.
- No pairing screen, no copy to other Nodes, no wiring strip.
- Settings and Capture tab contents are moved, not changed.
- UI text: plain, sentence case, units, no exclamation marks (AGENTS.md). Group headings in sentence case, not uppercase.
- Colors come only from `shared/theme/tokens.css` variables, except the per-Node color and the wire colors that already exist.
- Monospace only for addresses, IDs and numbers.
- Every Node is paired today (D-37). The Not paired group is hidden while it is empty.
- A running session locks every field and Save, as today.
- Don't commit or push until the user says so. Run the tests after each task.

## Review Focus

1. **The list reloads every 3 s while you edit.** Unsaved edits must survive the reload. The draft is held per Node in dialog state and is never reset from props. Tested in Task 1 (`isDirty`) and checked in the browser in Task 3.
2. **The selected Node disappears from the list** (Core restarted, or the Node's agent stopped). The dialog selects the first Node left, or shows the empty state. Task 1 (`pickSelected`).
3. **No Nodes at all.** The dialog shows "No Nodes have reported to this Core yet. Set CORE_URL and NODE_TOKEN in each Pi's node.conf." with no tabs and no Save. Task 1 (`groupNodes([])`) and Task 3.
4. **Save half-fails** (the config is stored, the roles request fails). Show the error in the footer and keep the draft, so pressing Save again retries both. Task 2.
5. **Switching Nodes or closing with unsaved changes.** An inline bar offers "Save" and "Discard" before switching or closing. It must not lose edits silently. Task 1 (`isDirty`) and Task 3.

---

### Task 1: List logic

**Files:**
- Create: `core/frontend/src/features/nodes/lib/nodeList.js`
- Test: `core/frontend/src/features/nodes/lib/nodeList.test.js`

**Interfaces:**
- Consumes: `NODE_STATUS`, `NODE_ROLES` from `lib/nodeConfig.js`. A UI node has `{ id, status, role, pairing?, config }`, as `useNodes.js` `toUiNode` returns.
- Produces:
  - `isPaired(node) -> boolean`: true unless `node.pairing === 'none'`. Today no Node carries `pairing`, so every Node is paired.
  - `groupNodes(nodes) -> { paired: node[], notPaired: node[] }`. Keeps input order, except that Nodes not heard from go after the connected ones inside Paired.
  - `stateLabel(node) -> string`: running gives "Recording", ready gives "Ready for session", unreachable gives "Not heard from", online with role `none` gives "No role yet", otherwise "Online".
  - `stateTone(node) -> 'run' | 'ok' | 'warn' | 'err'`: the light color. Running is run; ready and online with a role are ok; no role is warn; unreachable is err.
  - `listSummary(nodes) -> string`: for example "3 paired, 1 not heard from", "2 paired", or "No Nodes". It adds ", 1 not paired" when that group is not empty.
  - `pickSelected(nodes, selectedId) -> string | null`: `selectedId` if that Node is still listed, else the first Node of `groupNodes(nodes).paired`, then of `notPaired`, else null.
  - `isDirty(saved, draft) -> boolean`: deep comparison of `{ role, config }`. Use `JSON.stringify` on both. Key order is stable because the draft starts as a copy of the saved value.

- [ ] **Step 1: Write the failing tests** in `nodeList.test.js`, in the style of `nodeConfig.test.js`:
  - `groupNodes` with pi-a ready, pi-c unreachable and pi-b online returns paired ids `['pi-a', 'pi-b', 'pi-c']` and notPaired `[]`.
  - A node with `pairing: 'none'` goes to `notPaired`.
  - `groupNodes([])` returns `{ paired: [], notPaired: [] }`.
  - `stateLabel` gives each of the 5 wordings above. `stateTone` gives err for unreachable and warn for no role.
  - `listSummary` gives "3 paired, 1 not heard from" for 3 nodes with one unreachable, and "No Nodes" for `[]`.
  - `pickSelected(nodes, 'gone')` gives the first paired id, and `pickSelected([], 'x')` gives null.
  - `isDirty(a, structuredClone(a))` is false. After changing `draft.config.capture.rateMSa` it is true.
- [ ] **Step 2: Run** `cd core/frontend && npm test`. Expected: the nodeList tests fail with "Cannot find module".
- [ ] **Step 3: Implement** the functions above in `nodeList.js`, with the module header docstring used in `captureConfig.js`.
- [ ] **Step 4: Run** `npm test`. Expected: all tests pass (35 or more).

### Task 2: Save role and config together

**Files:**
- Modify: `core/frontend/src/features/nodes/api.js`
- Modify: `core/frontend/src/features/nodes/hooks/useNodes.js`

**Interfaces:**
- Consumes: Core `PUT /nodes/roles` with body `{ nodes: [{ node_id, role, description }] }` (description at most 80 characters). It answers `{ nodes: [...] }`. Also `writeNodeConfig` as today.
- Produces:
  - `writeNodeRoles(updates: {node_id, role, description}[]) -> Promise<{nodes}>` in `api.js`.
  - `useNodes()` returns `{ nodes, isScanning, error, rescan, saveNode }`. `applyRoles` and `saveNodeConfig` go away.
  - `saveNode(nodeId, { role, config }) -> Promise<uiNode>`: it calls `writeNodeConfig(nodeId, toApiConfig(config))` first. If `delivery.ok` is false, it throws that error. Then it calls `writeNodeRoles([{ node_id: nodeId, role, description: config.description }])`. Finally it replaces that Node in state with `toUiNode(rolesResponse.nodes[0], index)`, keeping its index so the color stays. Any failure throws an `Error` with Core's message (Review Focus 4).
  - `toUiNode` also returns `address: node.address`.

- [ ] **Step 1: Add `writeNodeRoles`** to `api.js`, using `request()` like `writeNodeConfig`.
- [ ] **Step 2: Change `useNodes.js`** as above. Delete the local `applyRoles`, and delete the comment about "local editing behavior".
- [ ] **Step 3: Run** `npm test` and `cd ../backend && ../../.venv/bin/python -m pytest -q`. Expected: all pass. The roles route's own Core tests cover the server side.

### Task 3: The dialog

**Files:**
- Create: `core/frontend/src/features/nodes/components/NodeSettingsTab.jsx`. This is the Settings tab body moved from `NodeConfigureDialog.jsx` (Node ID, name, description, capture limits and DMA, color), with its `NumberField`. Description moves to Overview.
- Modify (rewrite): `core/frontend/src/features/nodes/components/NodeSettingsDialog.jsx`
- Modify: `core/frontend/src/features/nodes/components/NodesSidebar.jsx`
- Modify: `core/frontend/src/features/nodes/nodes.css`
- Delete: `core/frontend/src/features/nodes/components/NodeConfigureDialog.jsx`, and `core/frontend/src/features/nodes/NodesView.jsx`, an old full-page view that nothing imports.
- Modify: `core/README.md`, one line that the gear and a Node click open Node settings.

**Interfaces:**
- Consumes: Task 1 functions; Task 2 `saveNode`; `CaptureChannels`; `NodeDialog`; `TabBar` (`variant="secondary"`); `validateConfig`, `captureProblems`.
- Produces: `NodeSettingsDialog({ nodes, initialId, isScanning, isSessionRunning, onRescan, onSave, onClose })`. `onSave` is `saveNode`.

Behavior, from the spec and the mockup:
- **Dialog state:**
  - `selectedId`, starting at `pickSelected(nodes, initialId)` and recomputed with `pickSelected` when the list changes.
  - `drafts: Record<id, {role, config}>`, filled from the Node the first time it is selected and never overwritten from props (Review Focus 1).
  - `tabId`, `pendingSwitch`, `saveError`, `isSaving`.
- **Left pane:**
  - Rescan button on top.
  - Then "Paired" with its count, and "Not paired" with its count only when it is not empty.
  - Each row is a button showing the color bar (dashed when unreachable), the name in `--font-display`, and a light colored by `stateTone` beside the `stateLabel` text.
  - The selected row uses `--bg-selected`.
- **Right pane:**
  - Header: the name in large type with its color swatch, a "Paired" chip (green, `--status-ok`) or a "Not paired" chip (`--status-warn`), and the `stateLabel` text.
  - Unreachable: a box using `--signal` that says "Core cannot reach <name>", "Check that the Pi is on, on the network, and that its agent is running.", and `node.statusNote` in mono.
  - Paired Node: tabs Overview, Settings and Capture.
    - Overview has a Role segmented control (Capture or Snapshot; clicking the active one sets none, as today), the Description input (80 characters), and facts: Pairing "Automatic", Address, Firmware.
  - Not paired: the sentence from the spec plus address and firmware, with no tabs.
- **Footer:**
  - Note text, in priority order: save error, the first validation problem, "Stop the session to change node settings", "Unsaved changes on <name>", "Saved in Core. The Node gets it when a session starts."
  - Then a Close button and a primary "Save <name>" button. Save is disabled while saving, when the draft has errors, while a session runs, or when the draft is not dirty. Save is hidden for a Node that is not paired.
- **Switching or closing while dirty:** set `pendingSwitch` (a target id, or `'close'`) and show an inline bar above the footer: "<name> has unsaved changes." with buttons "Save", "Discard" and "Keep editing" (Review Focus 5).
- **Empty state:** the text from Review Focus 3 (no tabs, no Save).
- **`NodesSidebar`:**
  - Clicking a Node opens the dialog with `initialId` set to that Node.
  - The gear opens it with `initialId={null}`.
  - Only one dialog state remains (`dialogFor: string | null | undefined`).
  - Remove the `NodeConfigureDialog` import.
- **CSS:**
  - Replace the `.role-*` and `.configure-*` rules with `.ns-*` rules for the two panes: a 260 px list, a detail pane with `minmax(0, 1fr)`, and the list stacked above the detail below 760 px.
  - Keep the `.channel-*`, `.decoder-*` and `.wire-mark` rules.
  - The dialog width is `max-width: 1080px`.

- [ ] **Step 1: Create `NodeSettingsTab.jsx`** by moving the Settings JSX and `NumberField` out of `NodeConfigureDialog.jsx`. Props: `{ node, config, errors, onChange, disabled }`.
- [ ] **Step 2: Rewrite `NodeSettingsDialog.jsx`** as described, then update `NodesSidebar.jsx`, delete the two files and update the CSS.
- [ ] **Step 3: Run** `npm test` and `npx vite build`. Expected: the tests pass and the build has no errors.
- [ ] **Step 4: Check in the browser**, with `core-dev-agents` and `core-frontend` from `.claude/launch.json`:
  - Clicking pi-a in the sidebar opens the dialog on pi-a.
  - The Capture tab shows the channels.
  - Type in a name field for more than 6 s: the text stays and the focus stays.
  - Switching to pi-b with unsaved edits shows the Save, Discard and Keep editing bar.
  - Save stores the role: after a page reload, the role is still set.
  - No console errors.
- [ ] **Step 5: Update `core/README.md`** and report to the user. Don't commit until they say so.
