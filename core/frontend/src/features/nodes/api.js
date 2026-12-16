/** Requests for the Core's node configuration API. */
import { API_BASE_URL } from '../../shared/api/http.js'

async function request(path, options) {
  let response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, options)
  } catch {
    throw new Error('Cannot reach the Core backend.')
  }

  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = typeof body?.detail === 'string' ? body.detail
      : Array.isArray(body?.detail) ? body.detail.map((item) => {
        const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : ''
        const message = String(item.msg || '').replace(/^Value error, /, '')
        return field && field !== 'body' ? `${field}: ${message}` : message
      }).join('; ')
        : `Request failed (HTTP ${response.status})`
    throw Object.assign(new Error(detail), { status: response.status })
  }
  return body
}

export async function readNodes() {
  const result = await request('/nodes')
  return result.nodes ?? []
}

export async function rescanNodes() {
  const result = await request('/nodes/rescan', { method: 'POST' })
  return result.nodes ?? []
}

export function writeNodeConfig(nodeId, config) {
  return request(`/nodes/${encodeURIComponent(nodeId)}/config`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(config),
  })
}

export function writeNodeRoles(updates) {
  return request('/nodes/roles', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ nodes: updates }),
  })
}

export async function readUnpairedNodes() {
  const result = await request('/nodes/unpaired')
  return result.nodes ?? []
}

/** Pair a Node with the code from its sticker. Throws an Error with `status` on failure. */
export function pairNode(nodeId, code) {
  return request(`/nodes/${encodeURIComponent(nodeId)}/pair`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
  })
}

/** Make the Node's LED show its colour for 5 s. */
export function identifyNode(nodeId) {
  return request(`/nodes/${encodeURIComponent(nodeId)}/identify`, { method: 'POST' })
}

/** Forget a paired Node. Resolves with { node_reached }. */
export function forgetNode(nodeId) {
  return request(`/nodes/${encodeURIComponent(nodeId)}/pairing`, { method: 'DELETE' })
}
