/**
 * Module: pairingCode
 * Purpose: The pairing code printed on a Node's sticker: how a typed code is
 *          cleaned up and checked, and what each Core answer to a pair
 *          request says. Pure functions, no React and no network.
 * Owner: Full Stack team
 */

const CODE_PATTERN = /^[A-Z2-7]{10}$/

/**
 * The code as `XXXXX-XXXXX` in upper case, or '' when the text is not a
 * complete code. Spaces and the dash are ignored, so a code typed in lower
 * case or without the dash still counts.
 * @param {string} text
 * @returns {string}
 */
export function normalizeCode(text) {
  const compact = String(text ?? '').replace(/[\s-]/g, '').toUpperCase()
  if (!CODE_PATTERN.test(compact)) return ''
  return `${compact.slice(0, 5)}-${compact.slice(5)}`
}

/** True when the text is a complete pairing code. */
export function isCompleteCode(text) {
  return normalizeCode(text) !== ''
}

const PAIR_ERRORS = {
  403: 'That code does not match this Node.',
  409: 'This Node is paired with another Core. Reset it on the Node first.',
  404: 'This Node is no longer announcing. Check it is on and on this network.',
  502: 'Could not reach this Node. Check it is on and try again.',
}

/** What to tell the analyst when Core answers a pair request with this HTTP status. */
export function pairErrorText(status) {
  return PAIR_ERRORS[status] ?? 'Pairing failed. Try again.'
}

/** What to tell the analyst when Core answers an identify request with this HTTP status. */
export function identifyErrorText(status) {
  if (status === 404 || status === 502) return pairErrorText(status)
  return 'Could not identify this Node. Try again.'
}
