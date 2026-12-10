/**
 * Module: PacketTable
 * Purpose: The scrolling packet table of the Live timeline.
 * Owner: Full Stack team
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import LaneTag from '../../../shared/components/LaneTag.jsx'
import { stringifyEventJson } from '../../../shared/lib/eventJson.js'
import { buildPsfPreview, formatClockTime } from '../../../shared/lib/format.js'
import PsfColumnPicker from './PsfColumnPicker.jsx'

const BASE_COLUMNS = ['No.', 'Timestamp', 'Node', 'Event', 'Protocol', 'Duration', 'Length', 'PSF']
// Within this distance of the bottom, the table counts as "following" the feed.
const FOLLOW_THRESHOLD_PX = 40
// How long the "late packet inserted" notice stays if not clicked.
const LATE_NOTICE_TIMEOUT_MS = 10000

/**
 * @param {object} props
 * @param {object[]} props.rows Packets to show, in display order.
 * @param {string | null} props.selectedPacketId
 * @param {(packetId: string) => void} props.onSelectPacket
 * @param {boolean} props.shouldAutoScroll Keep the newest row in view.
 * @param {string} props.emptyMessage Shown when there are no rows.
 * @param {string | null} props.sessionId Session whose PSF keys are available.
 * @param {string[]} props.selectedPsfColumns Selected PSF field paths.
 * @param {(columns: string[]) => void} props.onSelectedPsfColumnsChange
 */
export default function PacketTable({
  rows,
  selectedPacketId,
  onSelectPacket,
  shouldAutoScroll,
  emptyMessage,
  sessionId,
  selectedPsfColumns,
  onSelectedPsfColumnsChange,
}) {
  const scrollContainer = useRef(null)
  // True while the analyst is at the bottom. Scrolling up stops auto-scroll,
  // so looking at an older (or late) row is not interrupted by new arrivals.
  const isFollowingFeed = useRef(true)
  // Late packets already counted, so each one is announced only once.
  const announcedLateIds = useRef(new Set())
  const [lateNotice, setLateNotice] = useState({ count: 0, lastLateId: null })
  const fallbackPsfKeys = useMemo(() => psfKeysFromRows(rows), [rows])

  const handleScroll = () => {
    const element = scrollContainer.current
    if (!element) return
    const distanceFromBottomPx = element.scrollHeight - element.scrollTop - element.clientHeight
    isFollowingFeed.current = distanceFromBottomPx < FOLLOW_THRESHOLD_PX
  }

  useEffect(() => {
    if (shouldAutoScroll && isFollowingFeed.current && scrollContainer.current) {
      scrollContainer.current.scrollTop = scrollContainer.current.scrollHeight
    }
  }, [rows.length, shouldAutoScroll])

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

  const showLatestLatePacket = () => {
    const packetId = lateNotice.lastLateId
    setLateNotice({ count: 0, lastLateId: null })
    if (packetId == null || !scrollContainer.current) return
    const row = scrollContainer.current.querySelector(`[data-packet-id="${CSS.escape(String(packetId))}"]`)
    // Stop following first, so the next arrival does not scroll away from it.
    isFollowingFeed.current = false
    row?.scrollIntoView({ block: 'center' })
    onSelectPacket(packetId)
  }

  return (
    <div className="packet-table-wrap" ref={scrollContainer} onScroll={handleScroll}>
      <table className="data-table is-mono packet-table">
        <thead>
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
                  onClick={() => onSelectedPsfColumnsChange(selectedPsfColumns.filter((item) => item !== path))}
                >
                  ×
                </button>
              </th>
            ))}
            <th className="psf-column-picker-cell">
              <PsfColumnPicker
                sessionId={sessionId}
                selectedColumns={selectedPsfColumns}
                fallbackKeys={fallbackPsfKeys}
                onSelectedColumnsChange={onSelectedPsfColumnsChange}
              />
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((packet) => {
            const isSelected = String(packet.id) === String(selectedPacketId)
            const rowClass =
              'is-clickable' +
              (isSelected ? ' is-selected' : '') +
              (packet.isLive ? ' is-new' : '') +
              (packet.late ? ' is-late' : '')
            return (
              <tr
                key={packet.id}
                data-packet-id={String(packet.id)}
                className={rowClass}
                onClick={() => onSelectPacket(packet.id)}
              >
                <td className="faint" title={String(packet.id)}>
                  {packet.rowNumber ?? packet.id}
                </td>
                <td>{formatClockTime(packet.timestamp)}</td>
                <td>{packet.node_id ?? ''}</td>
                <td>
                  {packet.malformed && (
                    <span className="malformed-flag" title="payload_hex missing or invalid">
                      !
                    </span>
                  )}
                  {packet.event_type}
                </td>
                <td>
                  <LaneTag name={packet.protocol} />
                </td>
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
          {rows.length === 0 && (
            <tr>
              <td colSpan={BASE_COLUMNS.length + selectedPsfColumns.length + 1}>
                <div className="empty-hint">{emptyMessage}</div>
              </td>
            </tr>
          )}
        </tbody>
      </table>

      {lateNotice.count > 0 && (
        <div className="late-notice-anchor">
          <button className="late-notice" onClick={showLatestLatePacket}>
            ↑ {lateNotice.count} late {lateNotice.count === 1 ? 'packet' : 'packets'} inserted above · Show
          </button>
        </div>
      )}
    </div>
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
