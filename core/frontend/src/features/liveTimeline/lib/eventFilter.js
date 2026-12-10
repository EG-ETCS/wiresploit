/**
 * Module: eventFilter
 * Purpose: The event-type filter above the packet table (onboard, network,
 *          injection). The chips offer only the types a session has, and the
 *          filtering itself is done by Elasticsearch (C-18): it is asked to
 *          leave out the types turned off, so the query does not wait for the
 *          chips to load. On the Live tab, packets that arrived after
 *          Elasticsearch answered are checked here with the same rule. Pure
 *          functions, no I/O.
 * Owner: Full Stack team
 */
import { comparePackets } from './packetOrder.js'

// The known event types, in the order their chips are shown. Any other type
// a session has follows, in alphabetical order.
const KNOWN_ORDER = ['onboard', 'network', 'injection']

/**
 * @param {Iterable<string>} names Event types, repeats allowed.
 * @returns {string[]} Each type once: the known ones first, in their order.
 */
export function orderEventTypes(names) {
  const unique = [...new Set(names)].filter(Boolean)
  const rank = (name) => {
    const index = KNOWN_ORDER.indexOf(name)
    return index === -1 ? KNOWN_ORDER.length : index
  }
  return unique.sort((left, right) => rank(left) - rank(right) || (left < right ? -1 : left > right ? 1 : 0))
}

/**
 * The event types to leave out.
 * @param {Iterable<string>} hidden Types turned off.
 * @returns {string[] | null} null when nothing is turned off (no filter);
 *   otherwise the hidden types, sorted (a stable key).
 */
export function excludedEventTypes(hidden) {
  const names = [...new Set(hidden)].filter(Boolean).sort()
  return names.length > 0 ? names : null
}

/** @returns {boolean} Every chip the session has is turned off. */
export function isEveryTypeHidden(available, hidden) {
  return available.length > 0 && available.every((name) => hidden.has(name))
}

/**
 * The Live tab with a filter on: what Elasticsearch returned, then the
 * matching packets that arrived since, in time order, each once. Packets
 * from the stream are added only when the window reaches the newest match;
 * a packet that sorts before the window's first one is left to Elasticsearch.
 * @param {object[]} windowPackets From Elasticsearch, in time order, numbered.
 * @param {object[]} livePackets Every live packet, in time order.
 * @param {string[]} excludeTypes The types turned off.
 * @param {boolean} isAtNewest The window holds the newest page.
 * @returns {object[]} Rows numbered on from the window's first row.
 */
export function mergeLiveMatches(windowPackets, livePackets, excludeTypes, isAtNewest) {
  if (!isAtNewest) return windowPackets
  const hidden = new Set(excludeTypes)
  const held = new Set(windowPackets.map((packet) => String(packet.id)))
  const first = windowPackets[0]
  const extra = livePackets.filter(
    (packet) =>
      !hidden.has(packet.event_type) &&
      !held.has(String(packet.id)) &&
      (!first || comparePackets(packet, first) >= 0),
  )
  if (extra.length === 0) return windowPackets

  const merged = []
  let left = 0
  let right = 0
  while (left < windowPackets.length || right < extra.length) {
    const takeLeft =
      right >= extra.length ||
      (left < windowPackets.length && comparePackets(windowPackets[left], extra[right]) <= 0)
    merged.push(takeLeft ? windowPackets[left++] : extra[right++])
  }
  const startNumber = first?.rowNumber ?? 1
  return merged.map((packet, index) =>
    packet.rowNumber === startNumber + index ? packet : { ...packet, rowNumber: startNumber + index },
  )
}

/**
 * Filtering the packets held in the browser, when Elasticsearch cannot be
 * reached, so the Live tab still filters what it has.
 * @returns {object[]}
 */
export function filterLocally(packets, excludeTypes) {
  const hidden = new Set(excludeTypes)
  return packets.filter((packet) => !hidden.has(packet.event_type))
}

// One object, so a hook's memo sees "no answer" as unchanged.
const NO_ANSWER = Object.freeze({ types: Object.freeze([]), error: null })

/**
 * The stored event types of an answer, if it is for this session. Just after
 * a tab switch the previous session's answer is still held: it is not shown.
 * @param {{sessionId: string | null, types: object[], error: string | null}} answer
 * @param {string | null} sessionId
 * @returns {{types: object[], error: string | null}}
 */
export function pickAnswerForSession(answer, sessionId) {
  if (answer.sessionId !== sessionId) return NO_ANSWER
  return { types: answer.types, error: answer.error }
}
