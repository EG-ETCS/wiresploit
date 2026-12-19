// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  LIVE_TAB_ID,
  closeStoredTab,
  initialTabsState,
  openStoredTab,
  parseSavedTabs,
  selectTab,
  serializeTabs,
} from './sessionTabs.js'

const ONE = { session_id: 'S-1', name: 'Lock run 1', started_at: '2026-12-06T18:36:23Z', event_count: 2034 }
const TWO = { session_id: 'S-2', name: 'Lock run 2', started_at: null, event_count: 10 }

test('the Live tab is selected at first', () => {
  assert.deepEqual(initialTabsState(), { tabs: [], activeId: LIVE_TAB_ID })
})

test('opening a session adds its tab and selects it, once', () => {
  let state = openStoredTab(initialTabsState(), ONE)
  state = openStoredTab(state, TWO)
  assert.deepEqual(state.tabs.map((tab) => tab.id), ['S-1', 'S-2'])
  assert.equal(state.activeId, 'S-2')
  assert.equal(state.tabs[0].eventCount, 2034)
  // Already open: only selected
  state = openStoredTab(state, ONE)
  assert.deepEqual(state.tabs.map((tab) => tab.id), ['S-1', 'S-2'])
  assert.equal(state.activeId, 'S-1')
})

test('closing the selected tab selects the one to its left, or Live', () => {
  let state = openStoredTab(openStoredTab(initialTabsState(), ONE), TWO)
  state = closeStoredTab(state, 'S-2')
  assert.equal(state.activeId, 'S-1')
  state = closeStoredTab(state, 'S-1')
  assert.deepEqual(state, { tabs: [], activeId: LIVE_TAB_ID })
  // Not open: nothing changes
  assert.equal(closeStoredTab(state, 'S-9'), state)
})

test('closing another tab keeps the selection', () => {
  let state = openStoredTab(openStoredTab(initialTabsState(), ONE), TWO)
  state = selectTab(state, LIVE_TAB_ID)
  state = closeStoredTab(state, 'S-1')
  assert.equal(state.activeId, LIVE_TAB_ID)
  assert.deepEqual(state.tabs.map((tab) => tab.id), ['S-2'])
})

test('only the Live tab or an open tab can be selected', () => {
  const state = openStoredTab(initialTabsState(), ONE)
  assert.equal(selectTab(state, LIVE_TAB_ID).activeId, LIVE_TAB_ID)
  assert.equal(selectTab(state, 'S-9'), state)
})

test('tabs survive a page reload', () => {
  const state = openStoredTab(openStoredTab(initialTabsState(), ONE), TWO)
  assert.deepEqual(parseSavedTabs(serializeTabs(state)), state)
})

test('saved tabs that cannot be read give only the Live tab', () => {
  for (const text of [null, '', 'not json', '{}', '{"tabs": 3}', '[]']) {
    assert.deepEqual(parseSavedTabs(text), initialTabsState(), String(text))
  }
  const saved = JSON.stringify({
    tabs: [{ id: 'S-1', name: 'Run' }, { id: 'S-1', name: 'Again' }, { id: '../x' }, null, { id: 'S-2' }],
    activeId: 'S-gone',
  })
  const state = parseSavedTabs(saved)
  assert.deepEqual(state.tabs.map((tab) => [tab.id, tab.name]), [['S-1', 'Run'], ['S-2', 'S-2']])
  // Its tab is not open
  assert.equal(state.activeId, LIVE_TAB_ID)
})

test('a stored tab keeps its DUT name and voltage', () => {
  const state = openStoredTab(initialTabsState(), { session_id: 'S-1', name: 'A', dut: { name: 'DUT 1', voltage_v: 3.3 } })
  assert.equal(state.tabs[0].dutName, 'DUT 1'); assert.equal(state.tabs[0].dutVoltage, 3.3)
})

test('an old saved tab without DUT fields parses with null', () => {
  const state = parseSavedTabs(JSON.stringify({ tabs: [{ id: 'S-1', name: 'A' }], activeId: 'S-1' }))
  assert.equal(state.tabs[0].dutName, null); assert.equal(state.tabs[0].dutVoltage, null)
})
