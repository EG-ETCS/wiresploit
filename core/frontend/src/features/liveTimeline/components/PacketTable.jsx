/**
 * Module: PacketTable
 * Purpose: The scrolling packet table of the Live timeline and of stored
 *          sessions. Only the rows in view (and a margin) are drawn, so it
 *          stays smooth at any number of rows (lib/virtualRows.js). The analyst
 *          can add PSF fields as extra columns (PsfColumnPicker).
 * Owner: Full Stack team
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import EventTypeTag from './EventTypeTag.jsx'
import PsfColumnPicker from './PsfColumnPicker.jsx'
import { stringifyEventJson } from '../../../shared/lib/eventJson.js'
import { buildPsfPreview, formatClockTime } from '../../../shared/lib/format.js'
import { DEFAULT_ROW_HEIGHT_PX, topShift, visibleRange } from '../lib/virtualRows.js'

const BASE_COLUMNS = ['No.', 'Timestamp', 'Node', 'Event', 'Protocol', 'Duration', 'Length', 'PSF']
const NO_PSF_COLUMNS = []
// Within this distance of the bottom, the table counts as "following" the feed.
const FOLLOW_THRESHOLD_PX = 40
// How long the "late packet inserted" notice stays if not clicked.
const LATE_NOTICE_TIMEOUT_MS = 10000
// Within this many rows of the first or last row, more rows are asked for.
const REACH_ROWS = 40
const DEFAULT_HEAD_HEIGHT_PX = 33
// How long a row keeps its arrival highlight (liveTimeline.css: row-arrival,
// row-late-arrival), and how many first-drawn times are remembered.
const ARRIVAL_MS = 2500
const LATE_ARRIVAL_MS = 6000
const MAX_REMEMBERED_ROWS = 20000

/**
 * @param {object} props
 * @param {object[]} props.rows Packets to show, in display order.
 * @param {string | null} props.selectedPacketId
 * @param {(packetId: string) => void} props.onSelectPacket
 * @param {boolean} props.shouldAutoScroll Keep the newest row in view.
 * @param {string} props.emptyMessage Shown when there are no rows.
 * @param {string | null} [props.sessionId] Session whose PSF keys the column
 *   picker offers.
 * @param {string[]} [props.selectedPsfColumns] PSF field paths shown as columns.
 * @param {(columns: string[]) => void} [props.onSelectedPsfColumnsChange]
 * @param {boolean} [props.keepScrollAnchor] Stay on the same rows when rows are
 *   added above or dropped from above (a stored session read page by page).
 * @param {() => void} [props.onReachStart] Called when the analyst scrolls
 *   near the first row.
 * @param {() => void} [props.onReachEnd] Called when the analyst scrolls near
 *   the last row.
 * @param {string | null} [props.initialRowId] Open with this row at the top
 *   (a stored tab shown again).
 * @param {(rowId: string | null) => void} [props.onTopRowChange] The row at the
 *   top, as the analyst scrolls.
 * @param {(isFollowing: boolean) => void} [props.onFollowChange] The analyst
 *   scrolled away from the last row (false) or back to it (true).
 * @param {import('react').ReactNode} [props.bottomNotice] Pinned to the bottom
 *   of the table (the Live tab's "Jump to newest").
 * @param {boolean} [props.shouldRecheckFollowOnAppend] Rows added below the analyst
 *   (no auto-scroll) can leave them above the last row: report that with
 *   onFollowChange(false), though they did not scroll.
 */
export default function PacketTable({
  rows,
  selectedPacketId,
  onSelectPacket,
  shouldAutoScroll,
  emptyMessage,
  sessionId = null,
  selectedPsfColumns = NO_PSF_COLUMNS,
  onSelectedPsfColumnsChange,
  keepScrollAnchor = false,
  onReachStart,
  onReachEnd,
  initialRowId = null,
  onTopRowChange,
  onFollowChange,
  bottomNotice = null,
  shouldRecheckFollowOnAppend = false,
}) {
  const scrollContainer = useRef(null)
  const headRef = useRef(null)
  const firstDrawnRow = useRef(null)
  // True while the analyst is at the bottom. Scrolling up stops auto-scroll,
  // so looking at an older (or late) row is not interrupted by new arrivals.
  const isFollowingFeed = useRef(true)
  // Late packets already counted, so each one is announced only once.
  const announcedLateIds = useRef(new Set())
  // When each row was first drawn: its arrival highlight runs once, and is
  // not replayed when it scrolls out of view and back in.
  const firstDrawnAt = useRef(new Map())
  const previousRows = useRef(rows)
  const [lateNotice, setLateNotice] = useState({ count: 0, lastLateId: null })
  const [view, setView] = useState({ scrollTop: 0, viewportHeight: 600 })
  const [rowHeight, setRowHeight] = useState(DEFAULT_ROW_HEIGHT_PX)
  const [headHeight, setHeadHeight] = useState(DEFAULT_HEAD_HEIGHT_PX)
  // The row to open at, until the rows are drawn and measured.
  const pendingRowId = useRef(initialRowId)
  // PSF keys of the rows held here, offered while the Backend's list loads.
  const fallbackPsfKeys = useMemo(() => psfKeysFromRows(rows), [rows])
  // Base columns, the chosen PSF columns, and the picker's own cell.
  const columnCount = BASE_COLUMNS.length + selectedPsfColumns.length + 1

  const handleScroll = () => {
    const element = scrollContainer.current
    if (!element) return
    const distanceFromBottomPx = element.scrollHeight - element.scrollTop - element.clientHeight
    const isFollowing = distanceFromBottomPx < FOLLOW_THRESHOLD_PX
    if (isFollowing !== isFollowingFeed.current) onFollowChange?.(isFollowing)
    isFollowingFeed.current = isFollowing
    setView({ scrollTop: element.scrollTop, viewportHeight: element.clientHeight })
    if (onTopRowChange) {
      const topIndex = Math.min(rows.length - 1, Math.max(0, Math.floor(element.scrollTop / rowHeight)))
      onTopRowChange(rows[topIndex]?.id ?? null)
    }
    const reachPx = REACH_ROWS * rowHeight
    if (onReachEnd && distanceFromBottomPx < reachPx) onReachEnd()
    if (onReachStart && element.scrollTop < reachPx) onReachStart()
  }

  // Follow the table's height as the panes are resized.
  useEffect(() => {
    const element = scrollContainer.current
    if (!element || typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(() => {
      setView((previous) => ({ ...previous, viewportHeight: element.clientHeight }))
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  // Every row has the same height: measure one drawn row and the header.
  useLayoutEffect(() => {
    const measured = firstDrawnRow.current?.offsetHeight
    if (measured && Math.abs(measured - rowHeight) > 0.5) setRowHeight(measured)
    const head = headRef.current?.offsetHeight
    if (head && Math.abs(head - headHeight) > 0.5) setHeadHeight(head)
  })

  // Open at the row the analyst left (once the row height is measured).
  useLayoutEffect(() => {
    const element = scrollContainer.current
    const rowId = pendingRowId.current
    if (rowId == null || !element || rows.length === 0) return
    const measured = firstDrawnRow.current?.offsetHeight
    // Measured next render
    if (measured && Math.abs(measured - rowHeight) > 0.5) return
    pendingRowId.current = null
    const index = rows.findIndex((packet) => String(packet.id) === String(rowId))
    if (index <= 0) return
    isFollowingFeed.current = false
    element.scrollTop = index * rowHeight
    setView({ scrollTop: element.scrollTop, viewportHeight: element.clientHeight })
  }, [rows, rowHeight])

  // A stored session gained or lost a page at the top: stay on the same rows.
  useLayoutEffect(() => {
    const shift = keepScrollAnchor ? topShift(previousRows.current, rows) : 0
    previousRows.current = rows
    const element = scrollContainer.current
    if (shift !== 0 && element) {
      element.scrollTop += shift * rowHeight
      setView({ scrollTop: element.scrollTop, viewportHeight: element.clientHeight })
    }
  }, [rows, keepScrollAnchor, rowHeight])

  // Rows added below: still at the last row?
  useLayoutEffect(() => {
    const element = scrollContainer.current
    if (!shouldRecheckFollowOnAppend || !isFollowingFeed.current || !element) return
    if (element.scrollHeight - element.scrollTop - element.clientHeight >= FOLLOW_THRESHOLD_PX) {
      isFollowingFeed.current = false
      onFollowChange?.(false)
    }
  }, [rows, shouldRecheckFollowOnAppend, onFollowChange])

  useEffect(() => {
    if (shouldAutoScroll && isFollowingFeed.current && scrollContainer.current) {
      scrollContainer.current.scrollTop = scrollContainer.current.scrollHeight
    }
    // The newest row, not the count: once the Live tab holds its most, a new
    // packet replaces the oldest and the count stays the same.
  }, [rows.length, rows[rows.length - 1]?.id, shouldAutoScroll])

  // A late packet lands ABOVE the bottom, where the analyst is not looking:
  // count it so the notice can point to it.
  useEffect(() => {
    const newLatePackets = rows.filter(
      (packet) => packet.late && !announcedLateIds.current.has(String(packet.id)),
    )
    if (newLatePackets.length === 0) return
    newLatePackets.forEach((packet) => announcedLateIds.current.add(String(packet.id)))
    setLateNotice((previous) => ({
      count: previous.count + newLatePackets.length,
      lastLateId: newLatePackets[newLatePackets.length - 1].id,
    }))
  }, [rows])

  useEffect(() => {
    if (lateNotice.count === 0) return undefined
    const timer = setTimeout(() => setLateNotice({ count: 0, lastLateId: null }), LATE_NOTICE_TIMEOUT_MS)
    return () => clearTimeout(timer)
  }, [lateNotice])

  const { start, end } = visibleRange({
    scrollTop: view.scrollTop - headHeight,
    viewportHeight: view.viewportHeight,
    rowHeight,
    rowCount: rows.length,
  })
  const drawnRows = rows.slice(start, end)
  const renderedAt = Date.now()

  // After drawing: remember when each row was first drawn.
  useEffect(() => {
    const drawnAt = firstDrawnAt.current
    const now = Date.now()
    drawnRows.forEach((packet) => {
      if (!drawnAt.has(String(packet.id))) drawnAt.set(String(packet.id), now)
    })
    if (drawnAt.size > MAX_REMEMBERED_ROWS) {
      // Forget the oldest (a Map keeps insertion order).
      const excess = drawnAt.size - MAX_REMEMBERED_ROWS
      Array.from(drawnAt.keys()).slice(0, excess).forEach((id) => drawnAt.delete(id))
    }
  })

  const showLatestLatePacket = () => {
    const packetId = lateNotice.lastLateId
    setLateNotice({ count: 0, lastLateId: null })
    const element = scrollContainer.current
    if (packetId == null || !element) return
    const index = rows.findIndex((packet) => String(packet.id) === String(packetId))
    // Stop following first, so the next arrival does not scroll away from it.
    isFollowingFeed.current = false
    if (index >= 0) {
      element.scrollTop = headHeight + index * rowHeight - element.clientHeight / 2 + rowHeight / 2
    }
    onSelectPacket(packetId)
  }

  return (
    <div className="packet-table-wrap" ref={scrollContainer} onScroll={handleScroll}>
      <table className="data-table is-mono packet-table">
        <thead ref={headRef}>
          <tr>
            {BASE_COLUMNS.map((column) => (
              <th key={column}>{column}</th>
            ))}
            {selectedPsfColumns.map((path) => (
              <th className="psf-dynamic-column" key={path} title={`psf.${path}`}>
                <span>{path}</span>
                <button
                  type="button"
                  className="psf-column-remove"
                  aria-label={`Remove PSF column ${path}`}
                  title={`Remove psf.${path}`}
                  onClick={() => onSelectedPsfColumnsChange?.(selectedPsfColumns.filter((item) => item !== path))}
                >
                  ×
                </button>
              </th>
            ))}
            <th className="psf-column-picker-cell">
              {onSelectedPsfColumnsChange && (
                <PsfColumnPicker
                  sessionId={sessionId}
                  selectedColumns={selectedPsfColumns}
                  fallbackKeys={fallbackPsfKeys}
                  onSelectedColumnsChange={onSelectedPsfColumnsChange}
                />
              )}
            </th>
          </tr>
        </thead>
        <tbody>
          {start > 0 && <SpacerRow height={start * rowHeight} columnCount={columnCount} />}
          {drawnRows.map((packet, index) => {
            const isSelected = String(packet.id) === String(selectedPacketId)
            // Highlighted only while its arrival animation runs.
            const drawnAt = firstDrawnAt.current.get(String(packet.id))
            const isFresh =
              drawnAt === undefined || renderedAt - drawnAt < (packet.late ? LATE_ARRIVAL_MS : ARRIVAL_MS)
            const rowClass =
              'is-clickable' +
              (isSelected ? ' is-selected' : '') +
              (packet.isLive && isFresh ? ' is-new' : '') +
              (packet.late ? ' is-late' : '') +
              (packet.late && isFresh ? ' is-fresh' : '')
            return (
              <tr
                key={packet.id}
                ref={index === 0 ? firstDrawnRow : undefined}
                data-packet-id={String(packet.id)}
                className={rowClass}
                onClick={() => onSelectPacket(packet.id)}
              >
                <td className="faint" title={String(packet.id)}>
                  {packet.rowNumber ?? (start + index + 1)}
                </td>
                <td>{formatClockTime(packet.timestamp)}</td>
                <td>{packet.node_id ?? ''}</td>
                <td>
                  {packet.malformed && (
                    <span className="malformed-flag" title="payload_hex missing or invalid">
                      !
                    </span>
                  )}
                  <EventTypeTag eventType={packet.event_type} />
                </td>
                <td>{packet.protocol ?? ''}</td>
                <td>{packet.duration ?? ''}</td>
                <td>{packet.length_bytes ?? ''}</td>
                <td className="psf-cell" title={stringifyEventJson(packet.psf ?? {})}>
                  {buildPsfPreview(packet.psf)}
                </td>
                {selectedPsfColumns.map((path) => (
                  <td className="psf-dynamic-cell" key={path} title={formatPsfValue(packet.psf, path)}>
                    {formatPsfValue(packet.psf, path)}
                  </td>
                ))}
                <td className="psf-column-picker-cell" />
              </tr>
            )
          })}
          {end < rows.length && <SpacerRow height={(rows.length - end) * rowHeight} columnCount={columnCount} />}
          {rows.length === 0 && (
            <tr>
              <td colSpan={columnCount}>
                <div className="empty-hint">{emptyMessage}</div>
              </td>
            </tr>
          )}
        </tbody>
      </table>

      {bottomNotice && <div className="late-notice-anchor">{bottomNotice}</div>}

      {lateNotice.count > 0 && !bottomNotice && (
        <div className="late-notice-anchor">
          <button className="late-notice" onClick={showLatestLatePacket}>
            ↑ {lateNotice.count} late {lateNotice.count === 1 ? 'packet' : 'packets'} inserted above · Show
          </button>
        </div>
      )}
    </div>
  )
}

/** Stands in for the rows that are not drawn, so the scrollbar is right. */
function SpacerRow({ height, columnCount }) {
  return (
    <tr className="virtual-spacer" aria-hidden="true" style={{ height }}>
      <td colSpan={columnCount} />
    </tr>
  )
}

function formatPsfValue(psf, path) {
  const value = path.split('.').reduce((current, key) => current?.[key], psf)
  if (value === undefined || value === null || value === '') return '—'
  if (typeof value === 'object') return stringifyEventJson(value)
  return String(value)
}

function psfKeysFromRows(rows) {
  const keys = new Set()
  rows.forEach((packet) => collectPsfKeys(packet.psf, keys))
  return [...keys].sort()
}

function collectPsfKeys(value, keys, prefix = '') {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return
  Object.entries(value).forEach(([key, child]) => {
    const path = prefix ? `${prefix}.${key}` : key
    if (child && typeof child === 'object' && !Array.isArray(child) && Object.keys(child).length > 0) {
      collectPsfKeys(child, keys, path)
    } else {
      keys.add(path)
    }
  })
 }