// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  excludedEventTypes,
  filterLocally,
  isEveryTypeHidden,
  mergeLiveMatches,
  orderEventTypes,
  pickAnswerForSession,
} from './eventFilter.js'

const packet = (n, type = 'onboard', extra = {}) => ({
  id: `e-${n}`, timestamp_ns: String(1000 + n), node_id: 'pi-a', event_type: type, ...extra,
})

test('chips: known types first, then the rest alphabetically, each once', () => {
  assert.deepEqual(orderEventTypes(['zeta', 'injection', 'onboard', 'alpha', 'onboard', 'network']),
    ['onboard', 'network', 'injection', 'alpha', 'zeta'])
  assert.deepEqual(orderEventTypes(['onboard']), ['onboard'])
})

test('no filter until a chip is turned off; the types off are sorted', () => {
  assert.equal(excludedEventTypes(new Set()), null)
  assert.deepEqual(excludedEventTypes(['network', 'injection', 'network']), ['injection', 'network'])
  const available = ['onboard', 'network']
  assert.equal(isEveryTypeHidden(available, new Set(['network'])), false)
  assert.equal(isEveryTypeHidden(available, new Set(['network', 'onboard', 'injection'])), true)
  // Chips not loaded yet
  assert.equal(isEveryTypeHidden([], new Set(['network'])), false)
})

test('live matches that arrived later are added in time order, each once', () => {
  const fromDatabase = [packet(2, 'network', { rowNumber: 7 }), packet(5, 'network', { rowNumber: 8 })]
  const live = [packet(1, 'network'), packet(2, 'network'), packet(3, 'onboard'),
    packet(4, 'network'), packet(6, 'network')]
  const rows = mergeLiveMatches(fromDatabase, live, ['onboard'], true)
  // Not e-1: before the window
  assert.deepEqual(rows.map((row) => row.id), ['e-2', 'e-4', 'e-5', 'e-6'])
  assert.deepEqual(rows.map((row) => row.rowNumber), [7, 8, 9, 10])
})

test('no live packets are added while the window is not at the newest page', () => {
  const fromDatabase = [packet(2, 'network', { rowNumber: 1 })]
  assert.equal(mergeLiveMatches(fromDatabase, [packet(9, 'network')], ['onboard'], false), fromDatabase)
})

test('with nothing from the database yet, every live match is shown', () => {
  const rows = mergeLiveMatches([], [packet(1), packet(2, 'network'), packet(3)], ['network'], true)
  assert.deepEqual(rows.map((row) => [row.id, row.rowNumber]), [['e-1', 1], ['e-3', 2]])
})

test('filtering locally leaves out the types turned off', () => {
  assert.deepEqual(filterLocally([packet(1), packet(2, 'network')], ['onboard']).map((p) => p.id), ['e-2'])
})

test('chips come only from the answer for the session shown', () => {
  const answer = { sessionId: 'S-1', types: [{ event_type: 'onboard', count: 3 }], error: null }
  assert.deepEqual(pickAnswerForSession(answer, 'S-1').types, answer.types)
  // Just after switching to S-2, S-1's chips are not shown (review fix).
  assert.deepEqual(pickAnswerForSession(answer, 'S-2'), { types: [], error: null })
})
