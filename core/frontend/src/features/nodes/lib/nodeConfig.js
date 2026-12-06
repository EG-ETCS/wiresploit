/**
 * Module: nodeConfig
 * Purpose: Defaults, limits and validation for one node's configuration.
 *          Pure functions, no React and no network.
 * Owner: Full Stack team
 */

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

export const CAPTURE_OPTIONS = {
  protocols: ['UART', 'SPI', 'I2C'],
  samplingRatesMHz: [1, 2, 3, 4, 5, 6, 8, 10],
  triggers: ['immediate', 'rising_edge', 'falling_edge', 'any_edge'],
  channelTypes: ['data', 'clock', 'chip_select', 'address', 'digital', 'analog'],
  uartTypes: ['ttl'],
  spiTypes: ['standard', 'dual', 'quad'],
  i2cTypes: ['standard', 'smbus'],
  spiClockRatesHz: [1000000, 2000000, 5000000, 10000000, 20000000],
  i2cClockRatesHz: [100000, 400000, 1000000],
  spiModes: [0, 1, 2, 3],
  chipSelects: ['active_low', 'active_high'],
  addressBits: [7, 10],
  baudRates: [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600],
  dataBits: [5, 6, 7, 8],
  parity: ['None', 'Even', 'Odd'],
  stopBits: [1, 2],
  flowControl: ['None', 'RTS/CTS', 'XON/XOFF'],
  bitOrder: ['LSB first', 'MSB first'],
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
    capture: {
      source: 'Onboard', protocol: 'UART', samplingRateMHz: 1,
      gapTimeMs: 10, preTimeMs: 100, postTimeMs: 100,
      maxDurationS: null, silenceTimeoutS: null, trigger: 'immediate', channelType: 'data',
      protocolType: 'ttl', clockHz: 1000000, spiMode: 0, chipSelect: 'active_low', addressBits: 7,
      baudRate: 9600, dataBits: 8,
      parity: 'None', stopBits: 1, flowControl: 'None', bitOrder: 'LSB first',
      channels: [{
        channel: 0, protocol: 'UART', trigger: 'immediate', channelType: 'data',
        protocolType: 'ttl', clockHz: 1000000, spiMode: 0, chipSelect: 'active_low', addressBits: 7,
        baudRate: 9600, dataBits: 8, parity: 'None', stopBits: 1,
        flowControl: 'None', bitOrder: 'LSB first',
      }],
    },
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
