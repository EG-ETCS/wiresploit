import assert from 'node:assert/strict'
import { test } from 'node:test'
import { groupNodes, isDirty, isPaired, listSummary, pickSelected, stateLabel, stateTone } from './nodeList.js'

const n = (id, status = 'online', role = 'capture', extra = {}) => ({ id, status, role, config: {}, ...extra })
const three = () => [n('pi-a', 'ready'), n('pi-c', 'unreachable'), n('pi-b', 'online')]

test('every Node is paired unless pairing is none', () => {
  assert.equal(isPaired(n('x')), true)
  assert.equal(isPaired(n('x', 'online', 'none', { pairing: 'none' })), false)
})

test('groupNodes puts Nodes not heard from after connected ones', () => {
  const g = groupNodes(three())
  assert.deepEqual(g.paired.map((x) => x.id), ['pi-a', 'pi-b', 'pi-c'])
  assert.deepEqual(g.notPaired, [])
})

test('a Node with pairing none goes to notPaired', () => {
  const g = groupNodes([n('a'), n('b', 'online', 'none', { pairing: 'none' })])
  assert.deepEqual(g.notPaired.map((x) => x.id), ['b'])
  assert.deepEqual(g.paired.map((x) => x.id), ['a'])
})

test('groupNodes of an empty list', () => {
  assert.deepEqual(groupNodes([]), { paired: [], notPaired: [] })
})

test('stateLabel wording', () => {
  assert.equal(stateLabel(n('a', 'running')), 'Recording')
  assert.equal(stateLabel(n('a', 'ready')), 'Ready for session')
  assert.equal(stateLabel(n('a', 'unreachable')), 'Not heard from')
  assert.equal(stateLabel(n('a', 'online', 'none')), 'No role yet')
  assert.equal(stateLabel(n('a', 'online', 'capture')), 'Online')
})

test('stateTone', () => {
  assert.equal(stateTone(n('a', 'running')), 'run')
  assert.equal(stateTone(n('a', 'ready')), 'ok')
  assert.equal(stateTone(n('a', 'online', 'capture')), 'ok')
  assert.equal(stateTone(n('a', 'online', 'none')), 'warn')
  assert.equal(stateTone(n('a', 'unreachable')), 'err')
})

test('listSummary', () => {
  assert.equal(listSummary(three()), '3 paired, 1 not heard from')
  assert.equal(listSummary([n('a'), n('b')]), '2 paired')
  assert.equal(listSummary([]), 'No Nodes')
  assert.equal(listSummary([n('a'), n('b', 'online', 'none', { pairing: 'none' })]), '1 paired, 1 not paired')
})

test('pickSelected', () => {
  assert.equal(pickSelected(three(), 'pi-c'), 'pi-c')
  assert.equal(pickSelected(three(), 'gone'), 'pi-a')
  assert.equal(pickSelected([n('b', 'online', 'none', { pairing: 'none' })], 'gone'), 'b')
  assert.equal(pickSelected([], 'x'), null)
})

test('isDirty compares role and config', () => {
  const a = { role: 'capture', config: { capture: { rateMSa: 10 } } }
  const draft = structuredClone(a)
  assert.equal(isDirty(a, draft), false)
  draft.config.capture.rateMSa = 20
  assert.equal(isDirty(a, draft), true)
})
