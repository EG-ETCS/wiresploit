/**
 * Module: capabilities
 * Purpose: Shapes a Node's reported capabilities for the Capabilities tab:
 *          fixed kind order, labels and the status text of each item.
 *          Pure functions, no React and no network.
 * Owner: Full Stack team
 */

export const EMPTY_MESSAGE = 'This Node reported no capabilities.'
export const UNKNOWN_MESSAGE = 'This Node did not report its capabilities.'

const KINDS = [
  ['logic_analyzer', 'Logic analyzer'],
  ['network', 'Network'],
  ['bluetooth', 'Bluetooth'],
  ['serial', 'Serial'],
  ['spi', 'SPI'],
  ['i2c', 'I2C'],
  ['usb', 'USB'],
]

/** Group capabilities by kind in a fixed order, omitting empty kinds. Null when unknown. */
export function groupCapabilities(list) {
  if (!Array.isArray(list)) return null
  return KINDS
    .map(([kind, label]) => ({ kind, label, items: list.filter((item) => item.kind === kind) }))
    .filter((group) => group.items.length > 0)
}

/** The status of one capability: a tone and its text. */
export function capabilityStatus(item) {
  if (!item.available) return { tone: 'error', text: item.detail?.reason || 'Unavailable' }
  if (!item.capture_supported) return { tone: 'muted', text: 'Detected, capture not supported yet' }
  return { tone: 'ok', text: 'Available' }
}
