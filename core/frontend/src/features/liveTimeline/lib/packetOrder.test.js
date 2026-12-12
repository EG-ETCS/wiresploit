// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  addStoredPackets,
  comparePackets,
  keepNewest,
  mergePackets,
  removePacketById,
  restoreNewestPage,
} from './packetOrder.js'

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

test('the newest stored page after a reload fills in around live ones, not marked late or new', () => {
  const live = mergePackets([], [packet(50), packet(60)])
  // 100 stored packets; the newest page holds the last 3 (10, 30, 50).
  const restored = restoreNewestPage(live, [packet(10), packet(30), packet(50)], 100)
  assert.deepEqual(restored.map((item) => item.timestamp_ns), [10, 30, 50, 60].map((n) => String(BASE_NS + BigInt(n))))
  assert.deepEqual(restored.map((item) => item.rowNumber), [98, 99, 100, 101])
  assert.equal(restored.filter((item) => item.late).length, 0)
  assert.equal(restored.filter((item) => item.isLive).length, 0)
  // Nothing stored: same list
  assert.equal(restoreNewestPage(restored, [], 100), restored)
})

test('dropping the oldest keeps the numbers; a packet older than the first row is left out', () => {
  const list = mergePackets([], [1, 2, 3, 4, 5].map((n) => packet(n * 10)))
  const kept = keepNewest(list, 3)
  assert.deepEqual(kept.map((item) => item.rowNumber), [3, 4, 5])
  assert.equal(keepNewest(kept, 3), kept)
  // 35 fits between 30 and 40: inserted (late), the rows after it move down.
  // 5 is older than everything held: in Elasticsearch, not added; numbers move up.
  const next = mergePackets(kept, [packet(35), packet(5)])
  assert.deepEqual(next.map((item) => item.timestamp_ns), [30, 35, 40, 50].map((n) => String(BASE_NS + BigInt(n))))
  assert.deepEqual(next.map((item) => item.rowNumber), [4, 5, 6, 7])
  assert.equal(next[1].late, true)
})

test('stored packets read after a reload fill the gap, numbered on', () => {
  const shown = restoreNewestPage([], [packet(10), packet(20)], 10)
  // 30 was on its way to Elasticsearch during the reload; 40 came by the stream.
  const withLive = mergePackets(shown, [packet(40)])
  const rows = addStoredPackets(withLive, [packet(20), packet(30), packet(40)])
  assert.deepEqual(rows.map((row) => row.timestamp_ns), [10, 20, 30, 40].map((n) => String(BASE_NS + BigInt(n))))
  assert.deepEqual(rows.map((row) => row.rowNumber), [9, 10, 11, 12])
  assert.equal(rows[2].late, false)
  assert.equal(addStoredPackets(rows, [packet(30)]), rows)
})
