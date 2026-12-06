// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { comparePackets, mergePackets, removePacketById, restorePackets } from './packetOrder.js'

const BASE_NS = 1789989925278009000n // > 2^53: needs BigInt to compare exactly

function packet(offsetNs, node = 'pi-01', extra = {}) {
  const timestampNs = String(BASE_NS + BigInt(offsetNs))
  return { id: `${node}-${timestampNs}`, node_id: node, timestamp_ns: timestampNs, ...extra }
}

function assertSortedAndNumbered(list) {
  list.forEach((item, index) => {
    assert.equal(item.rowNumber, index + 1, `row ${index} has No. ${item.rowNumber}`)
    if (index > 0) assert.ok(comparePackets(list[index - 1], item) <= 0, `row ${index} out of order`)
  })
}

// Small seeded PRNG so failures are reproducible.
function makeRandom(seed) {
  let state = seed
  return () => {
    state = (state * 1103515245 + 12345) % 2147483648
    return state / 2147483648
  }
}

test('heavy disorder across many batches ends fully sorted, nothing lost', () => {
  const random = makeRandom(42)
  const nodes = ['pi-01', 'pi-02', 'pi-03']
  const all = []
  for (let index = 0; index < 3000; index += 1) {
    all.push(packet(index * 1000, nodes[index % 3]))
  }
  // Deliver with up to 400 packets of disorder, in random-size batches,
  // and WITHOUT any late flag from the Backend.
  const shuffled = all
    .map((item, index) => ({ item, key: index + random() * 400 }))
    .sort((left, right) => left.key - right.key)
    .map(({ item }) => item)

  let list = []
  for (let start = 0; start < shuffled.length; ) {
    const size = 1 + Math.floor(random() * 40)
    list = mergePackets(list, shuffled.slice(start, start + size))
    start += size
  }
  const lateCount = list.filter((item) => item.late).length

  assert.equal(list.length, all.length)
  assert.deepEqual(list.map((item) => item.id), all.map((item) => item.id))
  assertSortedAndNumbered(list)
  assert.ok(lateCount > 0, 'test should exercise inserts')
})

test('a packet older than the last shown one is inserted and marked late, even if the Backend did not flag it', () => {
  let list = mergePackets([], [packet(100), packet(300)])
  list = mergePackets(list, [packet(200, 'pi-01', { late: false })])
  assert.deepEqual(list.map((item) => item.timestamp_ns), [100, 200, 300].map((n) => String(BASE_NS + BigInt(n))))
  assert.deepEqual(list.map((item) => item.late), [false, true, false])
  assertSortedAndNumbered(list)
})

test('a packet that fits at the end is not marked late, even if the Backend flagged it', () => {
  const list = mergePackets(mergePackets([], [packet(100)]), [packet(200, 'pi-01', { late: true })])
  assert.deepEqual(list.map((item) => item.late), [false, false])
})

test('a packet older than everything goes to the top', () => {
  const list = mergePackets(mergePackets([], [packet(500), packet(600)]), [packet(1)])
  assert.equal(list[0].timestamp_ns, String(BASE_NS + 1n))
  assertSortedAndNumbered(list)
})

test('same timestamp is ordered by node_id, like the Backend and Elasticsearch', () => {
  const list = mergePackets(mergePackets([], [packet(0, 'pi-02')]), [packet(0, 'pi-01')])
  assert.deepEqual(list.map((item) => item.node_id), ['pi-01', 'pi-02'])
  assert.equal(list[0].late, true)
})

test('1 ns apart beyond 2^53 is still ordered correctly', () => {
  const list = mergePackets([], [packet(1), packet(0)])
  assert.deepEqual(list.map((item) => item.timestamp_ns), [String(BASE_NS), String(BASE_NS + 1n)])
})

test('an unsorted batch is sorted on arrival', () => {
  const list = mergePackets([], [packet(3), packet(1), packet(2)])
  assert.deepEqual(list.map((item) => item.timestamp_ns), [1, 2, 3].map((n) => String(BASE_NS + BigInt(n))))
  assert.ok(list.every((item) => item.late === false))
})

test('does not mutate the previous list or its packets', () => {
  const previous = mergePackets([], [packet(100), packet(300)])
  const snapshot = JSON.stringify(previous)
  mergePackets(previous, [packet(200)])
  assert.equal(JSON.stringify(previous), snapshot)
})

test('removing a packet renumbers the rows after it', () => {
  const list = mergePackets([], [packet(1), packet(2), packet(3)])
  const next = removePacketById(list, list[0].id)
  assert.equal(next.length, 2)
  assertSortedAndNumbered(next)
})

test('stored packets loaded after a reload fill in around live ones, not marked late or new', () => {
  const live = mergePackets([], [packet(50), packet(60)])
  const restored = restorePackets(live, [packet(10), packet(50), packet(30)])
  assert.deepEqual(restored.map((item) => item.timestamp_ns), [10, 30, 50, 60].map((n) => String(BASE_NS + BigInt(n))))
  assertSortedAndNumbered(restored)
  assert.equal(restored.filter((item) => item.late).length, 0)
  assert.equal(restored.filter((item) => item.isLive).length, 0)
  assert.equal(restorePackets(restored, [packet(30)]), restored) // nothing new: same list
})
