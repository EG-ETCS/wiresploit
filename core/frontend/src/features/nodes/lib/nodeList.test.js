import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  dirtyNodeIds, draftOf, draftsAfterSave, firstProblem, footerNote, displayName, formatLastReport, groupNodes, isDirty, isPaired, LED_HEX, ledHex, listSummary, nodeColor, pickSelected, sessionNameFor, stateLabel, stateTone, toUiNode, unpairedNode,
} from './nodeList.js'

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
  assert.equal(stateLabel(n('a', 'unreachable')), 'Unreachable')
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
  assert.equal(listSummary(three()), '3 paired, 1 unreachable')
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

test('draftOf copies role and config so edits do not touch the Node', () => {
  const node = n('a', 'online', 'capture', { config: { name: 'a', capture: { rateMSa: 4 } } })
  const draft = draftOf(node)
  assert.deepEqual(draft, { role: 'capture', config: node.config })
  draft.config.capture.rateMSa = 8
  assert.equal(node.config.capture.rateMSa, 4)
})

test('firstProblem puts settings errors before capture problems', () => {
  assert.equal(firstProblem({ name: 'Node name is required.' }, ['Turn on at least one channel.']), 'Node name is required.')
  assert.equal(firstProblem({}, ['Turn on at least one channel.']), 'Turn on at least one channel.')
  assert.equal(firstProblem({}, []), null)
})

test('footerNote order', () => {
  const base = { name: 'pi-a', isPaired: true, saveError: null, problem: null, isLocked: false, isDirty: false }
  assert.equal(footerNote(base), 'Saved in Core. The Node gets it when a session starts.')
  assert.equal(footerNote({ ...base, isDirty: true }), 'Unsaved changes on pi-a')
  assert.equal(footerNote({ ...base, isDirty: true, isLocked: true }), 'Stop the session to change node settings')
  assert.equal(footerNote({ ...base, isLocked: true, problem: 'Bad' }), 'Bad')
  assert.equal(footerNote({ ...base, problem: 'Bad', saveError: 'Core said no' }), 'Core said no')
  assert.equal(footerNote({ ...base, isPaired: false, saveError: 'x' }), 'Settings unlock once it is paired.')
})

test('draftsAfterSave replaces the draft that was sent', () => {
  const sent = { role: 'none', config: { name: 'a' } }
  const saved = n('a', 'online', 'capture', { config: { name: 'a' } })
  const next = draftsAfterSave({ a: sent, b: 'other' }, 'a', sent, saved)
  assert.deepEqual(next.a, { role: 'capture', config: { name: 'a' } })
  assert.equal(next.b, 'other')
})

test('draftsAfterSave keeps edits made while the save was in flight', () => {
  const sent = { role: 'none', config: { name: 'a' } }
  const newer = { role: 'none', config: { name: 'a-typed' } }
  const drafts = { a: newer }
  const next = draftsAfterSave(drafts, 'a', sent, n('a', 'online', 'capture', { config: { name: 'a' } }))
  assert.equal(next, drafts)
  assert.equal(next.a, newer)
})

test('dirtyNodeIds lists Nodes whose draft differs, listed or gone', () => {
  const a = n('a', 'online', 'capture', { config: { name: 'a' } })
  const b = n('b', 'online', 'capture', { config: { name: 'b' } })
  const edited = (node, name) => ({ role: node.role, config: { ...node.config, name } })
  const drafts = { a: draftOf(a), b: edited(b, 'b2'), gone: edited(n('gone', 'online', 'capture', { config: { name: 'g' } }), 'g2') }
  const lastSaved = { a: draftOf(a), b: draftOf(b), gone: { role: 'capture', config: { name: 'g' } } }
  assert.deepEqual(dirtyNodeIds([a, b], drafts, lastSaved), ['b', 'gone'])
})

test('dirtyNodeIds treats a draft equal to the last saved value as clean', () => {
  const a = n('a', 'online', 'capture', { config: { name: 'old' } })
  const saved = { role: 'capture', config: { name: 'new' } }
  assert.deepEqual(dirtyNodeIds([a], { a: saved }, { a: saved }), [])
})

test('dirtyNodeIds ignores a gone draft with no baseline and not paired Nodes', () => {
  const unpaired = n('u', 'online', 'none', { pairing: 'none', config: { name: 'u' } })
  const drafts = { u: { role: 'none', config: { name: 'changed' } }, gone: { role: 'none', config: {} } }
  assert.deepEqual(dirtyNodeIds([unpaired], drafts, {}), [])
})

test('an unpaired entry becomes a not paired Node', () => {
  const node = unpairedNode({ node_id: 'pi-x', name: 'Bench Pi', address: '192.0.2.7', seen_s_ago: 2 })
  assert.equal(node.pairing, 'none')
  assert.equal(node.id, 'pi-x')
  assert.equal(node.config.name, 'Bench Pi')
  assert.equal(node.address, '192.0.2.7')
  assert.equal(isPaired(node), false)
  assert.deepEqual(groupNodes([node]).notPaired.map((x) => x.id), ['pi-x'])
  assert.equal(unpairedNode({ node_id: 'pi-y', name: null, address: '' }).config.name, 'pi-y')
})

test('LED colour names map to hex values', () => {
  assert.equal(LED_HEX.cyan, '#1FE0E0')
  assert.equal(ledHex('cyan'), '#1FE0E0')
  assert.equal(Object.keys(LED_HEX).length, 8)
  assert.equal(ledHex(null), null)
  assert.equal(ledHex('white'), null)
})

test('stateLabel for a not paired Node', () => {
  assert.equal(stateLabel(n('a', 'online', 'none', { pairing: 'none' })), 'Not paired')
})

test('displayName prefers the saved name, then the reported name, then the node_id', () => {
  assert.equal(displayName({ node_id: 'serial1', name: 'Bench Pi' }, {}), 'Bench Pi')
  assert.equal(displayName({ node_id: 'serial1', name: null }, {}), 'serial1')
  assert.equal(displayName({ node_id: 'serial1', name: 'Bench Pi' }, { node_name: 'Saved' }), 'Saved')
  assert.equal(displayName({ node_id: 'serial1', name: 'Bench Pi', config: { name: 'Cfg' } }), 'Cfg')
})

test('a paired Node with the default config shows its announced name, not its serial', () => {
  const entry = {
    node_id: 'serial1', name: 'Bench Pi', led_color: 'red', address: 'http://pi:8701',
    connection: 'online', state: 'online',
    config: { name: 'Bench Pi', setup: { node_name: 'Bench Pi', max_capture_size_bytes: 268435456 } },
  }
  assert.equal(toUiNode(entry, 0).config.name, 'Bench Pi')
  assert.equal(toUiNode(entry, 0).ledColor, 'red')
})

test('the LED colour wins over the configured colour', () => {
  assert.equal(nodeColor({ ledColor: 'red', config: { color: '#c4a1ff' } }), ledHex('red'))
  assert.equal(nodeColor({ ledColor: null, config: { color: '#c4a1ff' } }), '#c4a1ff')
})

test('last report reads in seconds, then minutes, then hours', () => {
  const now = Date.parse('2026-12-19T01:10:00Z')
  assert.equal(formatLastReport('2026-12-19T01:09:58Z', now), '2 s ago')
  assert.equal(formatLastReport('2026-12-19T01:06:00Z', now), '4 min ago')
  assert.equal(formatLastReport('2026-12-18T22:10:00Z', now), '3 h ago')
  assert.equal(formatLastReport(null, now), '—')
  assert.equal(formatLastReport('2026-12-19T01:10:03Z', now), 'just now')
})

test('the session is named only for Nodes in it', () => {
  const current = { session_id: 'S-1', name: 'Smart lock UART' }
  assert.equal(sessionNameFor({ id: 'repi' }, [{ node_id: 'repi', session_id: 'S-1' }], current), 'Smart lock UART')
  assert.equal(sessionNameFor({ id: 'pi-c' }, [{ node_id: 'pi-c', session_id: null }], current), '—')
})

test('toUiNode keeps last_seen as lastSeen', () => {
  const entry = { node_id: 'serial1', connection: 'online', state: 'online', last_seen: '2026-12-19T01:00:05+00:00', config: {} }
  assert.equal(toUiNode(entry, 0).lastSeen, '2026-12-19T01:00:05+00:00')
  assert.equal(toUiNode({ ...entry, last_seen: undefined }, 0).lastSeen, null)
})
