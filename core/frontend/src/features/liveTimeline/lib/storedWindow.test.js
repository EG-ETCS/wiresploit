// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  RETRY_AFTER_MS,
  appendPage,
  buildPageQuery,
  buildViewKey,
  cursorFor,
  deriveStartOffset,
  isHistoryCurrent,
  isRetryDue,
  liveWindow,
  nextCursor,
  pageAround,
  prependPage,
  previousCursor,
  startWindow,
  trimPageBefore,
  windowPackets,
  windowPosition,
} from './storedWindow.js'
import { topShift, visibleRange } from './virtualRows.js'

function page(from, count, { previous = `p${from}`, next = `n${from + count}` } = {}) {
  const packets = Array.from({ length: count }, (_, index) => ({ id: `e${from + index}` }))
  return { packets, previous, next }
}

test('a window numbers its packets by their place in the session', () => {
  const window = startWindow(page(0, 3, { previous: null }), {})
  assert.deepEqual(windowPackets(window).map((p) => [p.id, p.rowNumber]), [['e0', 1], ['e1', 2], ['e2', 3]])
  assert.equal(previousCursor(window), null)
  assert.equal(nextCursor(window), 'n3')
})

test('reading on drops the first page once the window is full', () => {
  let window = startWindow(page(0, 2, { previous: null }), {})
  window = appendPage(window, page(2, 2), { after: 'n2' }, 2)
  assert.equal(window.pages.length, 2)
  window = appendPage(window, page(4, 2, { next: null }), { after: 'n4' }, 2)
  assert.equal(window.pages.length, 2)
  // Packets 0 and 1 were dropped
  assert.equal(window.offset, 2)
  assert.deepEqual(windowPackets(window).map((p) => p.rowNumber), [3, 4, 5, 6])
  // The end of the session
  assert.equal(nextCursor(window), null)
  assert.deepEqual(windowPosition(window), { request: { after: 'n2' }, offset: 2 })
})

test('reading back drops the last page and keeps the numbering', () => {
  let window = startWindow(page(4, 2), { after: 'n4' }, 4)
  window = appendPage(window, page(6, 2), { after: 'n6' }, 2)
  window = prependPage(window, page(2, 2), { before: 'p4' }, 2)
  assert.equal(window.offset, 2)
  assert.deepEqual(windowPackets(window).map((p) => [p.id, p.rowNumber]),
    [['e2', 3], ['e3', 4], ['e4', 5], ['e5', 6]])
  // The dropped page can be read again
  assert.equal(nextCursor(window), 'n6')
  assert.equal(previousCursor(window), 'p2')
})

test('windowPackets copes with no window', () => {
  assert.deepEqual(windowPackets(null), [])
  assert.equal(nextCursor(null), null)
  assert.equal(windowPosition(null), null)
})

test('only the rows in view and a margin are drawn', () => {
  const view = { viewportHeight: 280, rowHeight: 28, rowCount: 10000, overscan: 5 }
  assert.deepEqual(visibleRange({ ...view, scrollTop: 0 }), { start: 0, end: 16 })
  assert.deepEqual(visibleRange({ ...view, scrollTop: 2800 }), { start: 95, end: 116 })
  assert.deepEqual(visibleRange({ ...view, scrollTop: 280000 }), { start: 9995, end: 10000 })
  assert.deepEqual(visibleRange({ ...view, scrollTop: 0, rowCount: 0 }), { start: 0, end: 0 })
})

test('topShift keeps the view on the same rows when the top changes', () => {
  const rows = (ids) => ids.map((id) => ({ id }))
  // Added above
  assert.equal(topShift(rows(['c', 'd']), rows(['a', 'b', 'c', 'd'])), 2)
  // Dropped from above
  assert.equal(topShift(rows(['a', 'b', 'c']), rows(['c', 'd'])), -2)
  // Only added below
  assert.equal(topShift(rows(['a', 'b']), rows(['a', 'b', 'c'])), 0)
  // Nothing in common
  assert.equal(topShift(rows(['a']), rows(['x'])), 0)
  assert.equal(topShift([], rows(['a'])), 0)
})

test('a cursor built from a packet is the one the Backend gives for it', () => {
  // From the Backend: encode_cursor([1796292000000000000, "pi-a", "e-1"])
  const packet = { timestamp_ns: '1796292000000000000', node_id: 'pi-a', psf: { event_id: 'e-1' } }
  assert.equal(cursorFor(packet), 'WzE3OTYyOTIwMDAwMDAwMDAwMDAsInBpLWEiLCJlLTEiXQ')
  assert.equal(cursorFor({ timestamp_ns: 'soon', node_id: 'pi-a' }), null)
  // From the Backend: encode_cursor([5, "pi-a", None]), a packet with no event ID
  assert.equal(cursorFor({ timestamp_ns: '5', node_id: 'pi-a' }), 'WzUsInBpLWEiLG51bGxd')
})

test('the live packets become pages that can load before and after them', () => {
  const live = [1, 2, 3, 4, 5].map((n) => ({ id: `e-${n}`, rowNumber: 40 + n, node_id: 'pi-a',
    timestamp_ns: String(1000 + n), psf: { event_id: `e-${n}` } }))
  const window = liveWindow(live, true, 2)
  assert.deepEqual(window.pages.map((page) => page.packets.map((p) => p.id)), [['e-1', 'e-2'], ['e-3', 'e-4'], ['e-5']])
  assert.equal(window.offset, 40)
  assert.equal(window.pages[0].previous, cursorFor(live[0]))
  assert.equal(window.pages[2].next, cursorFor(live[4]))
  // Nothing older
  assert.equal(liveWindow(live, false, 2).pages[0].previous, null)
  assert.deepEqual(windowPackets(window).map((p) => p.rowNumber), [41, 42, 43, 44, 45])

  assert.deepEqual(pageAround(window, 'e-4'), { page: window.pages[1], offset: 42 })
  assert.deepEqual(pageAround(window, 'gone'), { page: window.pages[0], offset: 40 })
})

test('packets up to the Clear point are left out of a page', () => {
  const compare = (left, right) => left.n - right.n
  const page = { packets: [{ n: 1 }, { n: 2 }, { n: 3 }], previous: 'p', next: 'n' }
  assert.equal(trimPageBefore(page, null, compare), page)
  assert.deepEqual(trimPageBefore(page, { n: 2 }, compare), { packets: [{ n: 3 }], previous: null, next: 'n' })
  assert.equal(trimPageBefore(page, { n: 0 }, compare), page)
})

test('a view starts again for a new filter or a Clear, not for the same filter', () => {
  const base = { sessionId: 'S-1', excludeTypes: ['network'] }
  assert.equal(buildViewKey({ sessionId: null }), null)
  assert.equal(buildViewKey(base), buildViewKey({ ...base, excludeTypes: ['network'] }))
  assert.notEqual(buildViewKey(base), buildViewKey({ ...base, excludeTypes: null }))
  // Clear moves notBefore: the matches held may be cleared ones (review fix).
  assert.notEqual(buildViewKey(base), buildViewKey({ ...base, notBefore: { id: 'e-9' } }))
  assert.notEqual(buildViewKey(base), buildViewKey({ ...base, isFromEnd: true }))
  assert.notEqual(buildViewKey(base), buildViewKey({ ...base, seed: { token: 1 } }))
})

test('the newest page starts at total minus the packets kept after a Clear', () => {
  assert.equal(deriveStartOffset({ total: 2500 }, 2000, true), 500)
  // 199 kept after a Clear: the rows still end at No. 2500 (review fix).
  assert.equal(deriveStartOffset({ total: 2500 }, 199, true), 2301)
  assert.equal(deriveStartOffset({ total: 2500 }, 2000, false), 0)
  assert.equal(deriveStartOffset({ total: 10 }, 20, true), 0)
})

test('a failed load waits before it is tried again', () => {
  const failedAt = 1000
  const retryAt = failedAt + RETRY_AFTER_MS
  assert.equal(isRetryDue(0, failedAt), true)
  assert.equal(isRetryDue(retryAt, failedAt + 10), false)
  assert.equal(isRetryDue(retryAt, retryAt), true)
})

test('the page query sends the types turned off, and last for the newest page', () => {
  assert.equal(buildPageQuery(), '')
  assert.equal(
    buildPageQuery({ isNewestPage: true, size: 2000, excludeTypes: ['injection', 'network'] }),
    'last=true&size=2000&exclude_event_type=injection&exclude_event_type=network',
  )
  assert.equal(buildPageQuery({ after: 'abc', eventTypes: ['onboard'] }), 'after=abc&event_type=onboard')
})

test('the scrolled-up Live view ends on Clear, a new session or a filter', () => {
  const history = { sessionId: 'S-1', frozenAt: 500 }
  const live = { isHistoryAllowed: true, liveSessionId: 'S-1', packetCount: 600 }
  assert.equal(isHistoryCurrent(history, live), true)
  assert.equal(isHistoryCurrent(null, live), false)
  assert.equal(isHistoryCurrent(history, { ...live, packetCount: 3 }), false)
  assert.equal(isHistoryCurrent(history, { ...live, liveSessionId: 'S-2' }), false)
  assert.equal(isHistoryCurrent(history, { ...live, isHistoryAllowed: false }), false)
})
