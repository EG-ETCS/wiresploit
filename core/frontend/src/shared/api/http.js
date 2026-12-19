/**
 * Module: http
 * Purpose: Shared HTTP helpers for the main Backend (proxied at /api by
 *          Vite in development and by nginx in the container). Each
 *          feature's api.js builds its requests on top of these.
 * Owner: Full Stack team
 */

export const API_BASE_URL = '/api'

/**
 * Parse a JSON response, turning an HTTP error into an Error.
 * @param {Response} response
 * @param {string} requestName Name used in the error message.
 * @returns {Promise<any>} The parsed JSON body.
 * @throws {Error} When the response status is not 2xx.
 */
export async function readJson(response, requestName) {
  if (!response.ok) throw new Error(`${requestName} failed: ${response.status}`)
  return response.json()
}
