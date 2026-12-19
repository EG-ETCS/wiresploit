/**
 * Module: api
 * Purpose: Requests for the Session and DUT endpoints on the main Backend.
 *          Errors carry the Backend's own explanation (field problems, which
 *          node refused and why) instead of only an HTTP status.
 * Owner: Full Stack team
 */
import { API_BASE_URL } from '../../shared/api/http.js'

/**
 * Turn a FastAPI error body into one readable message.
 * @param {any} body Parsed JSON error body, or null.
 * @param {number} status HTTP status.
 * @returns {string}
 */
export function describeApiError(body, status) {
  const detail = body?.detail
  let message
  if (typeof detail === 'string') message = detail
  else if (Array.isArray(detail)) {
    // 422 from validation: [{loc: ['body', 'voltage_v'], msg: 'Value error, ...'}]
    message = detail
      .map((item) => {
        const field = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : ''
        const text = String(item.msg || '').replace(/^Value error, /, '')
        return field && field !== 'body' ? `${field}: ${text}` : text
      })
      .join('; ')
  } else message = `Request failed (HTTP ${status})`

  // 502: one line per node that refused or did not answer.
  const failedNodes = Array.isArray(body?.nodes) ? body.nodes.filter((node) => !node.ok) : []
  if (failedNodes.length > 0) {
    message += ' ' + failedNodes.map((node) => `${node.node_id}: ${node.error}`).join('; ')
  }
  return message
}

async function request(method, path, body) {
  let response
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Error('Backend unreachable')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const error = new Error(describeApiError(data, response.status))
    error.status = response.status
    throw error
  }
  return data
}

/**
 * Saved DUTs, newest first. A saved DUT cannot be edited.
 * @param {number} [limit] The most to fetch; every DUT stays stored.
 * @returns {Promise<object[]>}
 */
export const listDuts = (limit) =>
  request('GET', limit ? `/duts?limit=${encodeURIComponent(limit)}` : '/duts')

/**
 * One saved DUT by its ID. Rejects with error.status 404 if there is none.
 * @param {string} dutId
 * @returns {Promise<object>}
 */
export const readDut = (dutId) => request('GET', `/duts/${encodeURIComponent(dutId)}`)

/** @param {{name: string, model: string|null, voltage_v: number, notes: string|null}} dut */
export const createDut = (dut) => request('POST', '/duts', dut)

/**
 * @returns {Promise<{session: object|null,
 *   nodes: {node_id: string, state: 'online'|'ready'|'recording'|'unreachable'|'error', session_id: string|null, error: string|null}[]}>}
 */
export const readCurrentSession = () => request('GET', '/sessions/current')

/**
 * Save the session and send it (with its DUT) to every configured node.
 * @param {{name: string, analyst: string, dut_id: string}} session
 * @returns {Promise<{session: object, nodes: {node_id: string, ok: boolean, error: string|null}[]}>}
 */
export const createSession = (session) => request('POST', '/sessions', session)

/** Start every configured node (nodes not ready for this session get its info first). */
export const startSession = (sessionId) =>
  request('POST', `/sessions/${encodeURIComponent(sessionId)}/start`)

/** Stop Capture but leave the Node session open in Ready. */
export const stopSession = (sessionId) =>
  request('POST', `/sessions/${encodeURIComponent(sessionId)}/capture/stop`)

/** Stop Capture and close the Node session, returning it to Online. */
export const closeSession = (sessionId) =>
  request('POST', `/sessions/${encodeURIComponent(sessionId)}/close`)

// --- Stored sessions (the Sessions page) ---------------------------------

/**
 * Completed sessions in the database (stopped, packets counted), newest
 * first, each with its DUT (null if the DUT record is gone).
 * @returns {Promise<object[]>}
 */
export const listStoredSessions = () => request('GET', '/sessions')

/**
 * The Nodes and buses that recorded a session, and its bus errors, worked
 * out from its packets.
 * @returns {Promise<{session_id: string, bus_errors: number,
 *   capture_nodes: {node_id: string, buses: {bus_name: string, protocols: string[]}[]}[]}>}
 */
export const readSessionSummary = (sessionId) =>
  request('GET', `/sessions/${encodeURIComponent(sessionId)}/summary`)

/**
 * Delete a completed session and all its packets from the database, for
 * good. Its DUT is kept. 409 while it is recording, set up or being counted.
 * @returns {Promise<{session_id: string, deleted_events: number}>}
 */
export const deleteSession = (sessionId) =>
  request('DELETE', `/sessions/${encodeURIComponent(sessionId)}`)

/**
 * The folder on Core where each finished session is written.
 * @returns {Promise<{folder: string}>}
 */
export const readExportFolder = () => request('GET', '/sessions/export-folder')

/**
 * Address of the zip Core builds from one stored session.
 * @param {string} sessionId
 * @returns {string}
 */
export const sessionExportUrl = (sessionId) => `${API_BASE_URL}/sessions/${encodeURIComponent(sessionId)}/export`
