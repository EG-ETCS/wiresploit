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
  ['decoders', 'Protocol decoders'],
]

/** Group capabilities by kind in a fixed order, omitting empty kinds. Null when unknown. */
export function groupCapabilities(list) {
  if (!Array.isArray(list)) return null
  return KINDS
    .map(([kind, label]) => ({ kind, label, items: list.filter((item) => item.kind === kind) }))
    .filter((group) => group.items.length > 0)
}

/** The second line of a capability row: USB id or driver, or the decoder count. */
export function capabilityDetail(item) {
  if (item.kind === 'decoders') {
    const count = Array.isArray(item.detail?.decoders) ? item.detail.decoders.length : 0
    const decoders = `${count} decoder${count === 1 ? '' : 's'}`
    const skipped = item.detail?.skipped?.length ? `, ${item.detail.skipped.length} skipped` : ''
    if (item.detail?.source === 'builtin') return `${decoders} built in (${item.detail.reason || 'sigrok-cli not found'})`
    const library = item.detail?.libsigrokdecode ? `, libsigrokdecode ${item.detail.libsigrokdecode}` : ''
    return `${decoders}${library}${skipped}`
  }
  return item.detail?.usb_id || item.detail?.driver || ''
}

/** The status of one capability: a tone and its text. */
export function capabilityStatus(item) {
  if (item.kind === 'decoders' && item.detail?.source === 'builtin') return { tone: 'muted', text: 'sigrok-cli not found' }
  if (!item.available) return { tone: 'error', text: item.detail?.reason || 'Unavailable' }
  if (!item.capture_supported) return { tone: 'muted', text: 'Detected, capture not supported yet' }
  return { tone: 'ok', text: 'Available' }
}
