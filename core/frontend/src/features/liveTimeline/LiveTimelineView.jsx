/**
 * Module: LiveTimelineView
 * Purpose: Live timeline filters, packet and lane views, and selected event details.
 * Owner: Full Stack team
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { useAppContext } from '../../app/AppContext.jsx'
import { readMatchingPackets } from './api.js'
import { getTimestampMs } from '../../shared/lib/format.js'
import FilterBar from './components/FilterBar.jsx'
import PacketTable from './components/PacketTable.jsx'
import PacketDetails from './components/PacketDetails.jsx'
import PayloadView from './components/PayloadView.jsx'
import TimelineLanes from './components/TimelineLanes.jsx'
import { readTimelinePreferences, writeTimelinePreferences } from './lib/timelinePreferences.js'
import { useResizable } from '../../shared/hooks/useResizable.js'
import './liveTimeline.css'

const MAX_VISIBLE_ROWS = 1500
const SEARCH_DEBOUNCE_MS = 200
const MIN_TABLE_HEIGHT_PX = 120
const MIN_PANE_WIDTH_PX = 220
const PRESENTATION_FIELDS = new Set(['id', 'isLive', 'late', 'rowNumber'])

function isSamePacketId(left, right) {
  return String(left) === String(right)
}

export default function LiveTimelineView() {
  const { capture, session } = useAppContext()
  const { packets, isConnected, selectedPacketId, selectPacket } = capture
  const [preferences, setPreferences] = useState(readTimelinePreferences)
  const { searchTerm, selectedPsfColumns, shouldAutoScroll, viewMode } = preferences
  const hiddenEventTypes = useMemo(() => new Set(preferences.hiddenEventTypes), [preferences.hiddenEventTypes])

  // Elasticsearch results while a search term is set; null means live view.
  const [searchResults, setSearchResults] = useState(null)
  const [searchTruncated, setSearchTruncated] = useState(false)
  const [isSearching, setIsSearching] = useState(false)
  const [searchError, setSearchError] = useState(null)

  const splitRef = useRef(null)
  const detailHeight = useResizable({
    axis: 'y', min: 100, invert: true, storageKey: 'wiresploit.timeline.detailHeight',
    max: () => (splitRef.current?.clientHeight ?? 600) - MIN_TABLE_HEIGHT_PX,
  })
  const detailsWidth = useResizable({
    axis: 'x', min: MIN_PANE_WIDTH_PX, storageKey: 'wiresploit.timeline.detailsWidth',
    max: () => (detailHeight.targetRef.current?.clientWidth ?? 800) - MIN_PANE_WIDTH_PX,
  })

  const sessionId = packets[0]?.session_id || session.current?.session_id || null

  useEffect(() => {
    writeTimelinePreferences(preferences)
  }, [preferences])

  // Search the current session in Elasticsearch so older stored events and
  // fields not present in the visible table can also match.
  useEffect(() => {
    const trimmedTerm = searchTerm.trim()
    if (!trimmedTerm) {
      setSearchResults(null)
      setSearchTruncated(false)
      setSearchError(null)
      setIsSearching(false)
      return undefined
    }
    if (!sessionId) {
      setSearchResults([])
      setSearchTruncated(false)
      setSearchError(null)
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
        const result = await readMatchingPackets(trimmedTerm, sessionId, controller.signal)
        setSearchResults(result.packets)
        setSearchTruncated(result.truncated)
        setSearchError(null)
      } catch (error) {
        if (error.name === 'AbortError') return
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
  }, [searchTerm, sessionId])

  const isSearchMode = searchResults !== null
  const sourcePackets = useMemo(() => {
    if (!isSearchMode) return packets
    const matches = new Map(searchResults.map((packet) => [String(packet.id), packet]))
    const needle = searchTerm.trim().toLocaleLowerCase()
    if (needle) {
      packets.filter((packet) => containsEventValue(packet, needle)).forEach((packet) => {
        matches.set(String(packet.id), packet)
      })
    }
    return [...matches.values()]
  }, [isSearchMode, packets, searchResults, searchTerm])
  const eventTypes = useMemo(
    () => [...new Set(sourcePackets.map((packet) => packet.event_type).filter(Boolean))].sort(),
    [sourcePackets],
  )
  const visiblePackets = useMemo(() => {
    const filtered = sourcePackets.filter((packet) => !hiddenEventTypes.has(packet.event_type))
    if (!isSearchMode) return filtered
    return [...filtered].sort((left, right) => getTimestampMs(left) - getTimestampMs(right))
  }, [sourcePackets, hiddenEventTypes, isSearchMode])

  const tableRows = useMemo(() => visiblePackets.slice(-MAX_VISIBLE_ROWS), [visiblePackets])
  const selectedPacket =
    sourcePackets.find((packet) => isSamePacketId(packet.id, selectedPacketId)) ||
    packets.find((packet) => isSamePacketId(packet.id, selectedPacketId)) ||
    null

  const updatePreference = (key, value) => {
    setPreferences((previous) => ({ ...previous, [key]: value }))
  }

  const toggleEventType = (eventType) => {
    const next = new Set(preferences.hiddenEventTypes)
    if (next.has(eventType)) next.delete(eventType)
    else next.add(eventType)
    updatePreference('hiddenEventTypes', [...next])
  }

  return (
    <div className="view">
      <FilterBar
        searchTerm={searchTerm}
        onSearchTermChange={(value) => updatePreference('searchTerm', value)}
        eventTypes={eventTypes}
        hiddenEventTypes={hiddenEventTypes}
        onToggleEventType={toggleEventType}
        shouldAutoScroll={shouldAutoScroll}
        onAutoScrollChange={(value) => updatePreference('shouldAutoScroll', value)}
        isSearchMode={isSearchMode}
        isSearching={isSearching}
        matchCount={visiblePackets.length}
        isConnected={isConnected}
        viewMode={viewMode}
        onViewModeChange={(value) => updatePreference('viewMode', value)}
        searchTruncated={searchTruncated}
      />

      <div className="timeline-split" ref={splitRef}>
        <div className="timeline-events-view">
          {viewMode === 'lanes' ? (
            <TimelineLanes
              rows={tableRows}
              selectedPacketId={selectedPacketId}
              onSelectPacket={selectPacket}
              shouldAutoScroll={shouldAutoScroll && !isSearchMode}
              emptyMessage={buildEmptyMessage(isSearchMode, isSearching, searchError)}
            />
          ) : (
            <PacketTable
              rows={tableRows}
              selectedPacketId={selectedPacketId}
              onSelectPacket={selectPacket}
              shouldAutoScroll={shouldAutoScroll && !isSearchMode}
              emptyMessage={buildEmptyMessage(isSearchMode, isSearching, searchError)}
              sessionId={sessionId}
              selectedPsfColumns={selectedPsfColumns}
              onSelectedPsfColumnsChange={(columns) => updatePreference('selectedPsfColumns', columns)}
            />
          )}
        </div>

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
            <PacketDetails packet={selectedPacket} />
          </section>
          <div {...detailsWidth.handleProps} aria-label="Resize packet details width" />
          <section className="timeline-pane">
            <div className="pane-title">Payload</div>
            <PayloadView packet={selectedPacket} highlightTerm={searchTerm} />
          </section>
        </div>
      </div>
    </div>
  )
}

function buildEmptyMessage(isSearchMode, isSearching, searchError) {
  if (isSearching) return 'Searching Elasticsearch…'
  if (searchError) return `Search failed: ${searchError}`
  if (isSearchMode) return 'No packets match this search and the current filters.'
  return 'No packets yet. Configure a session and start capture to see events here.'
}

function containsEventValue(value, needle, isRoot = true) {
  if (Array.isArray(value)) return value.some((item) => containsEventValue(item, needle, false))
  if (value && typeof value === 'object') {
    return Object.entries(value).some(([key, child]) => {
      if (isRoot && PRESENTATION_FIELDS.has(key)) return false
      return containsEventValue(child, needle, false)
    })
  }
  return value !== null && value !== undefined && String(value).toLocaleLowerCase().includes(needle)
}
