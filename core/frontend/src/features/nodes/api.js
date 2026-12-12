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
    throw new Error(detail)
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
