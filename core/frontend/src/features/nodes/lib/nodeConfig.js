/**
 * Module: nodeConfig
 * Purpose: Defaults, limits and validation for one node's configuration.
 *          Pure functions, no React and no network.
 * Owner: Full Stack team
 */
import { defaultCapture } from './captureConfig.js'

export const NODE_ROLES = { NONE: 'none', CAPTURE: 'capture', SNAPSHOT: 'snapshot' }

export const NODE_STATUS = { ONLINE: 'online', READY: 'ready', RUNNING: 'running', UNREACHABLE: 'unreachable' }

/** Colours a node can be given (data colours, not brand colours). */
export const NODE_COLORS = ['#c4a1ff', '#fbbf24', '#f472b6', '#22d3ee', '#4ade80', '#fb923c', '#60a5fa', '#a3e635']

export const DESCRIPTION_MAX_CHARS = 80

/**
 * Allowed ranges for the numeric settings. These are working defaults for the
 * form; replace them with the real limits of the node firmware.
 */
export const LIMITS = {
  maxCaptureMb: { min: 1, max: 4096, unit: 'MB' },
  dmaBufferKb: { min: 4, max: 8192, unit: 'KB' },
  dmaPeriods: { min: 2, max: 64, unit: '' },
}

/** @returns {object} The configuration a node starts with. */
export function createDefaultConfig(node) {
  return {
    name: node.id,
    description: '',
    color: node.color,
    maxCaptureMb: 256,
    dmaBufferKb: 512,
    dmaPeriods: 4,
    capture: defaultCapture(),
  }
}

function checkRange(value, limit, label, errors, key) {
  if (!Number.isInteger(value)) errors[key] = `${label} must be a whole number.`
  else if (value < limit.min || value > limit.max) errors[key] = `${label} must be ${limit.min} to ${limit.max} ${limit.unit}`.trim() + '.'
}

/**
 * @param {object} config Node configuration.
 * @returns {Record<string, string>} Error message per field; empty when valid.
 */
export function validateConfig(config) {
  const errors = {}
  if (!config.name.trim()) errors.name = 'Node name is required.'
  if (config.description.length > DESCRIPTION_MAX_CHARS) errors.description = `Keep it under ${DESCRIPTION_MAX_CHARS} characters.`
  checkRange(config.maxCaptureMb, LIMITS.maxCaptureMb, 'Max capture size', errors, 'maxCaptureMb')
  checkRange(config.dmaBufferKb, LIMITS.dmaBufferKb, 'DMA buffer size', errors, 'dmaBufferKb')
  checkRange(config.dmaPeriods, LIMITS.dmaPeriods, 'DMA periods', errors, 'dmaPeriods')
  if (!errors.dmaBufferKb && !errors.dmaPeriods && config.dmaBufferKb % config.dmaPeriods !== 0) {
    errors.dmaPeriods = 'DMA buffer size must divide evenly by the number of periods.'
  }
  return errors
}

/** @returns {number | null} Size of one DMA period in KB, or null while the inputs are not valid. */
export function getDmaPeriodKb(config) {
  const { dmaBufferKb, dmaPeriods } = config
  if (!Number.isInteger(dmaBufferKb) || !Number.isInteger(dmaPeriods) || dmaPeriods < 1) return null
  return dmaBufferKb / dmaPeriods
}
