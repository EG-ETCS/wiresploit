import assert from 'node:assert/strict'
import { test } from 'node:test'
import { EMPTY_MESSAGE, UNKNOWN_MESSAGE, capabilityStatus, groupCapabilities } from './capabilities.js'

const cap = (id, kind, extra = {}) => ({
  id, kind, name: id, available: true, capture_supported: true, detail: {}, ...extra,
})

test('groups in fixed kind order', () => {
  const groups = groupCapabilities([cap('u', 'usb'), cap('n', 'network'), cap('la', 'logic_analyzer'), cap('n2', 'network')])
  assert.deepEqual(groups.map((g) => g.kind), ['logic_analyzer', 'network', 'usb'])
  assert.deepEqual(groups.map((g) => g.label), ['Logic analyzer', 'Network', 'USB'])
  assert.equal(groups[1].items.length, 2)
})

test('status text for onboard, detected, unavailable', () => {
  assert.deepEqual(capabilityStatus(cap('a', 'network')), { tone: 'ok', text: 'Available' })
  assert.deepEqual(capabilityStatus(cap('b', 'usb', { capture_supported: false })),
    { tone: 'muted', text: 'Detected, capture not supported yet' })
  assert.deepEqual(capabilityStatus(cap('c', 'logic_analyzer', { available: false, detail: { reason: 'Not found' } })),
    { tone: 'error', text: 'Not found' })
  assert.equal(capabilityStatus(cap('d', 'serial', { available: false })).text, 'Unavailable')
})

test('shows unknown message', () => {
  assert.equal(groupCapabilities(null), null)
  assert.equal(groupCapabilities(undefined), null)
  assert.equal(UNKNOWN_MESSAGE, 'This Node did not report its capabilities.')
})

test('EMPTY_MESSAGE is the text for a known but empty list', () => {
  assert.equal(EMPTY_MESSAGE, 'This Node reported no capabilities.')
  assert.deepEqual(groupCapabilities([]), [])
})
