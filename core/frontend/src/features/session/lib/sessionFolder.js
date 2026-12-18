/**
 * Module: sessionFolder
 * Purpose: Names for the files a saved session is written to. Pure functions.
 * Owner: Full Stack team
 */

/**
 * A name that is safe as a folder name on Windows, macOS and Linux.
 * @param {string} text
 * @returns {string}
 */
export function toSafeName(text) {
  const cleaned = String(text ?? '')
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/[. ]+$/, '')
  return cleaned.slice(0, 60) || 'session'
}

/**
 * The folder one session is saved in: its name, then its ID so that two
 * sessions with the same name never share a folder.
 * @param {{name?: string, session_id: string}} session
 * @returns {string}
 */
export function sessionFolderName(session) {
  return `${toSafeName(session.name)}_${toSafeName(session.session_id)}`
}
