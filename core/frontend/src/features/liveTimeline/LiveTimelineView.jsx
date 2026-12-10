/**
 * Module: LiveTimelineView
 * Purpose: Live timeline view: filter bar, packet table, and the details
 *          and payload panes for the selected packet. The session tabs along
 *          the bottom choose what the table shows: the Live tab (the session
 *          recording now) or a stored session, read page by page.
 * Owner: Full Stack team
 *
 * Live and stored packets never mix: live ones come from useCapture, a
 * stored session's from useStoredSession, and only the selected tab's are
 * shown.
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
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useAppContext } from '../../app/AppContext.jsx'
import { readMatchingPackets } from './api.js'
import { getTimestampMs } from '../../shared/lib/format.js'
import FilterBar, { EventTypeChips } from './components/FilterBar.jsx'
import PacketTable from './components/PacketTable.jsx'
import PacketDetails from './components/PacketDetails.jsx'
import PayloadView from './components/PayloadView.jsx'
import SessionTabStrip from '../session/components/SessionTabStrip.jsx'
import { useResizable } from '../../shared/hooks/useResizable.js'
import { forgetClosedSessions, useStoredSession } from './hooks/useStoredSession.js'
import { isHistoryCurrent, liveWindow } from './lib/storedWindow.js'
import { useEventTypes } from './hooks/useEventTypes.js'
import { isEveryTypeHidden, excludedEventTypes, filterLocally, mergeLiveMatches, orderEventTypes } from './lib/eventFilter.js'
import './liveTimeline.css'

const SEARCH_DEBOUNCE_MS = 200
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
  const [shouldAutoScroll, setShouldAutoScroll] = useState(true)
  // Elasticsearch results while a search term is set; null means live view.
  const [searchResults, setSearchResults] = useState(null)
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

  // A search term switches to a debounced substring search in Elasticsearch
  // (payload / protocol / event_type).
  useEffect(() => {
    const trimmedTerm = searchTerm.trim()
    // The search covers the live session only; stored ones get theirs later (C-17).
    if (!trimmedTerm || !isLive) {
      setSearchResults(null)
      setSearchError(null)
      return undefined
    }
    setIsSearching(true)
    const debounceTimer = setTimeout(async () => {
      try {
        setSearchResults(await readMatchingPackets(trimmedTerm))
        setSearchError(null)
      } catch (error) {
        setSearchResults([])
        setSearchError(String(error.message || error))
      } finally {
        setIsSearching(false)
      }
    }, SEARCH_DEBOUNCE_MS)
    return () => clearTimeout(debounceTimer)
  }, [searchTerm, packetCount, isLive])

  const isSearchMode = searchResults !== null
  const sourcePackets = isSearchMode ? searchResults : packets

  // The Live tab with a chip off (and no search): Elasticsearch for what is
  // stored, newest page first; holds nothing otherwise.
  const isLiveFiltered = isLive && !isSearchMode && isFiltered && !isAllHidden
  const liveFromDatabase = useStoredSession(isLiveFiltered && liveSessionId ? liveSessionId : null, {
    excludeTypes,
    isFromEnd: true,
    notBefore: capture.clearedThrough,
  })

  // The analyst scrolled up on the Live tab (no filter, no search): the
  // table holds what it showed then, stops following, and reads older and
  // newer packets from the database. null while following.
  const [history, setHistory] = useState(null)
  const historyToken = useRef(0)
  // Bumped by "Jump to newest": the table starts again at the newest row.
  const [jump, setJump] = useState({ token: 0, rowId: null })
  // The Live table is at its last row (as PacketTable last reported).
  const isLiveAtBottom = useRef(true)
  const isHistoryAllowed = isLive && !isSearchMode && !isFiltered && Boolean(liveSessionId)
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

  // Search results are sorted here, because the database stays the
  // timestamp authority. (The search itself is reworked next, C-18.)
  const searchRows = useMemo(() => {
    if (!isSearchMode) return []
    const filtered = searchResults.filter((packet) => !hiddenEventTypes.has(packet.event_type))
    return [...filtered].sort((left, right) => getTimestampMs(left) - getTimestampMs(right))
  }, [isSearchMode, searchResults, hiddenEventTypes])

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

  const storedSelectedPacket = isLive
    ? null
    : stored.packets.find((packet) => isSamePacketId(packet.id, stored.selectedPacketId)) || null
  const shownPacket = isLive ? selectedPacket : storedSelectedPacket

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
          onAutoScrollChange={setShouldAutoScroll}
          isSearchMode={isSearchMode}
          isSearching={isSearching}
          matchCount={isSearchMode ? searchRows.length : packetCount}
          countText={liveCountText}
          isConnected={isConnected}
        />
      ) : (
        <StoredSessionBar
          tab={sessionTabs.activeTab}
          stored={stored}
          isFiltered={isFiltered}
          isAllHidden={isAllHidden}
          chips={
            <EventTypeChips
              eventTypes={chipTypes}
              counts={chips.counts}
              hiddenEventTypes={hiddenEventTypes}
              onToggle={toggleEventType}
            />
          }
        />
      )}

      <div className="timeline-split" ref={splitRef}>
        {isLive ? (
          // A new key per filter and per jump: each starts with its own scroll.
          <PacketTable
            key={`live|${filterKey}|${jump.token}`}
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
            bottomNotice={
              activeHistory ? (
                <button type="button" className="late-notice jump-notice" onClick={jumpToNewest}>
                  ↓ {newSinceHistory > 0 ? `${newSinceHistory.toLocaleString()} new ${newSinceHistory === 1 ? 'packet' : 'packets'} · ` : ''}
                  Jump to newest
                </button>
              ) : null
            }
            emptyMessage={
              isAllHidden
                ? ALL_HIDDEN_MESSAGE
                : buildEmptyMessage(isSearchMode, isSearching, searchError, isLiveFiltered)
            }
          />
        ) : (
          // A new key per tab: each stored session starts with its own scroll.
          <PacketTable
            key={`${tabId}|${filterKey}`}
            rows={stored.packets}
            selectedPacketId={stored.selectedPacketId}
            onSelectPacket={stored.selectPacket}
            shouldAutoScroll={false}
            keepScrollAnchor
            onReachStart={stored.hasBefore ? stored.loadBefore : undefined}
            onReachEnd={stored.hasAfter ? stored.loadAfter : undefined}
            initialRowId={stored.restoreRowId}
            onTopRowChange={stored.rememberTopRow}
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
            <PayloadView packet={shownPacket} highlightTerm={isLive ? searchTerm : ''} />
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
function StoredSessionBar({ tab, stored, isFiltered, isAllHidden, chips }) {
  const { packets, isLoading, loadingMore, error } = stored
  const first = packets[0]?.rowNumber
  const last = packets[packets.length - 1]?.rowNumber
  const total = stored.total ?? (isFiltered ? null : tab?.eventCount)
  const noun = isFiltered ? 'Matches' : 'Packets'
  let range = null
  if (packets.length > 0) {
    range = `${noun} ${first.toLocaleString()}–${last.toLocaleString()}`
    if (Number.isInteger(total)) range += ` of ${total.toLocaleString()}`
  } else if (isAllHidden || (isFiltered && total === 0 && !isLoading)) {
    range = '0 matches'
  }
  let status = null
  if (isLoading) status = 'Loading…'
  else if (loadingMore === 'before') status = 'Loading earlier packets…'
  else if (loadingMore === 'after') status = 'Loading later packets…'

  return (
    <div className="filterbar stored-bar">
      <span className="stored-badge">Stored session · read-only</span>
      <span className="stored-name">{tab?.name ?? ''}</span>
      <span className="stored-id mono" title="Session ID">
        {tab?.id ?? ''}
      </span>
      {chips}
      <span className="stored-spacer" />
      {error && packets.length > 0 && (
        <span className="stored-error" role="alert">
          Cannot load more: {error}
        </span>
      )}
      {status && (
        <span className="filterbar-count" role="status">
          {status}
        </span>
      )}
      {range && <span className="filterbar-count">{range}</span>}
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
  return 'No packets match. Try another substring.'
}
