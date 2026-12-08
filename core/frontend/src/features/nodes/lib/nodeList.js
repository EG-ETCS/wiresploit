/**
 * Module: nodeList
 * Purpose: The list side of the Node settings dialog: which Nodes are paired,
 *          how each one's state reads, the list summary, which Node is
 *          selected, and whether a draft differs from the saved settings.
 *          Pure functions, no React and no network.
 * Owner: Full Stack team
 *
 * A UI node is { id, status, role, pairing?, config }. Today no Node carries
 * `pairing`, so every Node counts as paired.
 */

import { NODE_ROLES, NODE_STATUS } from './nodeConfig.js'

/** True unless the Node is marked as not paired. */
export function isPaired(node) {
  return node.pairing !== 'none'
}

/**
 * Split Nodes into paired and not paired. Input order is kept, except that
 * paired Nodes not heard from go after the connected ones.
 */
export function groupNodes(nodes) {
  const paired = nodes.filter(isPaired)
  const heard = paired.filter((n) => n.status !== NODE_STATUS.UNREACHABLE)
  const silent = paired.filter((n) => n.status === NODE_STATUS.UNREACHABLE)
  return { paired: [...heard, ...silent], notPaired: nodes.filter((n) => !isPaired(n)) }
}

/** The state of a Node in words. */
export function stateLabel(node) {
  if (node.status === NODE_STATUS.RUNNING) return 'Recording'
  if (node.status === NODE_STATUS.READY) return 'Ready for session'
  if (node.status === NODE_STATUS.UNREACHABLE) return 'Not heard from'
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

/** One line over the list, for example "3 paired, 1 not heard from". */
export function listSummary(nodes) {
  if (nodes.length === 0) return 'No Nodes'
  const { paired, notPaired } = groupNodes(nodes)
  const silent = paired.filter((n) => n.status === NODE_STATUS.UNREACHABLE).length
  const parts = [`${paired.length} paired`]
  if (silent > 0) parts.push(`${silent} not heard from`)
  if (notPaired.length > 0) parts.push(`${notPaired.length} not paired`)
  return parts.join(', ')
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
