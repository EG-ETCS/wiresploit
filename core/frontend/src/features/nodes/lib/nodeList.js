/**
 * Module: nodeList
 * Purpose: The list side of the Node settings dialog: which Nodes are paired,
 *          how each one's state reads, the list summary, which Node is
 *          selected, and whether a draft differs from the saved settings.
 *          Pure functions, no React and no network.
 * Owner: Full Stack team
 *
 * A UI node is { id, status, role, pairing?, ledColor?, config }. A Node from
 * the list of paired Nodes has pairing 'paired'; one that only announces itself
 * has 'none'.
 */

import { NODE_COLORS, NODE_ROLES, NODE_STATUS, createDefaultConfig } from './nodeConfig.js'
import { fromApiCapture } from './captureConfig.js'

/** The Node LED palette: colour name (as Core sends it) to hex value. White is never assigned. */
export const LED_HEX = {
  red: '#FF2A2A',
  green: '#22E05A',
  blue: '#2F6BFF',
  yellow: '#FFD21F',
  cyan: '#1FE0E0',
  magenta: '#FF2FD0',
  orange: '#FF7A1A',
  purple: '#9B4DFF',
}

/** The hex value for a palette colour name, or null for no or an unknown colour. */
export function ledHex(name) {
  return Object.hasOwn(LED_HEX, name ?? '') ? LED_HEX[name] : null
}

/**
 * The name to show for a paired Node: the name saved by the analyst, else the
 * name Core reports for it, else its node_id.
 * @param {{node_id: string, name?: string | null, config?: {name?: string}}} entry A GET /nodes entry.
 * @param {{node_name?: string}} [setup] The entry's saved setup.
 */
export function displayName(entry, setup = {}) {
  return setup?.node_name || entry.config?.name || entry.name || entry.node_id
}

/**
 * A UI node for one entry of GET /nodes/unpaired: { node_id, name, address }.
 * It has no role, settings or capabilities until it is paired.
 */
export function unpairedNode(entry) {
  const id = entry.node_id
  const config = createDefaultConfig({ id, color: NODE_COLORS[0] })
  config.name = entry.name || id
  return {
    id,
    port: entry.address || '—',
    address: entry.address,
    link: '',
    firmware: 'unknown',
    role: NODE_ROLES.NONE,
    status: NODE_STATUS.ONLINE,
    pairing: 'none',
    ledColor: null,
    capabilities: null,
    config,
  }
}

/** True unless the Node is marked as not paired. */
export function isPaired(node) {
  return node.pairing !== 'none'
}

/**
 * Split Nodes into paired and not paired. Input order is kept, except that
 * paired Nodes that are unreachable go after the connected ones.
 */
export function groupNodes(nodes) {
  const paired = nodes.filter(isPaired)
  const heard = paired.filter((n) => n.status !== NODE_STATUS.UNREACHABLE)
  const silent = paired.filter((n) => n.status === NODE_STATUS.UNREACHABLE)
  return { paired: [...heard, ...silent], notPaired: nodes.filter((n) => !isPaired(n)) }
}

/** The state of a Node in words. */
export function stateLabel(node) {
  if (!isPaired(node)) return 'Not paired'
  if (node.status === NODE_STATUS.RUNNING) return 'Recording'
  if (node.status === NODE_STATUS.READY) return 'Ready for session'
  if (node.status === NODE_STATUS.UNREACHABLE) return 'Unreachable'
  if (node.role === NODE_ROLES.NONE) return 'No role yet'
  return 'Online'
}

/** The state light color: 'run', 'ok', 'warn' or 'err'. */
export function stateTone(node) {
  if (node.status === NODE_STATUS.RUNNING) return 'run'
  if (node.status === NODE_STATUS.UNREACHABLE) return 'err'
  if (node.status === NODE_STATUS.READY) return 'ok'
  return node.role === NODE_ROLES.NONE ? 'warn' : 'ok'
}

/** One line over the list, for example "3 paired, 1 unreachable". */
export function listSummary(nodes) {
  if (nodes.length === 0) return 'No Nodes'
  const { paired, notPaired } = groupNodes(nodes)
  const silent = paired.filter((n) => n.status === NODE_STATUS.UNREACHABLE).length
  const parts = [`${paired.length} paired`]
  if (silent > 0) parts.push(`${silent} unreachable`)
  if (notPaired.length > 0) parts.push(`${notPaired.length} not paired`)
  return parts.join(', ')
}

/**
 * The colour of a Node everywhere it is shown: its LED colour when it has one,
 * otherwise its configured colour.
 * @param {{ledColor?: string | null, config: {color?: string}}} node
 * @returns {string}
 */
export function nodeColor(node) {
  return ledHex(node.ledColor) ?? node.config.color
}

/**
 * The time since a Node last reported, in words: "2 s ago", "4 min ago" or
 * "3 h ago". A time in the future (clock skew) reads "just now"; a missing or
 * unreadable time reads "—".
 * @param {string | null} lastSeenIso An ISO time, for example "2026-12-19T01:00:05+00:00".
 * @param {number} nowMs The current time in milliseconds since the epoch.
 * @returns {string}
 */
export function formatLastReport(lastSeenIso, nowMs) {
  const seen = lastSeenIso ? Date.parse(lastSeenIso) : NaN
  if (Number.isNaN(seen)) return '—'
  const diff = nowMs - seen
  if (diff < 0) return 'just now'
  const seconds = Math.floor(diff / 1000)
  if (seconds < 60) return `${seconds} s ago`
  const minutes = Math.floor(diff / 60000)
  if (minutes < 60) return `${minutes} min ago`
  return `${Math.floor(diff / 3600000)} h ago`
}

/**
 * The name of the open session when the Node takes part in it, else "—".
 * @param {{id: string}} node
 * @param {{node_id: string, session_id: string | null}[]} sessionNodes
 * @param {{session_id: string, name: string} | null} current The open session.
 * @returns {string}
 */
export function sessionNameFor(node, sessionNodes, current) {
  const entry = sessionNodes.find((e) => e.node_id === node.id)
  if (current && entry?.session_id != null && entry.session_id === current.session_id) return current.name
  return '—'
}

/** Keep the selection if that Node is still listed, else the first one. */
export function pickSelected(nodes, selectedId) {
  if (nodes.some((n) => n.id === selectedId)) return selectedId
  const { paired, notPaired } = groupNodes(nodes)
  return (paired[0] ?? notPaired[0])?.id ?? null
}

/** True when the draft's role or config differs from the saved one. */
export function isDirty(saved, draft) {
  const pick = (v) => JSON.stringify({ role: v.role, config: v.config })
  return pick(saved) !== pick(draft)
}

/** A fresh, editable copy of a Node's saved role and config. */
export function draftOf(node) {
  return structuredClone({ role: node.role, config: node.config })
}

/** The first settings error (validateConfig), else the first capture problem, else null. */
export function firstProblem(errors, problems) {
  return Object.values(errors)[0] ?? problems[0] ?? null
}

/**
 * The note in the dialog footer, most important first.
 * @param {{name: string, isPaired: boolean, saveError?: string | null,
 *   problem?: string | null, isLocked: boolean, isDirty: boolean}} state
 */
export function footerNote({ name, isPaired: paired, saveError, problem, isLocked, isDirty: dirty }) {
  if (!paired) return 'Settings unlock once it is paired.'
  if (saveError) return saveError
  if (problem) return problem
  if (isLocked) return 'Stop the session to change node settings'
  if (dirty) return `Unsaved changes on ${name}`
  return 'Saved in Core. The Node gets it when a session starts.'
}

/**
 * The drafts after a successful save of one Node. The draft becomes a copy of
 * the saved Node only if it is still the object that was sent; edits made while
 * the save was in flight are kept, and then show as unsaved.
 */
export function draftsAfterSave(drafts, nodeId, sent, saved) {
  if (drafts[nodeId] !== sent) return drafts
  return { ...drafts, [nodeId]: draftOf(saved) }
}

/**
 * Ids of Nodes whose draft has unsaved changes. A Node still in the list is
 * dirty when its draft differs from the Node and from what Save last stored
 * (a list poll can lag a save by a few seconds). A draft whose Node has left
 * the list is compared with `lastSaved` alone, which the dialog fills with the
 * Node's values when the draft is created; with no entry it counts as clean.
 * Not paired Nodes cannot be edited and are never dirty.
 * @param {object[]} nodes UI nodes now in the list.
 * @param {Record<string, {role: string, config: object}>} drafts
 * @param {Record<string, {role: string, config: object}>} lastSaved
 * @returns {string[]}
 */
export function dirtyNodeIds(nodes, drafts, lastSaved) {
  return Object.keys(drafts).filter((id) => {
    const draft = drafts[id]
    const node = nodes.find((entry) => entry.id === id)
    const saved = lastSaved[id]
    if (!node) return Boolean(saved) && isDirty(saved, draft)
    return isPaired(node) && isDirty(node, draft) && (!saved || isDirty(saved, draft))
  })
}

/** A UI node for one entry of GET /nodes (a paired Node). */
export function toUiNode(node, index) {
  const id = node.node_id
  const color = node.config?.color || NODE_COLORS[index % NODE_COLORS.length]
  const defaults = createDefaultConfig({ id, color })
  const apiConfig = node.config ?? {}
  const setup = apiConfig.setup ?? {}
  const state = node.connection !== 'online' || node.state === 'error'
    ? NODE_STATUS.UNREACHABLE
    : node.state === 'recording' ? NODE_STATUS.RUNNING
      : node.state === 'ready' ? NODE_STATUS.READY : NODE_STATUS.ONLINE

  return {
    id,
    port: node.port || node.address || '—',
    address: node.address,
    link: node.link || '',
    firmware: node.firmware || 'unknown',
    task: node.task || undefined,
    role: node.role || NODE_ROLES.NONE,
    status: state,
    pairing: 'paired',
    ledColor: node.led_color ?? null,
    lastSeen: node.last_seen ?? null,
    capabilities: node.capabilities ?? null,
    statusNote: node.connection_note || node.state === 'error' ? (node.connection_note || 'Node reported an error') : undefined,
    config: {
      ...defaults,
      name: displayName(node, setup),
      description: apiConfig.description ?? defaults.description,
      color,
      maxCaptureMb: setup.max_capture_size_bytes != null
        ? setup.max_capture_size_bytes / (1024 * 1024) : defaults.maxCaptureMb,
      dmaBufferKb: setup.dma_buffer_size_bytes != null
        ? setup.dma_buffer_size_bytes / 1024 : defaults.dmaBufferKb,
      dmaPeriods: setup.dma_periods ?? defaults.dmaPeriods,
      capture: fromApiCapture(apiConfig.capture),
    },
  }
}
