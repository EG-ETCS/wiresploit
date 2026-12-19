/**
 * Module: topBar
 * Purpose: What the top bar shows for the selected tab, and whether Start
 *          capture is allowed. Pure functions, no I/O, tested without React.
 * Owner: Full Stack team
 */

const NO_NODE = 'No Node is reachable'

/**
 * The top bar follows the selected tab: Live keeps the live bar, a stored
 * session shows its own name, DUT and packet count, read-only.
 * @param {{activeTab: object|null, current: {name: string}|null}} input
 * @returns {{mode: 'live'} | {mode: 'recorded', name: string, dutLabel: string, packetCount: number|null, liveLink: string|null}}
 */
export function topBarModel({ activeTab, current }) {
  if (!activeTab) return { mode: 'live' }
  const hasDut = typeof activeTab.dutName === 'string' && activeTab.dutName
  const hasVoltage = typeof activeTab.dutVoltage === 'number'
  let dutLabel = '—'
  if (hasDut) dutLabel = hasVoltage ? `${activeTab.dutName} · ${activeTab.dutVoltage.toFixed(1)} V` : activeTab.dutName
  return {
    mode: 'recorded',
    name: activeTab.name,
    dutLabel,
    packetCount: activeTab.eventCount ?? null,
    liveLink: current?.name ?? null,
  }
}

/**
 * Start capture needs at least one Node that is not Unreachable.
 * @param {{node_id: string, state: string}[]} nodes
 * @returns {{ok: boolean, title: string}}
 */
export function canStartCapture(nodes) {
  const reachable = (nodes ?? []).some((node) => node.state !== 'unreachable')
  return reachable ? { ok: true, title: '' } : { ok: false, title: NO_NODE }
}
