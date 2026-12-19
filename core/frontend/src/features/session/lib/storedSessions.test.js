// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  NO_VALUE,
  describeBuses,
  describeTotals,
  formatCount,
  formatDuration,
  missingLine,
  parseIsoMs,
  splitDetails,
} from './storedSessions.js'

test('nanosecond times are read to the millisecond', () => {
  assert.equal(parseIsoMs('2026-12-06T18:36:23.123456789Z'), Date.parse('2026-12-06T18:36:23.123Z'))
  assert.equal(parseIsoMs('2026-12-06T18:36:23Z'), Date.parse('2026-12-06T18:36:23Z'))
  assert.ok(Number.isNaN(parseIsoMs(null)))
  assert.ok(Number.isNaN(parseIsoMs('not a time')))
})

test('duration runs from started_at to ended_at', () => {
  const session = { started_at: '2026-12-06T18:36:23.900000000Z', ended_at: '2026-12-06T19:38:28.000000001Z' }
  assert.equal(formatDuration(session), '01:02:04')
  assert.equal(formatDuration({ started_at: session.started_at, ended_at: null }), NO_VALUE)
  assert.equal(formatDuration({ started_at: session.ended_at, ended_at: session.started_at }), NO_VALUE)
})

test('a missing count is a dash', () => {
  assert.equal(formatCount(2034), (2034).toLocaleString())
  assert.equal(formatCount(0), '0')
  assert.equal(formatCount(null), NO_VALUE)
})

test('the footer counts sessions and packets', () => {
  const sessions = [{ event_count: 1000 }, { event_count: 204 }, { event_count: null }]
  assert.equal(describeTotals(sessions), `3 sessions on this Core · ${(1204).toLocaleString()} packets`)
  assert.equal(describeTotals([{ event_count: 1 }]), '1 session on this Core · 1 packet')
  assert.equal(describeTotals([]), '0 sessions on this Core · 0 packets')
})

test('buses are listed with their protocols', () => {
  const buses = [
    { bus_name: 'uart0', protocols: ['UART'] },
    { bus_name: '', protocols: ['I2C', 'SPI'] },
    { bus_name: 'spare', protocols: [] },
  ]
  assert.equal(describeBuses(buses), 'uart0 · UART, no bus name · I2C/SPI, spare')
})

test('empty details are named on one line instead of shown as dashes', () => {
  const { shown, missing } = splitDetails([['Operator', 'elansari'], ['Serial', '—'], ['Firmware', null], ['Clock domain', '']])
  assert.deepEqual(shown, [['Operator', 'elansari']])
  assert.equal(missingLine(missing), 'Not recorded yet: serial, firmware, clock domain')
  assert.equal(missingLine([]), null)
})

test('zero is a value, and acronyms keep their capitals', () => {
  const { shown, missing } = splitDetails([['Packets', '0'], ['DUT profile', NO_VALUE], ['Hardware ID', undefined]])
  assert.deepEqual(shown, [['Packets', '0']])
  assert.equal(missingLine(missing), 'Not recorded yet: DUT profile, hardware ID')
})
