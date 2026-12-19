/**
 * Module: eventJson
 * Purpose: The wiresploit-event schema (what the node sends, Fluent Bit
 *          forwards and Elasticsearch stores) and exact JSON parse/print
 *          for it. Pure functions, no I/O.
 * Owner: Full Stack team
 *
 * Why not plain JSON.parse: JS numbers are exact only up to 2^53, and PSF
 * fields such as first_edge_time_ns (epoch nanoseconds, ~1.8e18) are bigger.
 * JSON.parse would silently round 1789986306522345678 to ...345700. Those
 * integers are kept as BigInt instead, and printed back digit for digit.
 */

/** Top-level fields of one event, in schema order. */
export const EVENT_FIELDS = [
  'timestamp',
  'node_id',
  'session_id',
  'dut_id',
  'event_type',
  'protocol',
  'duration',
  'length_bytes',
  'payload_hex',
  'psf',
]

const INTEGER_SOURCE = /^-?\d+$/

/**
 * JSON.parse that keeps integers beyond Number.MAX_SAFE_INTEGER exact, as
 * BigInt. Needs reviver `context.source` (Chrome 114+, Firefox 135+,
 * Safari 18.4+); on older browsers it behaves like plain JSON.parse.
 * @param {string} text
 * @returns {any}
 */
export function parseEventJson(text) {
  return JSON.parse(text, (key, value, context) => {
    if (
      typeof value === 'number' &&
      !Number.isSafeInteger(value) &&
      context?.source &&
      INTEGER_SOURCE.test(context.source)
    ) {
      return BigInt(context.source)
    }
    return value
  })
}

/**
 * JSON.stringify that prints BigInt values as bare integers (exact digits).
 * Without JSON.rawJSON support they fall back to a quoted string.
 * @param {any} value
 * @param {number} [indent]
 * @returns {string}
 */
export function stringifyEventJson(value, indent) {
  return JSON.stringify(
    value,
    (key, item) => {
      if (typeof item !== 'bigint') return item
      return typeof JSON.rawJSON === 'function' ? JSON.rawJSON(item.toString()) : item.toString()
    },
    indent,
  )
}

/**
 * The packet as the schema defines it: only the schema fields, in schema
 * order. Drops what the Backend and UI add (timestamp_ns, late, id,
 * rowNumber, isLive).
 * @param {object} packet
 * @returns {object}
 */
export function toSchemaEvent(packet) {
  const schemaEvent = {}
  EVENT_FIELDS.forEach((field) => {
    if (packet[field] !== undefined) schemaEvent[field] = packet[field]
  })
  return schemaEvent
}
