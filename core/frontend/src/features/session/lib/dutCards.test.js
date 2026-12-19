/**
 * Module: dutCards.test
 * Purpose: Tests for the text on the DUT cards.
 * Owner: Full Stack team
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { summarizeDutSessions, dutUsageLine, dutSpecLine, isListCut } from './dutCards.js'

test('sessions are counted per DUT with the latest start', () => {
  const map = summarizeDutSessions([
    { dut_id: 'D1', started_at: '2026-12-10T23:03:00Z' },
    { dut_id: 'D1', started_at: '2026-12-17T23:37:00Z' },
    { dut_id: 'D2', started_at: '2026-12-11T10:00:00Z' },
  ])
  assert.deepEqual(map.get('D1'), { count: 2, lastStartedAt: '2026-12-17T23:37:00Z' })
  assert.deepEqual(map.get('D2'), { count: 1, lastStartedAt: '2026-12-11T10:00:00Z' })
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
