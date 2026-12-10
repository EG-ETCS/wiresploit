/**
 * Module: useStoredSession
 * Purpose: A session's packets read from the database page by page (2000 at
 *          a time) as the analyst scrolls, both ways, holding at most
 *          MAX_PAGES pages (10,000 packets). Used for the stored session in
 *          the selected bottom tab, for the Live tab while a filter is on,
 *          and for the Live tab once the analyst scrolls up (C-19). The
 *          window rules are in lib/storedWindow.js.
 * Owner: Full Stack team
 *
 * A stored tab that is not selected keeps one page: the one around the row
 * the analyst was looking at. Shown again, it opens at once at that row, and
 * loads more as the analyst scrolls. excludeTypes filters in Elasticsearch
 * (C-18); a stored tab keeps only its latest filter's page. After a failed
 * load, the next one waits RETRY_AFTER_MS, so scrolling at the edge does
 * not send a request on every scroll event.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { readSessionPacketPage } from '../api.js'
import { comparePackets } from '../lib/packetOrder.js'
import {
  PAGE_SIZE,
  RETRY_AFTER_MS,
  appendPage,
  buildViewKey,
  deriveStartOffset,
  isRetryDue,
  nextCursor,
  pageAround,
  prependPage,
  previousCursor,
  startWindow,
  trimPageBefore,
  windowPackets,
} from '../lib/storedWindow.js'

// The page each stored tab keeps while another tab is selected, by session
// ID: {key, page, offset, total, topRowId, selectedPacketId}. One per open
// tab; forgetClosedSessions() drops the others.
const keptViews = new Map()
const ALL_TYPES = '*'

/**
 * Drop the kept pages of tabs that are no longer open.
 * @param {string[]} openSessionIds
 */
export function forgetClosedSessions(openSessionIds) {
  const open = new Set(openSessionIds)
  for (const sessionId of keptViews.keys()) if (!open.has(sessionId)) keptViews.delete(sessionId)
}

/**
 * @param {string | null} sessionId The session to read; null to hold nothing.
 * @param {object} [options]
 * @param {string[] | null} [options.excludeTypes] Leave these types out
 *   (null: none). Sorted, so the same filter gives the same key.
 * @param {boolean} [options.isFromEnd] Start at the newest page, not the first.
 * @param {{token: number, window: object, total: number} | null} [options.seed]
 *   Start from packets already held (the Live tab's), instead of asking.
 * @param {object | null} [options.notBefore] Leave out packets up to this one
 *   (the Live tab was cleared there).
 * @returns {{
 *   packets: object[], total: number|null, isLoading: boolean,
 *   loadingMore: 'before'|'after'|null, error: string|null,
 *   hasBefore: boolean, hasAfter: boolean, loadBefore: () => void, loadAfter: () => void,
 *   selectedPacketId: string|null, selectPacket: (packetId: string|null) => void,
 *   restoreRowId: string|null, rememberTopRow: (rowId: string|null) => void,
 * }}
 */
export function useStoredSession(
  sessionId,
  { excludeTypes = null, isFromEnd = false, seed = null, notBefore = null } = {},
) {
  // A string, so a new array with the same types does not start again.
  const filterKey = excludeTypes === null ? ALL_TYPES : JSON.stringify(excludeTypes)
  // A Clear (notBefore moves) starts again too: rows held may be cleared ones.
  const key = buildViewKey({ sessionId, isFromEnd, seed, excludeTypes, notBefore })
  // Only a stored tab keeps its page when another tab is selected.
  const shouldKeepView = Boolean(sessionId) && !isFromEnd && !seed

  const [view, setView] = useState(() => openView(key, { shouldKeepView, sessionId, seed }))
  // The row at the top of the table, as the analyst scrolls.
  const topRowId = useRef(view.restoreRowId)
  let current = view
  if (view.key !== key) {
    // Another tab or filter: start at once from what is kept, in this render.
    current = openView(key, { shouldKeepView, sessionId, seed })
    topRowId.current = current.restoreRowId
    setView(current)
  }
  const viewRef = useRef(current)
  viewRef.current = current
  // The key a page is being loaded for: one load at a time, set at once
  // (scroll events come faster than renders).
  const loadingKey = useRef(null)
  // When a failed load may be tried again.
  const retryAt = useRef(0)
  const notBeforeRef = useRef(notBefore)
  notBeforeRef.current = notBefore

  // Nothing kept: ask for the first page (or the newest).
  useEffect(() => {
    if (!key || !viewRef.current.isLoading) return undefined
    topRowId.current = null
    let isCurrent = true
    const types = filterKey === ALL_TYPES ? null : JSON.parse(filterKey)
    const request = isFromEnd ? { isNewestPage: true } : {}
    retryAt.current = 0
    readSessionPacketPage(sessionId, { ...request, size: PAGE_SIZE, excludeTypes: types })
      .then((answer) => {
        if (!isCurrent) return
        const page = trimPageBefore(answer, notBeforeRef.current, comparePackets)
        const offset = deriveStartOffset(answer, page.packets.length, isFromEnd)
        setView((previous) =>
          previous.key === key
            ? { ...previous, window: startWindow(page, request, offset), total: answer.total, isLoading: false }
            : previous,
        )
      })
      .catch((reason) => {
        if (!isCurrent) return
        setView((previous) =>
          previous.key === key ? { ...previous, error: String(reason.message || reason), isLoading: false } : previous,
        )
      })
    return () => {
      isCurrent = false
    }
  }, [key, sessionId, filterKey, isFromEnd])

  // Keep the page around the row the analyst is looking at, for when this
  // tab is shown again.
  const keepView = useCallback(() => {
    const shown = viewRef.current
    if (!shouldKeepView || !shown.window) return
    const around = pageAround(shown.window, topRowId.current)
    if (!around) return
    keptViews.set(sessionId, {
      key: shown.key,
      page: around.page,
      offset: around.offset,
      total: shown.total,
      topRowId: topRowId.current,
      selectedPacketId: shown.selectedPacketId,
    })
  }, [shouldKeepView, sessionId])

  useEffect(() => {
    keepView()
  }, [current.window, current.selectedPacketId, keepView])

  const rememberTopRow = useCallback(
    (rowId) => {
      topRowId.current = rowId
      keepView()
    },
    [keepView],
  )

  const loadMore = useCallback(
    (direction) => {
      const shown = viewRef.current
      const cursor = direction === 'after' ? nextCursor(shown.window) : previousCursor(shown.window)
      if (!key || !cursor || shown.isLoading || loadingKey.current === key) return
      if (!isRetryDue(retryAt.current, Date.now())) return
      loadingKey.current = key
      const request = { [direction]: cursor }
      const types = filterKey === ALL_TYPES ? null : JSON.parse(filterKey)
      setView((previous) => (previous.key === key ? { ...previous, loadingMore: direction } : previous))
      readSessionPacketPage(sessionId, { ...request, size: PAGE_SIZE, excludeTypes: types })
        .finally(() => {
          if (loadingKey.current === key) loadingKey.current = null
        })
        .then((answer) => {
          const page = trimPageBefore(answer, notBeforeRef.current, comparePackets)
          setView((previous) => {
            if (previous.key !== key) return previous
            const window =
              direction === 'after'
                ? appendPage(previous.window, page, request)
                : prependPage(previous.window, page, request)
            return { ...previous, window, total: answer.total, error: null, loadingMore: null }
          })
        })
        .catch((reason) => {
          retryAt.current = Date.now() + RETRY_AFTER_MS
          setView((previous) =>
            previous.key === key
              ? { ...previous, error: String(reason.message || reason), loadingMore: null }
              : previous,
          )
        })
    },
    [key, sessionId, filterKey],
  )

  const loadAfter = useCallback(() => loadMore('after'), [loadMore])
  const loadBefore = useCallback(() => loadMore('before'), [loadMore])
  const selectPacket = useCallback(
    (packetId) =>
      setView((previous) => (previous.key === key ? { ...previous, selectedPacketId: packetId } : previous)),
    [key],
  )
  const packets = useMemo(() => windowPackets(current.window), [current.window])

  return {
    packets,
    total: current.total,
    isLoading: current.isLoading,
    loadingMore: current.loadingMore,
    error: current.error,
    hasBefore: Boolean(previousCursor(current.window)),
    hasAfter: Boolean(nextCursor(current.window)),
    loadBefore,
    loadAfter,
    selectedPacketId: current.selectedPacketId,
    selectPacket,
    restoreRowId: current.restoreRowId,
    rememberTopRow,
  }
}

/** What a tab shows the moment it is selected. */
function openView(key, { shouldKeepView, sessionId, seed }) {
  const empty = {
    key, window: null, total: null, isLoading: false, loadingMore: null, error: null,
    selectedPacketId: null, restoreRowId: null,
  }
  if (!key) return empty
  if (seed) return { ...empty, window: seed.window, total: seed.total }
  const kept = shouldKeepView ? keptViews.get(sessionId) : null
  if (kept && kept.key === key) {
    return {
      ...empty,
      window: startWindow(kept.page, kept.page.request, kept.offset),
      total: kept.total,
      selectedPacketId: kept.selectedPacketId,
      restoreRowId: kept.topRowId,
    }
  }
  return { ...empty, isLoading: true }
}
