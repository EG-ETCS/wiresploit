/**
 * Module: TimelineLanes
 * Purpose: Show session events as vertical protocol swimlanes on a shared time ruler.
 * Owner: Full Stack team
 */
import { useEffect, useMemo, useRef } from 'react'
import { useAppContext } from '../../../app/AppContext.jsx'
import { formatClockTime, getTimestampMs } from '../../../shared/lib/format.js'
import { findLaneForName, LANES, NEUTRAL_MARK_COLOR } from '../../../shared/theme/lanes.js'

const LANE_ORDER = Object.keys(LANES)
const PX_PER_SECOND = 90
const MIN_BLOCK_HEIGHT = 22
const MAX_BLOCK_HEIGHT = 140
const PX_PER_DURATION_MS = 6
const BLOCK_GAP = 6
const RULER_WIDTH = 86

/**
 * @param {object} props
 * @param {object[]} props.rows Packets to show in chronological order.
 * @param {string | null} props.selectedPacketId
 * @param {(packetId: string) => void} props.onSelectPacket
 * @param {boolean} props.shouldAutoScroll Keep the newest event visible.
 * @param {string} props.emptyMessage Message shown when there are no events.
 */
export default function TimelineLanes({ rows, selectedPacketId, onSelectPacket, shouldAutoScroll, emptyMessage }) {
  const scrollContainer = useRef(null)
  const { theme } = useAppContext()

  // Lane colours change with the theme, so the layout is rebuilt when it does.
  const layout = useMemo(() => {
    if (rows.length === 0) return { lanes: [], ticks: [], height: 300 }
    const startMs = Math.min(...rows.map(getTimestampMs))
    const packets = rows.map((packet) => {
      const lane = findLaneForName(packet.protocol) || findLaneForName(packet.event_type)
      const laneId = lane?.id || 'other'
      const durationMs = Math.max(0, Number(packet.duration) || 0) / 1_000_000
      const blockHeight = Math.max(MIN_BLOCK_HEIGHT, Math.min(MAX_BLOCK_HEIGHT, durationMs * PX_PER_DURATION_MS))
      return { packet, laneId, laneLabel: lane?.label || 'Other', color: lane?.color || NEUTRAL_MARK_COLOR,
        idealTop: Math.max(0, (getTimestampMs(packet) - startMs) / 1000 * PX_PER_SECOND), blockHeight }
    }).sort((a, b) => getTimestampMs(a.packet) - getTimestampMs(b.packet) ||
      String(a.packet.id).localeCompare(String(b.packet.id)))

    const grouped = new Map(LANE_ORDER.map((id) => [id, {
      id,
      label: LANES[id].label,
      color: LANES[id].color,
      packets: [],
      lastBottom: 0,
    }]))
    let globalTop = 0
    for (const item of packets) {
      if (!grouped.has(item.laneId)) grouped.set(item.laneId, { id: item.laneId, label: item.laneLabel, color: item.color, packets: [], lastBottom: 0 })
      const lane = grouped.get(item.laneId)
      const top = Math.max(item.idealTop, globalTop, lane.lastBottom + (lane.packets.length ? BLOCK_GAP : 0))
      lane.packets.push({ ...item, top })
      lane.lastBottom = top + item.blockHeight
      globalTop = top
    }
    const lanes = [...grouped.values()].sort((a, b) => {
      const ai = LANE_ORDER.indexOf(a.id), bi = LANE_ORDER.indexOf(b.id)
      return (ai < 0 ? LANE_ORDER.length : ai) - (bi < 0 ? LANE_ORDER.length : bi) || a.label.localeCompare(b.label)
    })
    const height = Math.max(300, (Math.max(...rows.map(getTimestampMs)) - startMs) / 1000 * PX_PER_SECOND + PX_PER_SECOND * 2,
      ...lanes.map((lane) => lane.lastBottom + 40))
    const tickStepMs = chooseTickStep()
    const tickStepPx = tickStepMs / 1000 * PX_PER_SECOND
    const ticks = []
    for (let top = 0; top <= height; top += tickStepPx) ticks.push({ top, elapsedMs: Math.round(top / PX_PER_SECOND * 1000) })
    return { lanes, ticks, height, startMs }
  }, [rows, theme.mode])

  useEffect(() => {
    if (shouldAutoScroll && scrollContainer.current) scrollContainer.current.scrollTop = scrollContainer.current.scrollHeight
  }, [layout.height, shouldAutoScroll])

  if (rows.length === 0) return <div className="timeline-lanes-empty">{emptyMessage}</div>

  return (
    <div className="timeline-lanes-scroll" ref={scrollContainer} aria-label="Timeline lanes">
      <div className="timeline-swimlane-head">
        <div className="timeline-swimlane-time-head">Time</div>
        <div className="timeline-swimlane-lane-heads">
          {layout.lanes.map((lane) => <div className="timeline-swimlane-lane-head" key={lane.id} style={{ '--lane-color': lane.color }}>
            {lane.label}<span>{lane.packets.length} pkt</span>
          </div>)}
        </div>
      </div>
      <div className="timeline-swimlane-body" style={{ height: layout.height }}>
        <div className="timeline-swimlane-ruler">
          {layout.ticks.map((tick) => <div className="timeline-swimlane-tick" key={tick.top} style={{ top: tick.top }}>
            <span>{tick.elapsedMs.toLocaleString()} ms</span>
          </div>)}
        </div>
        <div className="timeline-swimlane-grid" style={{ left: RULER_WIDTH }}>
          {layout.ticks.map((tick) => <div className="timeline-swimlane-gridline" key={tick.top} style={{ top: tick.top }} />)}
          <div className="timeline-swimlane-columns">
            {layout.lanes.map((lane) => <div className="timeline-swimlane-column" key={lane.id} style={{ '--lane-color': lane.color }}>
              {lane.packets.map(({ packet, top, blockHeight }) => {
                const selected = String(packet.id) === String(selectedPacketId)
                const durationNs = Number(packet.duration) || 0
                const durationLabel = durationNs < 1_000_000
                  ? `${Math.round(durationNs / 1000)} µs`
                  : `${(durationNs / 1_000_000).toFixed(2)} ms`
                const timeLabel = formatClockTime(packet.timestamp)
                const summary = packet.summary || packet.event_type || packet.protocol || 'Packet event'
                const title = `${packet.protocol || lane.label} · ${timeLabel} · ${durationLabel} · ${summary}`
                return <button type="button" key={packet.id}
                  className={'timeline-swimlane-block' + (blockHeight < 54 ? ' is-thin' : '') + (selected ? ' is-selected' : '') + (packet.malformed ? ' is-error' : '')}
                  style={{ top, height: blockHeight }} title={title} aria-label={title} aria-pressed={selected}
                  onClick={() => onSelectPacket(packet.id)}>
                  {blockHeight >= 54 ? <>
                    <span className="timeline-swimlane-protocol">{packet.protocol || lane.label}</span>
                    <span className="timeline-swimlane-summary">{summary}</span>
                    <span className="timeline-swimlane-time">{timeLabel} · {durationLabel}</span>
                  </> : <>
                    <span className="timeline-swimlane-protocol">{packet.protocol || lane.label}</span>
                    <span className="timeline-swimlane-duration">{durationLabel}</span>
                    <span className="timeline-swimlane-summary">{summary}</span>
                  </>}
                </button>
              })}
            </div>)}
          </div>
        </div>
      </div>
    </div>
  )
}

function chooseTickStep() {
  const candidates = [10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 5000, 10000, 20000, 30000, 60000]
  return candidates.find((ms) => ms / 1000 * PX_PER_SECOND >= 70) || candidates[candidates.length - 1]
}
