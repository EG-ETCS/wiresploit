/**
 * Module: storedSessions
 * Purpose: What the Open session dialog shows about a stored session: when
 *          it was recorded, how long it ran, its capture Nodes, and the
 *          totals under the list. Pure functions, no I/O.
 * Owner: Full Stack team
 */
import { formatDateTime, formatSessionClock } from '../../../shared/lib/format.js'

/** Shown for a value Core does not have yet. */
export const NO_VALUE = '—'

/**
 * Read an ISO time from the Backend. Sessions keep nanoseconds
 * ("…:23.123456789Z"); a Date takes milliseconds, so the extra digits are
 * dropped first rather than left to each browser.
 * @param {string | null | undefined} text
 * @returns {number} Epoch milliseconds, or NaN.
 */
export function parseIsoMs(text) {
  if (typeof text !== 'string' || !text) return Number.NaN
  return Date.parse(text.replace(/(\.\d{3})\d+/, '$1'))
}

/** @returns {string} Local "YYYY-MM-DD HH:MM:SS" when the session started, or a dash. */
export function formatRecorded(session) {
  const startMs = parseIsoMs(session?.started_at)
  return Number.isNaN(startMs) ? NO_VALUE : formatDateTime(new Date(startMs))
}

/** @returns {string} How long the session recorded, as HH:MM:SS, or a dash. */
export function formatDuration(session) {
  const startMs = parseIsoMs(session?.started_at)
  const endMs = parseIsoMs(session?.ended_at)
  if (Number.isNaN(startMs) || Number.isNaN(endMs) || endMs < startMs) return NO_VALUE
  return formatSessionClock(endMs - startMs)
}

/** @returns {string} A packet count such as "2,034", or a dash. */
export function formatCount(count) {
  return Number.isInteger(count) && count >= 0 ? count.toLocaleString() : NO_VALUE
}

/**
 * The footer under the list.
 * @param {object[]} sessions
 * @returns {string} e.g. "3 sessions on this Core · 1,204 packets"
 */
export function describeTotals(sessions) {
  const packets = sessions.reduce(
    (sum, session) => sum + (Number.isInteger(session.event_count) ? session.event_count : 0),
    0,
  )
  const noun = sessions.length === 1 ? 'session' : 'sessions'
  const packetNoun = packets === 1 ? 'packet' : 'packets'
  return `${sessions.length.toLocaleString()} ${noun} on this Core · ${packets.toLocaleString()} ${packetNoun}`
}

/**
 * One capture Node's buses, for the detail panel.
 * @param {{bus_name: string, protocols: string[]}[]} buses
 * @returns {string} e.g. "uart0 · UART, spi1 · SPI"
 */
export function describeBuses(buses) {
  return buses
    .map((bus) => {
      const name = bus.bus_name || 'no bus name'
      return bus.protocols.length > 0 ? `${name} · ${bus.protocols.join('/')}` : name
    })
    .join(', ')
}
