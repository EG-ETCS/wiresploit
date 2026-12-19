import assert from 'node:assert/strict'
import { test } from 'node:test'
import { EMPTY_MESSAGE, UNKNOWN_MESSAGE, capabilityDetail, capabilityStatus, groupCapabilities } from './capabilities.js'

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

test('the sigrok record is listed under Protocol decoders with its count', () => {
  const sigrok = { id: 'sigrok', kind: 'decoders', name: 'sigrok-cli 0.7.2', available: true, capture_supported: true,
    detail: { source: 'sigrok-cli', libsigrokdecode: '0.5.3', decoders: [{ id: 'uart' }, { id: 'can' }], skipped: ['cc1101'] } }
  const [group] = groupCapabilities([sigrok])
  assert.equal(group.label, 'Protocol decoders')
  assert.equal(capabilityDetail(sigrok), '2 decoders, libsigrokdecode 0.5.3, 1 skipped')
  assert.deepEqual(capabilityStatus(sigrok), { tone: 'ok', text: 'Available' })
  const builtin = { ...sigrok, name: 'Built-in decoder list', detail: { source: 'builtin', reason: 'cannot run sigrok-cli', decoders: [{ id: 'uart' }] } }
  assert.equal(capabilityDetail(builtin), '1 decoder built in (cannot run sigrok-cli)')
  assert.equal(capabilityStatus(builtin).tone, 'muted')
})
