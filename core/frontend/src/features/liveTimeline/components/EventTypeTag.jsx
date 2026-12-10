/**
 * Module: EventTypeTag
 * Purpose: Show an event type as its coloured block plus a grey label, the
 *          same colours as the filter chips, so meaning never depends on
 *          colour alone.
 * Owner: Full Stack team
 */
import { formatEventType, getEventTypeColor } from '../lib/eventTypes.js'

/**
 * @param {object} props
 * @param {string} props.eventType The stored event_type value.
 */
export default function EventTypeTag({ eventType }) {
  if (!eventType) return null
  return (
    <span className="lane-tag">
      <EventTypeSwatch eventType={eventType} />
      {formatEventType(eventType)}
    </span>
  )
}

/**
 * The coloured block on its own, for the filter chips.
 * @param {object} props
 * @param {string} props.eventType The stored event_type value.
 */
export function EventTypeSwatch({ eventType }) {
  return <span className="lane-swatch" style={{ background: getEventTypeColor(eventType) }} />
}
