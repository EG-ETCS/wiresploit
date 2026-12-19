/**
 * Module: lanes
 * Purpose: Single source of the Wiresploit lane (bus) colours and the
 *          protocol-to-lane mapping, taken from the Brand Manual v1.0
 *          ("Lanes", on-dark values).
 * Owner: Full Stack team
 *
 * Every bus has one colour everywhere. Lane colours are for marks and
 * blocks only; text stays in ink or grey (Brand Manual, "No text in lane
 * colours"). Signal red is reserved for the primary action, a flagged
 * finding or an active injection.
 */

// Brand Manual v1.0, "Lanes": one set of values for dark surfaces, one for light.
const LANE_COLORS = {
  dark: {
    network: '#3987E5', uart: '#C98500', spi: '#199E70',
    i2c: '#9085E9', wireless: '#D55181', snapshot: '#A9AFB6',
  },
  light: {
    network: '#2A78D6', uart: '#C98500', spi: '#199E70',
    i2c: '#6250D6', wireless: '#D55181', snapshot: '#8A9099',
  },
}
const SIGNAL_COLORS = { dark: '#F2614C', light: '#D63A25' }

// The colours below are those of the current theme (dark until setLaneTheme
// says otherwise). Read them when drawing, not once at start-up.
export const LANES = {
  network: { id: 'network', label: 'Network', color: LANE_COLORS.dark.network },
  uart: { id: 'uart', label: 'UART', color: LANE_COLORS.dark.uart },
  spi: { id: 'spi', label: 'SPI', color: LANE_COLORS.dark.spi },
  i2c: { id: 'i2c', label: 'I2C', color: LANE_COLORS.dark.i2c },
  wireless: { id: 'wireless', label: 'Wireless', color: LANE_COLORS.dark.wireless },
  snapshot: { id: 'snapshot', label: 'Snapshot', color: LANE_COLORS.dark.snapshot },
}

export let SIGNAL_COLOR = SIGNAL_COLORS.dark

/**
 * Switch the lane and signal colours to a theme's values.
 * @param {'dark' | 'light'} theme
 */
export function setLaneTheme(theme) {
  const colors = LANE_COLORS[theme] ?? LANE_COLORS.dark
  Object.values(LANES).forEach((lane) => {
    lane.color = colors[lane.id]
  })
  SIGNAL_COLOR = SIGNAL_COLORS[theme] ?? SIGNAL_COLORS.dark
}
export const NEUTRAL_MARK_COLOR = '#8A9099'

// Names that appear in event_type / protocol fields, mapped to their lane.
// Network-layer and application protocols all ride the Network lane.
const LANE_ID_BY_NAME = {
  NETWORK: 'network',
  NET: 'network',
  ETHERNET: 'network',
  IP: 'network',
  IPV4: 'network',
  IPV6: 'network',
  ARP: 'network',
  ICMP: 'network',
  TCP: 'network',
  UDP: 'network',
  DNS: 'network',
  HTTP: 'network',
  HTTPS: 'network',
  TLS: 'network',
  MQTT: 'network',
  UART: 'uart',
  SPI: 'spi',
  I2C: 'i2c',
  WIRELESS: 'wireless',
  WIFI: 'wireless',
  BLE: 'wireless',
  SNAPSHOT: 'snapshot',
}

// Names that mark an injected (active) event rather than captured traffic.
const INJECTION_NAMES = new Set(['INJECTION', 'INJECT'])

/**
 * Find the lane a protocol or event type belongs to.
 * @param {string} name Protocol or event_type value, any case.
 * @returns {{id: string, label: string, color: string} | null} The lane, or
 *   null when the name is not a known bus.
 */
export function findLaneForName(name) {
  const laneId = LANE_ID_BY_NAME[String(name || '').toUpperCase()]
  return laneId ? LANES[laneId] : null
}

/**
 * @param {string} name Protocol or event_type value, any case.
 * @returns {boolean} True when the name marks an injected event.
 */
export function isInjectionName(name) {
  return INJECTION_NAMES.has(String(name || '').toUpperCase())
}

/**
 * Get the mark colour for a protocol or event type.
 * @param {string} name Protocol or event_type value, any case.
 * @returns {string} Hex colour: signal red for injections, the lane colour
 *   for known buses, and neutral grey for anything else.
 */
export function getMarkColorForName(name) {
  if (isInjectionName(name)) return SIGNAL_COLOR
  return findLaneForName(name)?.color ?? NEUTRAL_MARK_COLOR
}

/**
 * Write the lane colours onto :root as CSS variables (--lane-network, ...)
 * so the stylesheets read the same values as this module.
 */
export function applyLaneColorTokens() {
  const rootStyle = document.documentElement.style
  Object.values(LANES).forEach((lane) => {
    rootStyle.setProperty(`--lane-${lane.id}`, lane.color)
  })
  rootStyle.setProperty('--signal', SIGNAL_COLOR)
}
