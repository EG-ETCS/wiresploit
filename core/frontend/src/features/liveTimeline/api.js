/**
 * Module: api
 * Purpose: Live timeline requests, session event queries, and the live SSE
 *          stream on the main Backend.
 * Owner: Full Stack team
 */
import { API_BASE_URL, readJson } from '../../shared/api/http.js'
import { parseEventJson } from '../../shared/lib/eventJson.js'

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
 * The packets of a session stored in Elasticsearch so far, in time order and
 * in the same form as the stream. Used after a page reload, so the table
 * shows the whole session again and not only what arrives from now on.
 * @param {string} sessionId
 * @returns {Promise<{packets: object[], truncated: boolean}>} truncated: the
 *   session has more packets than the Backend returns (the first ones only).
 */
export async function readSessionPackets(sessionId) {
  let response
  try {
    response = await fetch(`${API_BASE_URL}/sessions/${encodeURIComponent(sessionId)}/events`)
  } catch {
    throw new Error('Backend unreachable')
  }
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  // parseEventJson keeps big integers (e.g. psf.first_edge_time_ns) exact.
  const data = parseEventJson(await response.text())
  return { packets: data.events.map(addPacketId), truncated: Boolean(data.truncated) }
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
