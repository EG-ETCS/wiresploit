/**
 * Module: api
 * Purpose: Requests for the analysis engines (findings and context
 *          analysis) on the main Backend.
 * Owner: Full Stack team
 */
import { API_BASE_URL, readJson } from '../../shared/api/http.js'

const DEFAULT_CONTEXT_EVENT_LIMIT = 10000

/**
 * Run the scan engine over the stored events.
 * @returns {Promise<{findings: object[], packets_scanned: number, rules_loaded: number}>}
 */
export async function readFindings() {
  const response = await fetch(`${API_BASE_URL}/findings`)
  return readJson(response, 'findings')
}

/**
 * Run the Context Analysis engine: ordered events plus the correlated
 * activities each one belongs to.
 * @param {number} [limit] Maximum events to analyse.
 * @returns {Promise<{events: object[], activities: object[], endpoints: string[],
 *   protocols: string[], stats: object, error?: string}>}
 */
export async function readContextAnalysis(limit = DEFAULT_CONTEXT_EVENT_LIMIT) {
  const response = await fetch(`${API_BASE_URL}/context-analysis?limit=${limit}`)
  return readJson(response, 'context analysis')
}
