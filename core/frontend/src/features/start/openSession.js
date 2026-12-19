/**
 * Module: openSession
 * Purpose: Plain logic for the open session on the home pages: the text of the
 *          strip, the question New session asks while a session is open, and
 *          closing that session before the setup opens.
 * Owner: Full Stack team
 */

const STATE_LABEL = { configured: 'Ready', running: 'Running' }

/**
 * What the strip on home shows for the open session.
 * @param {{name: string, status: string}|null} current
 * @returns {{name: string, stateLabel: 'Ready'|'Running'}|null}
 */
export function openSessionStrip(current) {
  if (!current) return null
  return { name: current.name, stateLabel: STATE_LABEL[current.status] ?? 'Ready' }
}

/**
 * The question to ask before New session, or null when no session is open.
 * @param {{name: string}|null} current
 * @returns {string|null}
 */
export function newSessionPrompt(current) {
  if (!current) return null
  return `${current.name} is still open. Close it and set up a new session?`
}

/**
 * Close the open session, then refresh. ok means the session is really closed:
 * the refreshed Core state no longer has it. The real closeSession reports a
 * failure through the capture error and does not throw, so a throw is not the
 * only failure.
 * @param {object} args
 * @param {{session_id: string, name?: string}|null} args.current
 * @param {(id: string) => Promise<unknown>} args.closeSession
 * @param {() => Promise<{session: {session_id: string}|null}|null>} args.refresh
 * @param {() => string|null} [args.getCaptureError] The capture error after closing, if any.
 * @returns {Promise<{ok: true}|{ok: false, error: string}>}
 */
export async function closeThenSetup({ current, closeSession, refresh, getCaptureError = () => null }) {
  if (!current) return { ok: true }
  try {
    await closeSession(current.session_id)
    const data = await refresh()
    if (data && !data.session) return { ok: true }
    if (data && data.session.session_id !== current.session_id) return { ok: true }
  } catch (error) {
    return { ok: false, error: String(error?.message || error) }
  }
  return { ok: false, error: getCaptureError() || `Session ${current.name ?? current.session_id} could not be closed.` }
}
