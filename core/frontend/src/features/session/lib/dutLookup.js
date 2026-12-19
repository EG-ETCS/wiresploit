/**
 * Module: dutLookup
 * Purpose: Tell a DUT that does not exist from a lookup that failed, so the
 *          DUT details page says "not found" only for the first.
 * Owner: Full Stack team
 */

/**
 * @param {{status?: number}|null|undefined} error What the DUT request threw.
 * @returns {'missing'|'error'} 'missing' for HTTP 404, otherwise 'error'.
 */
export function classifyDutError(error) {
  return error?.status === 404 ? 'missing' : 'error'
}
