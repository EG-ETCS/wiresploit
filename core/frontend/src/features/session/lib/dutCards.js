/**
 * Module: dutCards
 * Purpose: The text on a DUT card: model and voltage, and how often the DUT
 *          was used. Pure functions, no I/O.
 * Owner: Full Stack team
 */
import { NO_VALUE, parseIsoMs } from './storedSessions.js'

/**
 * @param {Array<{dut_id: string, started_at: string}>} storedSessions
 * @returns {Map<string, {count: number, lastStartedAt: string}>} Sessions per DUT, with the latest start.
 */
export function summarizeDutSessions(storedSessions) {
  const summary = new Map()
  for (const stored of storedSessions ?? []) {
    const current = summary.get(stored.dut_id)
    const startedAt = stored.started_at
    if (!current) {
      summary.set(stored.dut_id, { count: 1, lastStartedAt: startedAt })
      continue
    }
    current.count += 1
    // An unreadable start never replaces a readable one.
    const isLater = parseIsoMs(startedAt) > parseIsoMs(current.lastStartedAt)
    if (isLater || Number.isNaN(parseIsoMs(current.lastStartedAt))) current.lastStartedAt = startedAt
  }
  return summary
}

/** @returns {string} The UTC calendar date as YYYY-MM-DD, or a dash. */
function formatUtcDate(isoText) {
  const ms = parseIsoMs(isoText)
  return Number.isNaN(ms) ? NO_VALUE : new Date(ms).toISOString().slice(0, 10)
}

/**
 * @param {{count: number, lastStartedAt: string}|undefined} summary
 * @returns {string} For example "3 sessions · last 2026-12-17".
 */
export function dutUsageLine(summary) {
  if (!summary) return 'No sessions yet'
  const noun = summary.count === 1 ? 'session' : 'sessions'
  return `${summary.count} ${noun} · last ${formatUtcDate(summary.lastStartedAt)}`
}

/** @returns {string} The DUT's model and voltage, for example "esp32 · 3.3 V". */
export function dutSpecLine(dut) {
  const voltage = Number(dut?.voltage_v)
  const volts = dut?.voltage_v == null || Number.isNaN(voltage) ? NO_VALUE : `${voltage.toFixed(1)} V`
  return `${dut?.model || NO_VALUE} · ${volts}`
}

/** @returns {boolean} True when the list is as long as the limit, so more DUTs may exist. */
export function isListCut(duts, limit) {
  return duts.length >= limit
}
