/**
 * Module: storedWindow
 * Purpose: The part of a stored session a tab holds in memory. A stored
 *          session is read page by page (GET /sessions/{id}/events/page);
 *          the tab keeps at most MAX_PAGES pages and drops the page farthest
 *          from where the analyst is reading, so memory stays bounded however
 *          long the session or however many tabs are open. Pure functions
 *          (never mutate their inputs), no I/O.
 * Owner: Full Stack team
 *
 * A window is { pages, offset }: pages in time order, each
 * { packets, previous, next, request }, and offset, the position in the
 * session of the first packet held (0 = the session's first packet).
 * request is how the page was asked for ({}, {after} or {before}): asking
 * again gives the same page, since a stored session never changes.
 */

export const PAGE_SIZE = 2000
export const MAX_PAGES = 5

/**
 * A window holding one page.
 * @param {{packets: object[], previous: string|null, next: string|null}} page
 * @param {object} request How the page was asked for.
 * @param {number} [offset=0] Position of the page's first packet in the session.
 */
export function startWindow(page, request, offset = 0) {
  return { pages: [{ ...page, request }], offset }
}

/** The page after the window; the first page is dropped beyond maxPages. */
export function appendPage(window, page, request, maxPages = MAX_PAGES) {
  let pages = [...window.pages, { ...page, request }]
  let offset = window.offset
  while (pages.length > maxPages) {
    offset += pages[0].packets.length
    pages = pages.slice(1)
  }
  return { pages, offset }
}

/** The page before the window; the last page is dropped beyond maxPages. */
export function prependPage(window, page, request, maxPages = MAX_PAGES) {
  let pages = [{ ...page, request }, ...window.pages]
  if (pages.length > maxPages) pages = pages.slice(0, maxPages)
  return { pages, offset: Math.max(0, window.offset - page.packets.length) }
}

/** @returns {string|null} Cursor for the page after the window, or null at the end. */
export function nextCursor(window) {
  return window?.pages[window.pages.length - 1]?.next ?? null
}

/** @returns {string|null} Cursor for the page before the window, or null at the start. */
export function previousCursor(window) {
  return window?.pages[0]?.previous ?? null
}

/**
 * Every packet held, in time order, numbered by its position in the session
 * (rowNumber, 1-based, the table's No. column).
 * @returns {object[]}
 */
export function windowPackets(window) {
  if (!window) return []
  const packets = []
  let rowNumber = window.offset
  for (const page of window.pages) {
    for (const packet of page.packets) {
      rowNumber += 1
      packets.push({ ...packet, rowNumber })
    }
  }
  return packets
}

/**
 * Where to start again when the tab is shown again: its first page's request
 * and position.
 * @returns {{request: object, offset: number} | null}
 */
export function windowPosition(window) {
  if (!window || window.pages.length === 0) return null
  return { request: window.pages[0].request, offset: window.offset }
}

/**
 * A cursor for "the packets after (or before) this one", built from a packet
 * the web application already has (a live one, say). It is the same thing
 * the Backend hands out: the packet's sort position [timestamp_ns, node_id,
 * psf.event_id] as JSON, in URL-safe base64 without padding (service.py
 * encode_cursor, C-19). timestamp_ns stays a string of digits here and is
 * written as a JSON number, so no precision is lost.
 * @param {object} packet
 * @returns {string | null} null if the packet has no usable timestamp.
 */
export function cursorFor(packet) {
  const nanoseconds = String(packet?.timestamp_ns ?? '')
  if (!/^\d{1,20}$/.test(nanoseconds)) return null
  // A missing event ID is null, as Elasticsearch gives it.
  const eventId = packet.psf?.event_id == null ? null : String(packet.psf.event_id)
  const json = `[${BigInt(nanoseconds)},${JSON.stringify(String(packet.node_id ?? ''))},${JSON.stringify(eventId)}]`
  const base64 = btoa(String.fromCharCode(...new TextEncoder().encode(json)))
  return base64.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

/**
 * The Live tab's packets as a window, when the analyst scrolls up and the
 * table stops following new ones: cut into pages of pageSize, each able to
 * ask for what is before or after it. Row numbers are kept.
 * @param {object[]} packets Sorted, numbered live packets.
 * @param {boolean} hasOlder Older packets were dropped (they are in the database).
 * @returns {{pages: object[], offset: number} | null}
 */
export function liveWindow(packets, hasOlder, pageSize = PAGE_SIZE) {
  if (packets.length === 0) return null
  const pages = []
  for (let start = 0; start < packets.length; start += pageSize) {
    const chunk = packets.slice(start, start + pageSize)
    pages.push({
      packets: chunk,
      previous: start > 0 || hasOlder ? cursorFor(chunk[0]) : null,
      // The database may have newer packets than the stream had delivered.
      next: cursorFor(chunk[chunk.length - 1]),
      request: null,
    })
  }
  return { pages, offset: Math.max(0, (packets[0].rowNumber ?? 1) - 1) }
}

/**
 * The page holding a row, and the session position of its first packet:
 * what a tab keeps when the analyst moves to another tab.
 * @param {{pages: object[], offset: number}} window
 * @param {string | null} rowId The row the analyst was looking at; the
 *   window's first page when it is not found.
 * @returns {{page: object, offset: number} | null}
 */
export function pageAround(window, rowId) {
  if (!window || window.pages.length === 0) return null
  let offset = window.offset
  for (const page of window.pages) {
    if (rowId != null && page.packets.some((packet) => String(packet.id) === String(rowId))) {
      return { page, offset }
    }
    offset += page.packets.length
  }
  return { page: window.pages[0], offset: window.offset }
}

/**
 * Leave out a page's packets up to and including `notBefore` (the newest
 * packet when the Live tab was cleared), so Clear is not undone by scrolling
 * up. When any are left out, nothing is before the page any more.
 * @param {{packets: object[], previous: string|null}} page
 * @param {object | null} notBefore
 * @param {(left: object, right: object) => number} compare packetOrder's comparePackets.
 */
export function trimPageBefore(page, notBefore, compare) {
  if (!notBefore) return page
  const packets = page.packets.filter((packet) => compare(packet, notBefore) > 0)
  if (packets.length === page.packets.length) return page
  return { ...page, packets, previous: null }
}

/**
 * The key of what a tab shows: a new key starts the tab again. It changes
 * with the session, the filter, a Clear (notBefore), whether it starts from
 * the newest page, and a new seed (the Live tab scrolled up).
 * @param {object} options
 * @param {string | null} options.sessionId null: nothing to show (null key).
 * @param {boolean} [options.isFromEnd]
 * @param {{token: number} | null} [options.seed]
 * @param {string[] | null} [options.excludeTypes] Sorted: the same filter
 *   gives the same key.
 * @param {{id: string} | null} [options.notBefore]
 * @returns {string | null}
 */
export function buildViewKey({ sessionId, isFromEnd = false, seed = null, excludeTypes = null, notBefore = null }) {
  if (!sessionId) return null
  const filterKey = excludeTypes === null ? '*' : JSON.stringify(excludeTypes)
  const clearedKey = notBefore ? String(notBefore.id) : ''
  return [isFromEnd ? 'end' : 'start', seed ? seed.token : '', sessionId, filterKey, clearedKey].join('|')
}

/**
 * The session position of the first packet of a tab's first page. From the
 * newest page it is the matches before it: total minus the packets kept
 * (packets left out after a Clear are not kept).
 * @param {{total: number}} answer The Backend's page.
 * @param {number} keptCount Packets of the page kept.
 * @param {boolean} isFromEnd The page is the newest one.
 * @returns {number}
 */
export function deriveStartOffset(answer, keptCount, isFromEnd) {
  return isFromEnd ? Math.max(0, answer.total - keptCount) : 0
}

/** How long a failed "load more" waits before it is tried again. */
export const RETRY_AFTER_MS = 3000

/**
 * @param {number} retryAtMs When a retry is allowed (0: at once).
 * @param {number} nowMs
 * @returns {boolean} A failed load may be tried again now.
 */
export function isRetryDue(retryAtMs, nowMs) {
  return nowMs >= retryAtMs
}

/**
 * Whether the Live tab's scrolled-up view still applies. It ends when the
 * analyst leaves the Live tab, turns a filter or search on, a new session
 * starts, or Clear restarts the count.
 * @param {{sessionId: string, frozenAt: number} | null} history
 * @param {{isHistoryAllowed: boolean, liveSessionId: string | null, packetCount: number}} live
 * @returns {boolean}
 */
export function isHistoryCurrent(history, { isHistoryAllowed, liveSessionId, packetCount }) {
  return (
    Boolean(history) &&
    isHistoryAllowed &&
    history.sessionId === liveSessionId &&
    packetCount >= history.frozenAt
  )
}

/**
 * The query string of GET /sessions/{id}/events/page.
 * @param {object} options
 * @param {string | null} [options.after] A cursor an earlier page gave as next.
 * @param {string | null} [options.before] A cursor an earlier page gave as previous.
 * @param {boolean} [options.isNewestPage] The newest page (`last=true`).
 * @param {number} [options.size]
 * @param {string[] | null} [options.eventTypes] Only these event types.
 * @param {string[] | null} [options.excludeTypes] None of these (the filter, C-18).
 * @returns {string} Empty when nothing is given.
 */
export function buildPageQuery({
  after = null, before = null, isNewestPage = false, size, eventTypes = null, excludeTypes = null,
} = {}) {
  const params = new URLSearchParams()
  if (after) params.set('after', after)
  if (before) params.set('before', before)
  if (isNewestPage) params.set('last', 'true')
  if (size) params.set('size', String(size))
  for (const eventType of eventTypes ?? []) params.append('event_type', eventType)
  for (const eventType of excludeTypes ?? []) params.append('exclude_event_type', eventType)
  return params.toString()
}
