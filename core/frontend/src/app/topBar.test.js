// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canStartCapture, topBarModel } from './topBar.js'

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
test('Start capture needs at least one reachable Node of the open session', () => {
  const open = { hasSession: true }
  assert.deepEqual(canStartCapture([{ node_id: 'repi', state: 'unreachable' }], open), { ok: false, title: 'No Node is reachable' })
  assert.deepEqual(canStartCapture([], open), { ok: false, title: 'No Node is reachable' })
  assert.equal(canStartCapture([{ node_id: 'a', state: 'error' }], open).ok, false)
  assert.equal(canStartCapture([{ node_id: 'a', state: 'ready' }, { node_id: 'b', state: 'unreachable' }], open).ok, true)
})
test('with no session open Start stays enabled and asks to configure', () => {
  assert.deepEqual(canStartCapture([], { hasSession: false }), { ok: true, title: 'Configure the session first' })
})
