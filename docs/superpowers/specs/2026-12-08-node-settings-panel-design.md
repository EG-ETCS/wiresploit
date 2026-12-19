# Node settings panel: paired and not paired

Date: 2026-12-08. Status: waiting for approval.

## Why

The Nodes panel shows every Node the same way, and a Node's role lives in one
dialog (the gear) while its settings and capture setup live in another
(Configure). Analysts need to see at a glance which Nodes are paired and
connected, which are paired but have gone quiet, and, once pairing exists,
which are not paired yet, and to set everything about one Node in one place.
Today every Node pairs by itself (D-37); a pairing screen comes later.

## Goals

- One dialog, "Node settings", with the Node list on the left and the selected
  Node on the right (mockup: "Node settings, one dialog", screens 1 to 5).
- Group the list: **Paired** (connected and not heard from) and **Not paired**.
- For a paired Node, three tabs: **Overview** (role, description, pairing,
  address, firmware), **Settings** (today's Settings tab) and **Capture**
  (today's Capture tab, with the wire colors).
- Make a Node that is not heard from obvious, with what to check.

## Non-goals

- No Core API changes. No "paired at" or "last heard" times, which Core does
  not send yet.
- No pairing screen, no copy to other Nodes, no wiring strip. Discussed later.
- No change to the Settings and Capture tab contents beyond moving them.

## Design

- **Opening:** the gear opens the dialog on the first Node; clicking a Node in
  the sidebar opens it on that Node. `NodeConfigureDialog` goes away.
- **Left list:** Rescan on top. Group headings in sentence case with counts.
  Each Node: a color bar in its Node color, its name, and its state in plain
  words with a small status light: Ready for session, Recording, Online, No
  role yet, Not heard from. A Node not heard from has a dashed bar and dimmed
  name but stays under Paired. The Not paired group is hidden while empty,
  which is always, until pairing exists.
- **Right side, paired Node:** name in large type with its color, a green
  "Paired" chip and its state, then the three tabs.
- **Right side, Node not heard from:** the same, plus a red box above the tabs:
  Core cannot reach it, check that the Pi is on, on the network and its agent
  runs, and the last error (`statusNote`). It stays editable.
- **Right side, Node not paired (ready for later):** "Not paired" chip, address
  and firmware, one sentence that it cannot get a role, settings, a capture
  setup or a session until paired. No tabs, no Save.
- **Saving:** one Save button per Node ("Save pi-a") stores role, description,
  settings and capture for that Node. Role goes to Core's existing
  `PUT /nodes/roles`, the rest to `PUT /nodes/{id}/config` as today. This fixes
  roles being kept only in the browser. A running session locks editing, as
  today.
- **Switching Nodes with unsaved changes:** the dialog asks Save or Discard
  before showing the other Node (builder's call on the exact wording).
- **Look:** the app's dark tokens and fonts (`shared/theme/tokens.css`);
  regular type for names and labels, monospace only for addresses and numbers.

## Approaches

1. **One dialog for everything about a Node.** Chosen by the user after seeing
   that the Capture panel was missing from the two-dialog mockup.
2. Two dialogs: the redesigned panel plus today's Configure dialog.
3. Restyle only, keeping today's behaviour. First chosen, then replaced by 1.

## Left to the builder

- Narrow screens: the list stacks above the detail below 760 px.
- Tests: grouping and state wording as pure functions with node:test, like
  `lib/captureConfig.test.js`; Core's roles route already has tests.
