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
 * Close the open session, then refresh. The setup may open only on ok.
 * @param {{current: {session_id: string}, closeSession: (id: string) => Promise<unknown>, refresh: () => Promise<unknown>}} args
 * @returns {Promise<{ok: true}|{ok: false, error: string}>}
 */
export async function closeThenSetup({ current, closeSession, refresh }) {
  try {
    await closeSession(current.session_id)
    await refresh()
    return { ok: true }
  } catch (error) {
    return { ok: false, error: String(error?.message || error) }
  }
}
