/**
 * Module: LiveTimelineView
 * Purpose: Live timeline view: filter bar, packet table or protocol lanes, and
 *          the details and payload panes for the selected packet. The session
 *          tabs along the bottom choose what the table shows: the Live tab (the
 *          session recording now) or a stored session, read page by page.
 * Owner: Full Stack team
 *
 * Live and stored packets never mix: live ones come from useCapture, a
 * stored session's from useStoredSession, and only the selected tab's are
 * shown.
 *
 * Both Live and stored tabs have Lanes and Packets views; stored tabs remain read-only. The view, the PSF columns and auto-scroll are kept in this
 * browser's local storage (lib/timelinePreferences.js).
 *
 * The event-type chips (C-18) offer only the types the session has, and each
 * tab keeps its own. A stored tab is filtered by Elasticsearch, page by page.
 * The Live tab with a chip off shows what Elasticsearch has (newest first
 * loaded), plus the matching packets that arrived since.
 *
 * Memory is bounded (C-19): the selected tab holds at most 10,000 packets,
 * read 2,000 at a time as the analyst scrolls; a stored tab behind keeps one
 * page around the row the analyst was on. The Live tab follows the newest
 * packets; once the analyst scrolls up it stops following, reads older ones
 * from the database, and offers "Jump to newest".
 *
 * Search: a session-scoped substring match over event values. Live also merges
 * matching packets that arrived after the backend search began.
 */
import { compileSearch, payloadHighlightTerm } from './lib/eventSearch.js'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useAppContext } from '../../app/AppContext.jsx'
import { readMatchingPackets } from './api.js'
import { getTimestampMs } from '../../shared/lib/format.js'
import FilterBar from './components/FilterBar.jsx'
import PacketTable from './components/PacketTable.jsx'
import PacketDetails from './components/PacketDetails.jsx'
import PayloadView from './components/PayloadView.jsx'
import TimelineLanes from './components/TimelineLanes.jsx'
import SessionTabStrip from '../session/components/SessionTabStrip.jsx'
import { readTimelinePreferences, writeTimelinePreferences } from './lib/timelinePreferences.js'
import { useResizable } from '../../shared/hooks/useResizable.js'
import { forgetClosedSessions, useStoredSession } from './hooks/useStoredSession.js'
import { isHistoryCurrent, liveWindow } from './lib/storedWindow.js'
import { useEventTypes } from './hooks/useEventTypes.js'
import { isEveryTypeHidden, excludedEventTypes, filterLocally, mergeLiveMatches, orderEventTypes } from './lib/eventFilter.js'
import './liveTimeline.css'

// The lanes draw every block, so they hold fewer rows than the virtual table.
const MAX_LANE_ROWS = 1500
const SEARCH_DEBOUNCE_MS = 200
const PSF_COLUMNS_STORAGE_KEY = 'wiresploit.timeline.psfColumnsBySession.v1'
const EMPTY_PSF_COLUMNS = Object.freeze([])

function readPsfColumnsBySession() {
  try {
    const saved = JSON.parse(localStorage.getItem(PSF_COLUMNS_STORAGE_KEY) || '{}')
    if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return {}
    return Object.fromEntries(Object.entries(saved).filter(([key, columns]) =>
      key.startsWith('session:') && Array.isArray(columns) && columns.every((column) => typeof column === 'string')
    ))
  } catch {
    return {}
  }
}
const MIN_TABLE_HEIGHT_PX = 120
const MIN_PANE_WIDTH_PX = 220

function isSamePacketId(left, right) {
  return String(left) === String(right)
}

export default function LiveTimelineView() {
  const { capture, sessionTabs, session, setIsLiveScrolledUp } = useAppContext()
  const { packets, packetCount, isConnected, selectedPacketId, selectPacket } = capture
  const isLive = sessionTabs.isLiveActive
  const tabId = sessionTabs.activeId
  // The session the Live tab shows: its packets', or the one set up now.
  const liveSessionId = packets[packets.length - 1]?.session_id ?? session.current?.session_id ?? null
  const searchSessionId = isLive ? liveSessionId : tabId

  // Kept in this browser: the Lanes/Packets view and auto-scroll.
  const [preferences, setPreferences] = useState(readTimelinePreferences)
  const { shouldAutoScroll, viewMode } = preferences

  // Columns belong to a capture session, not to the global timeline preferences.
  // The same capture uses the same configuration when reopened as a stored tab.
  const columnSessionKey = searchSessionId ? `session:${searchSessionId}` : 'live:idle'
  const [psfColumnsBySession, setPsfColumnsBySession] = useState(readPsfColumnsBySession)
  const selectedPsfColumns = psfColumnsBySession[columnSessionKey] ?? EMPTY_PSF_COLUMNS
  useEffect(() => {
    try {
      const saved = Object.fromEntries(Object.entries(psfColumnsBySession).filter(([key]) => key.startsWith('session:')))
      localStorage.setItem(PSF_COLUMNS_STORAGE_KEY, JSON.stringify(saved))
    } catch {
      // The current session remains usable when browser storage is unavailable.
    }
  }, [psfColumnsBySession])
  const updatePreference = (key, value) => {
    setPreferences((previous) => ({ ...previous, [key]: value }))
  }
  useEffect(() => {
    writeTimelinePreferences(preferences)
  }, [preferences])

  // Event types turned off, per tab.
  const [hiddenByTab, setHiddenByTab] = useState({})
  const hiddenEventTypes = useMemo(() => new Set(hiddenByTab[tabId] ?? []), [hiddenByTab, tabId])
  const chips = useEventTypes(isLive ? liveSessionId : tabId, isLive ? packets : undefined)
  // A chip turned off stays shown, so it can be turned on again, even when
  // this session has no packets of its type.
  const chipTypes = useMemo(
    () => orderEventTypes([...chips.eventTypes, ...hiddenEventTypes]),
    [chips.eventTypes, hiddenEventTypes],
  )
  // The types Elasticsearch leaves out; null: no chip off, no filter. It does
  // not depend on the chips having loaded (C-18).
  const excludeTypes = useMemo(() => excludedEventTypes(hiddenEventTypes), [hiddenEventTypes])
  const isFiltered = excludeTypes !== null
  // Every type the session has is off (known once its chips have loaded).
  const isAllHidden = isEveryTypeHidden(chips.eventTypes, hiddenEventTypes)
  const filterKey = JSON.stringify(excludeTypes)

  // Holds packets only while a stored tab is selected.
  const stored = useStoredSession(isLive || isAllHidden ? null : tabId, { excludeTypes })
  // A closed tab's kept page is let go.
  useEffect(() => {
    forgetClosedSessions(sessionTabs.tabs.map((tab) => tab.id))
  }, [sessionTabs.tabs])

  const [searchTerm, setSearchTerm] = useState('')
  // Elasticsearch results while a search term is set; null means live view.
  const [searchResults, setSearchResults] = useState(null)
  const [searchTruncated, setSearchTruncated] = useState(false)
  const [isSearching, setIsSearching] = useState(false)
  const [searchError, setSearchError] = useState(null)

  // Drag the bar above the details to change their height, and the bar between
  // Packet details and Payload to change how the width is shared.
  const splitRef = useRef(null)
  const detailHeight = useResizable({
    axis: 'y', min: 100, invert: true, storageKey: 'wiresploit.timeline.detailHeight',
    max: () => (splitRef.current?.clientHeight ?? 600) - MIN_TABLE_HEIGHT_PX,
  })
  const detailsWidth = useResizable({
    axis: 'x', min: MIN_PANE_WIDTH_PX, storageKey: 'wiresploit.timeline.detailsWidth',
    max: () => (detailHeight.targetRef.current?.clientWidth ?? 800) - MIN_PANE_WIDTH_PX,
  })

  // Search the currently selected session, whether Live or Stored.
  useEffect(() => {
    const trimmedTerm = searchTerm.trim()

    if (!trimmedTerm || !searchSessionId) {
      setSearchResults(null)
      setSearchTruncated(false)
      setSearchError(null)
      setIsSearching(false)
      return undefined
    }

    try { compileSearch(trimmedTerm) } catch (error) {
      setSearchResults([])
      setSearchTruncated(false)
      setSearchError(error.message)
      setIsSearching(false)
      return undefined
    }

    const controller = new AbortController()
    setIsSearching(true)
    setSearchResults([])
    setSearchTruncated(false)
    setSearchError(null)

    const debounceTimer = setTimeout(async () => {
      try {
        const result = await readMatchingPackets(
          trimmedTerm,
          searchSessionId,
          controller.signal
        )
        if (controller.signal.aborted) return
        setSearchResults(result.packets)
        setSearchTruncated(result.truncated)
        setSearchError(null)
      } catch (error) {
        if (controller.signal.aborted || error.name === 'AbortError') return
        setSearchResults([])
        setSearchTruncated(false)
        setSearchError(String(error.message || error))
      } finally {
        if (!controller.signal.aborted) setIsSearching(false)
      }
    }, SEARCH_DEBOUNCE_MS)

    return () => {
      clearTimeout(debounceTimer)
      controller.abort()
    }
  }, [searchTerm, searchSessionId])

  const isSearchMode = searchResults !== null

  // The Live tab with a chip off (and no search): Elasticsearch for what is
  // stored, newest page first; holds nothing otherwise.
  const isLiveFiltered = isLive && !isSearchMode && isFiltered && !isAllHidden
  const liveFromDatabase = useStoredSession(isLiveFiltered && liveSessionId ? liveSessionId : null, {
    excludeTypes,
    isFromEnd: true,
    notBefore: capture.clearedThrough,
  })

  // The analyst scrolled up on the Live tab (no filter, no search, Packets
  // view): the table holds what it showed then, stops following, and reads
  // older and newer packets from the database. null while following.
  const [history, setHistory] = useState(null)
  const historyToken = useRef(0)
  // Bumped by "Jump to newest": the table starts again at the newest row.
  const [jump, setJump] = useState({ token: 0, rowId: null })
  // The Live table is at its last row (as PacketTable last reported).
  const isLiveAtBottom = useRef(true)
  const isHistoryAllowed =
    isLive && viewMode === 'packets' && !isSearchMode && !isFiltered && Boolean(liveSessionId)
  // Leaving the Live tab, turning a filter or search on, a new session or
  // Clear: back to following, in this render already (no old rows shown).
  const activeHistory = isHistoryCurrent(history, { isHistoryAllowed, liveSessionId, packetCount })
    ? history
    : null
  const liveHistory = useStoredSession(activeHistory ? activeHistory.sessionId : null, {
    seed: activeHistory,
    notBefore: capture.clearedThrough,
  })

  const jumpToNewest = useCallback(() => {
    isLiveAtBottom.current = true
    setHistory(null)
    setJump((previous) => ({ token: previous.token + 1, rowId: packets[packets.length - 1]?.id ?? null }))
  }, [packets])

  const handleLiveFollowChange = (isFollowing) => {
    isLiveAtBottom.current = isFollowing
    if (!isFollowing) {
      if (activeHistory || !isHistoryAllowed || packets.length === 0) return
      historyToken.current += 1
      setHistory({
        token: historyToken.current,
        sessionId: liveSessionId,
        window: liveWindow(packets, capture.hasOlder),
        total: packetCount,
        frozenAt: packetCount,
      })
    } else if (activeHistory && !liveHistory.hasAfter && !liveHistory.isLoading && !liveHistory.loadingMore) {
      // Back at the bottom, with nothing newer stored yet: follow again.
      jumpToNewest()
    }
  }

  // At the bottom with nothing newer stored (yet): follow the stream again.
  // Checked when a load ends too, since one that brings nothing new does not
  // move the table.
  const { hasAfter: historyHasAfter, isLoading: isHistoryLoading, loadingMore: historyLoadingMore } = liveHistory
  useEffect(() => {
    if (activeHistory && isLiveAtBottom.current && !historyHasAfter && !isHistoryLoading && !historyLoadingMore) {
      jumpToNewest()
    }
  }, [activeHistory, historyHasAfter, isHistoryLoading, historyLoadingMore, jumpToNewest])

  useEffect(() => {
    if (history && !activeHistory) {
      // The Live table starts again, following
      isLiveAtBottom.current = true
      setHistory(null)
    }
  }, [history, activeHistory])
  // While scrolled up, the stream's packets are not shown: hold fewer (C-19).
  useEffect(() => {
    setIsLiveScrolledUp(Boolean(activeHistory))
  }, [activeHistory, setIsLiveScrolledUp])
  useEffect(() => () => setIsLiveScrolledUp(false), [setIsLiveScrolledUp])
  const newSinceHistory = activeHistory ? Math.max(0, packetCount - activeHistory.frozenAt) : 0

  // Search results: what the Backend found, plus the live packets that match
  // and arrived since, without the types turned off. Sorted here, because the
  // database stays the timestamp authority. (The search itself is reworked
  // next, C-18.)
  
const searchRows = useMemo(() => {
  if (!isSearchMode) return []

  const matches = new Map(
    searchResults.map((packet) => [String(packet.id), packet])
  )

  // Only merge newly arrived packets when viewing Live.
  if (isLive) {
    try {
      const matchesQuery = compileSearch(searchTerm)
      packets.filter((packet) => packet.session_id === searchSessionId && matchesQuery(packet))
        .forEach((packet) => matches.set(String(packet.id), packet))
    } catch { return [] }
  }

  const filtered = [...matches.values()].filter(
    (packet) => !hiddenEventTypes.has(packet.event_type)
  )

  return filtered.sort(
    (left, right) => getTimestampMs(left) - getTimestampMs(right)
  )
}, [
  isSearchMode,
  searchResults,
  searchTerm,
  searchSessionId,
  packets,
  hiddenEventTypes,
  isLive,
])


  // The live packets are already in time order (useCapture inserts late
  // packets at their place).
  const { packets: databasePackets, error: databaseError, isLoading: isDatabaseLoading, hasAfter } =
    liveFromDatabase
  const historyPackets = liveHistory.packets
  const liveRows = useMemo(() => {
    if (!isLive || isSearchMode) return []
    if (activeHistory) return historyPackets
    if (!isFiltered) return packets
    if (isAllHidden) return []
    // No database answer (yet, or it failed): filter what the browser holds.
    if (!liveSessionId || databaseError || isDatabaseLoading) return filterLocally(packets, excludeTypes)
    return mergeLiveMatches(databasePackets, packets, excludeTypes, !hasAfter)
  }, [isLive, isSearchMode, activeHistory, historyPackets, isFiltered, isAllHidden, excludeTypes, packets, liveSessionId,
    databasePackets, databaseError, isDatabaseLoading, hasAfter])
  // Where the Live table reads more from the database, if anywhere.
  const livePaging = activeHistory ? liveHistory : isLiveFiltered ? liveFromDatabase : null

  const tableRows = isSearchMode ? searchRows : liveRows
  // The lanes show the newest rows only.
  const laneSourceRows = isLive ? tableRows : (isSearchMode ? searchRows : stored.packets)
  const laneRows = useMemo(() => laneSourceRows.slice(-MAX_LANE_ROWS), [laneSourceRows])
  const selectedPacket =
    tableRows.find((packet) => isSamePacketId(packet.id, selectedPacketId)) ||
    packets.find((packet) => isSamePacketId(packet.id, selectedPacketId)) ||
    null

  const toggleEventType = (eventType) => {
    setHiddenByTab((previous) => {
      const hidden = new Set(previous[tabId] ?? [])
      if (hidden.has(eventType)) hidden.delete(eventType)
      else hidden.add(eventType)
      return { ...previous, [tabId]: [...hidden] }
    })
  }

  const liveCountText = describeLiveCount({
    isFiltered, isAllHidden, isSearchMode, liveFromDatabase, liveRows, liveSessionId,
  })
  const liveEmptyMessage = isAllHidden
    ? ALL_HIDDEN_MESSAGE
    : buildEmptyMessage(isSearchMode, isSearching, searchError, isLiveFiltered)

 const storedSelectedPacket = isLive
  ? null
  : (isSearchMode ? searchRows : stored.packets).find(
      (packet) => isSamePacketId(packet.id, stored.selectedPacketId)
    ) || null
  const shownPacket = isLive ? selectedPacket : storedSelectedPacket

  const handlePsfColumnsChange = (columns) => {
    setPsfColumnsBySession((previous) => ({ ...previous, [columnSessionKey]: [...columns] }))
  }

  return (
    <div className="view">
      {isLive ? (
        <FilterBar
          searchTerm={searchTerm}
          onSearchTermChange={setSearchTerm}
          eventTypes={chipTypes}
          eventTypeCounts={chips.counts}
          hiddenEventTypes={hiddenEventTypes}
          onToggleEventType={toggleEventType}
          shouldAutoScroll={shouldAutoScroll}
          onAutoScrollChange={(value) => updatePreference('shouldAutoScroll', value)}
          isSearchMode={isSearchMode}
          isSearching={isSearching}
          matchCount={isSearchMode ? searchRows.length : packetCount}
          countText={liveCountText}
          isConnected={isConnected}
          viewMode={viewMode}
          onViewModeChange={(value) => updatePreference('viewMode', value)}
          searchTruncated={searchTruncated}
        />
      ) : (
        <StoredSessionBar
          searchTerm={searchTerm}
          onSearchTermChange={setSearchTerm}
          viewMode={viewMode}
          onViewModeChange={(value) => updatePreference('viewMode', value)}
        />
      )}

      <div className="timeline-split" ref={splitRef}>
        {viewMode === 'lanes' ? (
          <div className="timeline-events-view">
            <TimelineLanes
              rows={laneRows}
              selectedPacketId={isLive ? selectedPacketId : stored.selectedPacketId}
              onSelectPacket={isLive ? selectPacket : stored.selectPacket}
              shouldAutoScroll={isLive && shouldAutoScroll && !isSearchMode}
              emptyMessage={isLive
                ? liveEmptyMessage
                : (isSearchMode
                    ? (searchError ? `Search failed: ${searchError}` : isSearching ? 'Searching Elasticsearch…' : 'No packets match this search and the current filters.')
                    : (isAllHidden ? ALL_HIDDEN_MESSAGE : buildStoredEmptyMessage(stored, isFiltered)))}
            />
          </div>
        ) : isLive ? (
          // A new key per filter and per jump: each starts with its own scroll.
          <PacketTable
            key={`live|${columnSessionKey}|${filterKey}|${jump.token}`}
            rows={tableRows}
            selectedPacketId={selectedPacketId}
            onSelectPacket={selectPacket}
            shouldAutoScroll={shouldAutoScroll && !isSearchMode && !activeHistory}
            shouldRecheckFollowOnAppend={Boolean(activeHistory)}
            keepScrollAnchor={!isSearchMode}
            initialRowId={jump.rowId}
            onFollowChange={isSearchMode ? undefined : handleLiveFollowChange}
            onReachStart={livePaging?.hasBefore ? livePaging.loadBefore : undefined}
            onReachEnd={livePaging?.hasAfter ? livePaging.loadAfter : undefined}
            sessionId={liveSessionId}
            selectedPsfColumns={selectedPsfColumns}
            onSelectedPsfColumnsChange={handlePsfColumnsChange}
            bottomNotice={
              activeHistory ? (
                <button type="button" className="late-notice jump-notice" onClick={jumpToNewest}>
                  ↓ {newSinceHistory > 0 ? `${newSinceHistory.toLocaleString()} new ${newSinceHistory === 1 ? 'packet' : 'packets'} · ` : ''}
                  Jump to newest
                </button>
              ) : null
            }
            emptyMessage={liveEmptyMessage}
          />
        ) : (
          // A new key per tab: each stored session starts with its own scroll.
          <PacketTable
            key={`${tabId}|${filterKey}`}
            rows={isSearchMode ? searchRows : stored.packets}
            selectedPacketId={stored.selectedPacketId}
            onSelectPacket={stored.selectPacket}
            shouldAutoScroll={false}
            keepScrollAnchor
            onReachStart={!isSearchMode && stored.hasBefore ? stored.loadBefore : undefined}
            onReachEnd={!isSearchMode && stored.hasAfter ? stored.loadAfter : undefined}
            initialRowId={isSearchMode ? null : stored.restoreRowId}
            onTopRowChange={stored.rememberTopRow}
            sessionId={tabId}
            selectedPsfColumns={selectedPsfColumns}
            onSelectedPsfColumnsChange={handlePsfColumnsChange}
            emptyMessage={isAllHidden ? ALL_HIDDEN_MESSAGE : buildStoredEmptyMessage(stored, isFiltered)}
          />
        )}

        <div {...detailHeight.handleProps} aria-label="Resize packet details height" />
        <div
          className="timeline-detail-row"
          ref={detailHeight.targetRef}
          style={detailHeight.size === null ? undefined : { flex: `0 0 ${detailHeight.size}px` }}
        >
          <section
            className="timeline-pane"
            ref={detailsWidth.targetRef}
            style={detailsWidth.size === null ? undefined : { flex: `0 0 ${detailsWidth.size}px` }}
          >
            <div className="pane-title">Packet details</div>
            <PacketDetails packet={shownPacket} />
          </section>
          <div {...detailsWidth.handleProps} aria-label="Resize packet details width" />
          <section className="timeline-pane">
            <div className="pane-title">Payload</div>
            <PayloadView packet={shownPacket} highlightTerm={payloadHighlightTerm(searchTerm)} />
          </section>
        </div>
      </div>

      <SessionTabStrip />
    </div>
  )
}

/**
 * Above the table while a stored session is selected, in place of the filter
 * bar: which session it is and which of its packets are held.
 */
function StoredSessionBar({
  searchTerm,
  onSearchTermChange,
  viewMode,
  onViewModeChange,
}) {
  return (
    <div className="filterbar stored-bar">
      <div className="search-box">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <circle cx="11" cy="11" r="7" />
          <path d="M21 21l-4.3-4.3" />
        </svg>
        <input
          value={searchTerm}
          onChange={(event) => onSearchTermChange(event.target.value)}
          placeholder="Search payload or use field:value..."
          aria-label="Search payload or event fields"
        />
        {searchTerm && (
          <button
            type="button"
            className="btn-icon btn"
            onClick={() => onSearchTermChange('')}
            aria-label="Clear search"
          >
            ×
          </button>
        )}
      </div>

      <div className="timeline-view-switch" role="group" aria-label="Stored session view">
        <button
          type="button"
          className={viewMode === 'lanes' ? 'is-selected' : ''}
          aria-pressed={viewMode === 'lanes'}
          onClick={() => onViewModeChange('lanes')}
        >
          Lanes
        </button>
        <button
          type="button"
          className={viewMode === 'packets' ? 'is-selected' : ''}
          aria-pressed={viewMode === 'packets'}
          onClick={() => onViewModeChange('packets')}
        >
          Packets
        </button>
      </div>
    </div>
  )
}

const ALL_HIDDEN_MESSAGE = 'Every event type is turned off. Turn one on above to see its packets.'

function buildStoredEmptyMessage({ isLoading, error }, isFiltered) {
  if (isLoading) return 'Loading packets from the database…'
  if (error) return `Cannot load this session: ${error}`
  return isFiltered ? 'No packets of the shown event types.' : 'This session has no packets.'
}

/** The Live tab's counter while a chip is off; undefined for the default one. */
function describeLiveCount({ isFiltered, isAllHidden, isSearchMode, liveFromDatabase, liveRows, liveSessionId }) {
  if (isSearchMode || !isFiltered) return undefined
  if (isAllHidden) return '0 matches'
  if (!liveSessionId || liveFromDatabase.error) return `${liveRows.length.toLocaleString()} matches held here`
  if (liveFromDatabase.isLoading || liveFromDatabase.total === null) return 'Filtering…'
  // Matches stored when Elasticsearch answered, plus those that arrived since.
  const arrivedSince = liveFromDatabase.hasAfter ? 0 : liveRows.length - liveFromDatabase.packets.length
  const count = liveFromDatabase.total + arrivedSince
  return `${count.toLocaleString()} ${count === 1 ? 'match' : 'matches'}`
}

function buildEmptyMessage(isSearchMode, isSearching, searchError, isFiltered) {
  if (!isSearchMode) {
    if (isFiltered) return 'No packets of the shown event types yet.'
    return 'Press Start capture to begin listening. New events stored in the database appear here as they arrive.'
  }
  if (searchError) return `Search failed: ${searchError}`
  if (isSearching) return 'Searching Elasticsearch…'
  return 'No packets match this search and the current filters.'
 }
