/**
 * Module: eventTypes
 * Purpose: How each event type is shown in the live timeline: its label and
 *          its colour, the same in the filter chips and the Event column.
 * Owner: Full Stack team
 *
 * The stored value stays as the Node sends it (D-29): only the label shown
 * changes, so "injection" events read "action".
 */
import { LANES, NEUTRAL_MARK_COLOR, SIGNAL_COLOR } from '../../../shared/theme/lanes.js'

const ONBOARD_COLOR = LANES.spi.color

const EVENT_TYPE_DISPLAY = {
  onboard: { label: 'onboard', color: ONBOARD_COLOR },
  network: { label: 'network', color: LANES.network.color },
  injection: { label: 'action', color: SIGNAL_COLOR },
}

/**
 * @param {string} eventType The stored event_type value.
 * @returns {string} The label shown for it; an unknown type as stored.
 */
export function formatEventType(eventType) {
  return EVENT_TYPE_DISPLAY[eventType]?.label ?? String(eventType ?? '')
}

/**
 * @param {string} eventType The stored event_type value.
 * @returns {string} Hex colour: green onboard, blue network, red action,
 *   neutral grey for any other type.
 */
export function getEventTypeColor(eventType) {
  return EVENT_TYPE_DISPLAY[eventType]?.color ?? NEUTRAL_MARK_COLOR
}
