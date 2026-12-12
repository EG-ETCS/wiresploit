/**
 * Module: api
 * Purpose: Live timeline requests, session event queries, and the live SSE
 *          stream on the main Backend.
 * Owner: Full Stack team
 */
import { API_BASE_URL, readJson } from '../../shared/api/http.js'
import { parseEventJson } from '../../shared/lib/eventJson.js'
import { buildPageQuery } from './lib/storedWindow.js'

// Capture start/stop is a session start/stop: see features/session/api.js.

/**
 * Case-insensitive substring search across one session's event fields.
 * @param {string} query Text to look for.
 * @param {string} sessionId Session whose stored events should be searched.
 * @param {AbortSignal} [signal] Cancels an outdated search.
 * @returns {Promise<object[]>} Matching packets.
 */
export async function readMatchingPackets(query, sessionId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/sessions/${encodeURIComponent(sessionId)}/search?q=${encodeURIComponent(query)}`,
    { signal },
  )
  if (!response.ok) await readJson(response, 'search')
  const data = parseEventJson(await response.text())
  return {
    packets: (data.results || []).map(addPacketId),
    truncated: Boolean(data.truncated),
  }
}

/**
 * PSF keys found across every stored event in one session.
 * @param {string} sessionId Session whose events should be inspected.
 * @param {AbortSignal} [signal] Cancels an outdated lookup.
 * @returns {Promise<string[]>} Unique leaf paths relative to `psf`.
 */
export async function readSessionPsfKeys(sessionId, signal) {
  const response = await fetch(
    `${API_BASE_URL}/sessions/${encodeURIComponent(sessionId)}/psf-keys`,
    { signal },
  )
  const data = await readJson(response, 'PSF field lookup')
  return data.keys || []
}

// The node puts a unique psf.event_id on every event; use it as the row id.
// Fallback for events without one: node + nanosecond timestamp.
function addPacketId(packet) {
  const eventId = packet.psf?.event_id
  return { ...packet, id: eventId ? String(eventId) : `${packet.node_id}-${packet.timestamp_ns}` }
}

/**
 * One page of a session's packets from the database, in time order. Works
 * for stored sessions and for the one recording now. No cursor: the first
 * page. after / before: a cursor an earlier page gave as next / previous.
 * isNewestPage: the newest page. Cursors are opaque: pass them back unchanged.
 * @param {string} sessionId
 * @param {{after?: string|null, before?: string|null, isNewestPage?: boolean, size?: number,
 *   eventTypes?: string[]|null, excludeTypes?: string[]|null}} [options]
 *   eventTypes: only these event types (null: all). excludeTypes: none of these.
 * @returns {Promise<{packets: object[], previous: string|null, next: string|null, total: number}>}
 *   total: how many stored packets match.
 */
export async function readSessionPacketPage(sessionId, options = {}) {
  const query = buildPageQuery(options)
  let response
  try {
    response = await fetch(
      `${API_BASE_URL}/sessions/${encodeURIComponent(sessionId)}/events/page${query ? `?${query}` : ''}`,
    )
  } catch {
    throw new Error('Backend unreachable')
  }
  if (!response.ok) {
    const error = new Error(response.status === 404 ? 'This session is no longer in the database' : `HTTP ${response.status}`)
    error.status = response.status
    throw error
  }
  // parseEventJson keeps big integers (e.g. psf.first_edge_time_ns) exact.
  const data = parseEventJson(await response.text())
  return { packets: data.events.map(addPacketId), previous: data.previous, next: data.next, total: data.total }
}

/**
 * The event types a session has in the database, with how many of each.
 * @param {string} sessionId
 * @returns {Promise<{event_type: string, count: number}[]>}
 */
export async function readSessionEventTypes(sessionId) {
  let response
  try {
    response = await fetch(`${API_BASE_URL}/sessions/${encodeURIComponent(sessionId)}/event-types`)
  } catch {
    throw new Error('Backend unreachable')
  }
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return (await response.json()).event_types
}

/**
 * Open the live SSE stream of the live-timeline service. Each frame is unnamed
 * and carries a JSON array: one batch of packets, already in timestamp order.
 * @param {object} handlers
 * @param {(packets: object[]) => void} handlers.onPackets Called once per
 *   frame with all its packets, so the UI updates once per batch.
 * @param {() => void} [handlers.onOpen]
 * @param {(error: Event) => void} [handlers.onError]
 * @param {(error: Error) => void} [handlers.onMalformedFrame] Called when a
 *   frame cannot be parsed, instead of dropping it silently.
 * @returns {EventSource} The open stream; call close() to stop it.
 */
export function startPacketStream({ onPackets, onOpen, onError, onMalformedFrame }) {
  const eventSource = new EventSource(`${API_BASE_URL}/stream`)
  eventSource.onopen = () => onOpen?.()
  eventSource.onmessage = (event) => {
    try {
      // parseEventJson keeps big integers (e.g. psf.first_edge_time_ns) exact.
      const packets = parseEventJson(event.data).map(addPacketId)
      if (packets.length > 0) onPackets(packets)
    } catch (error) {
      if (onMalformedFrame) onMalformedFrame(error)
      else console.warn('Dropped malformed stream frame', error)
    }
  }
  eventSource.onerror = (error) => onError?.(error)
  return eventSource
}
