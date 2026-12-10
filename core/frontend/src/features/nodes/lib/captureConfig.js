/**
 * Module: captureConfig
 * Purpose: A Node's capture configuration in the Nodes panel: which channels
 *          are on, what each one is, the buses they form, and the rate. Pure
 *          functions, no React and no network.
 * Owner: Full Stack team
 *
 * The API shape is the per-Node JSON the Node agent gets at Start (D-34):
 * { rate, gap, pre, post, channels: [{channel, name, protocol, type,
 * bus_name}], buses: [{bus_name, protocol, wires, options}] }. The rules are
 * the same as Core's app/models/capture.py and the agent's capture_plan.py,
 * so the analyst sees a mistake before saving. Prototype:
 * docs/proposals/node-channel-config/.
 */

export const BASE_GPIO = 2
export const CHANNEL_COUNT = 8

/**
 * The probe wire color of each channel, in the resistor color code that logic
 * analyzer harnesses use: ch0 black, ch1 brown, ch2 red, ch3 orange, ch4
 * yellow, ch5 green, ch6 blue, ch7 violet. Wire the harness to the matching
 * GPIO and the screen and the bench agree.
 */
export const WIRE_COLORS = [
  { name: 'black', color: '#16181b' },
  { name: 'brown', color: '#9a6a3f' },
  { name: 'red', color: '#e5484d' },
  { name: 'orange', color: '#f0892e' },
  { name: 'yellow', color: '#f2d22e' },
  { name: 'green', color: '#3fb85f' },
  { name: 'blue', color: '#3e8ef7' },
  { name: 'violet', color: '#a575f0' },
]

/** The channel types each protocol has; the first is the default. */
export const TYPES = {
  uart: ['rx', 'tx'],
  spi: ['clk', 'mosi', 'miso', 'cs'],
  i2c: ['scl', 'sda'],
  raw: ['level'],
}
const REQUIRED = { uart: ['rx'], spi: ['clk'], i2c: ['scl', 'sda'], raw: [] }
export const PROTOCOL_LABELS = { uart: 'UART', spi: 'SPI', i2c: 'I2C', raw: 'Raw' }

/** Rates PIO can make cleanly: 200 MHz divided by a whole number (D-05), in MSa/s. */
export const CLEAN_RATES_MSA = [1, 2, 4, 5, 8, 10, 20, 25, 40, 50, 100, 200]
/** Sustained limit per recorded channel count: 50 MB/s of packed samples (D-05). */
export const MAX_RATE_MSA = { 1: 200, 2: 200, 4: 100, 8: 50 }

export const DEFAULT_OPTIONS = {
  uart: { baud: 115200, data_bits: 8, parity: 'none', stop_bits: 1 },
  spi: { mode: 0, bit_order: 'msb_first', cs_polarity: 'active_low' },
  i2c: { address_bits: 7 },
  raw: {},
}

/** The settings shown for each protocol's bus: [key, label, choices]. */
export const OPTION_FIELDS = {
  uart: [
    ['baud', 'Baud rate', [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600]],
    ['data_bits', 'Data bits', [5, 6, 7, 8]],
    ['parity', 'Parity', ['none', 'even', 'odd']],
    ['stop_bits', 'Stop bits', [1, 2]],
  ],
  spi: [
    ['mode', 'SPI mode', [0, 1, 2, 3]],
    ['bit_order', 'Bit order', ['msb_first', 'lsb_first']],
    ['cs_polarity', 'Chip select', ['active_low', 'active_high']],
  ],
  i2c: [['address_bits', 'Address bits', [7, 10]]],
  raw: [],
}

const NAME_RE = /^[A-Za-z0-9._-]{1,32}$/

function blankChannel(channel) {
  return { channel, on: false, name: '', protocol: 'uart', type: 'rx', bus: '' }
}

/** The capture a Node starts with: one UART receive line on channel 0. */
export function defaultCapture() {
  const channels = Array.from({ length: CHANNEL_COUNT }, (_, index) => blankChannel(index))
  channels[0] = { channel: 0, on: true, name: 'uart_rx', protocol: 'uart', type: 'rx', bus: 'uart0' }
  return {
    rateMSa: 4, gap: '100ms', pre: '10ms', post: '50ms',
    channels,
    options: { uart0: { ...DEFAULT_OPTIONS.uart } },
  }
}

/** @returns {number} Channels PIO records (1, 2, 4 or 8) for the channels that are on; 0 for none. */
export function recordedWidth(channels) {
  const on = channels.filter((entry) => entry.on).map((entry) => entry.channel)
  if (!on.length) return 0
  const highest = Math.max(...on) + 1
  return [1, 2, 4, 8].find((size) => size >= highest)
}

const ALL_WIDTHS = [1, 2, 4, 8]

/**
 * What the Node's onboard logic analyzer allows, from its reported capabilities.
 * Null capabilities mean unknown (available: null), which limits nothing.
 * @returns {{available: boolean|null, reason?: string, widths: number[]}}
 */
export function onboardLimits(capabilities) {
  if (!Array.isArray(capabilities)) return { available: null, widths: ALL_WIDTHS }
  const item = capabilities.find((entry) => entry.id === 'onboard')
  if (!item) return { available: false, reason: 'no logic analyzer', widths: [] }
  const channels = item.detail?.channels
  const widths = Array.isArray(channels) && channels.length
    ? ALL_WIDTHS.filter((width) => channels.includes(width)) : ALL_WIDTHS
  if (!item.available) return { available: false, reason: item.detail?.reason || 'unavailable', widths }
  return { available: true, widths }
}

/** @returns {boolean} True when the capture's recorded width is one of the allowed widths (no channel on always fits). */
export function fitsWidths(capture, widths) {
  const width = recordedWidth(capture.channels)
  return width === 0 || widths.includes(width)
}

/** @returns {number[]} The clean rates allowed for a recorded channel count, in MSa/s. */
export function allowedRates(width) {
  return CLEAN_RATES_MSA.filter((rate) => rate <= (MAX_RATE_MSA[width] ?? MAX_RATE_MSA[8]))
}

/**
 * Group the channels that are on into buses.
 * @returns {{name: string, protocol: string, wires: Record<string, number>, problems: string[]}[]}
 */
export function groupBuses(capture) {
  const buses = new Map()
  for (const entry of capture.channels) {
    if (!entry.on) continue
    const name = entry.bus.trim()
    const key = name || `(ch${entry.channel} has no bus)`
    if (!buses.has(key)) buses.set(key, { name, protocol: entry.protocol, wires: {}, problems: [] })
    const bus = buses.get(key)
    if (!name) bus.problems.push(`Give ch${entry.channel} a bus name.`)
    else if (!NAME_RE.test(name)) bus.problems.push(`Bus name ${name} may use only letters, digits, . _ and -.`)
    if (bus.protocol !== entry.protocol) {
      bus.problems.push(`ch${entry.channel} is ${PROTOCOL_LABELS[entry.protocol]}, but bus ${name} is ${PROTOCOL_LABELS[bus.protocol]}.`)
    } else if (bus.wires[entry.type] !== undefined) {
      bus.problems.push(`ch${bus.wires[entry.type]} and ch${entry.channel} are both ${entry.type}.`)
    } else {
      bus.wires[entry.type] = entry.channel
    }
  }
  for (const bus of buses.values()) {
    for (const wire of REQUIRED[bus.protocol]) {
      if (bus.wires[wire] === undefined) bus.problems.push(`Needs a ${wire} channel.`)
    }
    if (bus.protocol === 'spi' && bus.wires.mosi === undefined && bus.wires.miso === undefined) {
      bus.problems.push('Needs a mosi or miso channel.')
    }
    bus.problems = [...new Set(bus.problems)]
  }
  return [...buses.values()]
}

/**
 * Where a channel goes when it is turned on or given a protocol: the first
 * bus of that protocol (among the other channels that are on) that still
 * lacks a wire type, with that type; otherwise a new bus named
 * `<protocol><n>` with the protocol's first type. So picking SPI on ch2 and
 * then on ch3 gives one bus, spi0, with clk = ch2 and mosi = ch3.
 * @returns {{bus: string, type: string}}
 */
export function placeChannel(capture, channel, protocol) {
  const others = capture.channels.filter((entry) => entry.on && entry.channel !== channel)
  const buses = new Map()
  for (const entry of others) {
    const name = entry.bus.trim()
    if (!name) continue
    if (!buses.has(name)) buses.set(name, { protocol: entry.protocol, types: new Set() })
    buses.get(name).types.add(entry.type)
  }
  for (const [name, bus] of buses) {
    if (bus.protocol !== protocol) continue
    const free = TYPES[protocol].find((type) => !bus.types.has(type))
    if (free) return { bus: name, type: free }
  }
  let index = 0
  while (buses.has(`${protocol}${index}`)) index += 1
  return { bus: `${protocol}${index}`, type: TYPES[protocol][0] }
}

/** @returns {string[]} Every problem that stops this capture from being saved. */
export function captureProblems(capture) {
  const problems = []
  const on = capture.channels.filter((entry) => entry.on)
  if (!on.length) problems.push('Turn on at least one channel.')
  for (const entry of on) {
    const name = entry.name.trim() || `ch${entry.channel}`
    if (!NAME_RE.test(name)) problems.push(`Channel name ${name} may use only letters, digits, . _ and -.`)
  }
  const width = recordedWidth(capture.channels)
  if (width && !allowedRates(width).includes(capture.rateMSa)) {
    problems.push(`${capture.rateMSa} MSa/s is not allowed with ${width} recorded channels.`)
  }
  for (const bus of groupBuses(capture)) problems.push(...bus.problems)
  return problems
}

/** The settings of a bus, filled in with its protocol's defaults. */
export function busOptions(capture, bus) {
  const saved = capture.options[bus.name]
  const defaults = DEFAULT_OPTIONS[bus.protocol]
  const keys = Object.keys(defaults)
  const fits = saved && Object.keys(saved).every((key) => keys.includes(key))
  return { ...defaults, ...(fits ? saved : {}) }
}

/** The per-Node JSON for the Core API and the Node agent. */
export function toApiCapture(capture) {
  const buses = groupBuses(capture).filter((bus) => bus.name)
  return {
    rate: `${capture.rateMSa}M`,
    gap: capture.gap,
    pre: capture.pre,
    post: capture.post,
    channels: capture.channels.filter((entry) => entry.on).map((entry) => ({
      channel: entry.channel,
      name: entry.name.trim() || `ch${entry.channel}`,
      protocol: entry.protocol,
      type: entry.type,
      bus_name: entry.bus.trim(),
    })),
    buses: buses.map((bus) => ({
      bus_name: bus.name, protocol: bus.protocol, wires: bus.wires, options: busOptions(capture, bus),
    })),
  }
}

/** The panel's capture state from the Core API's capture JSON. */
export function fromApiCapture(api) {
  if (!api || !Array.isArray(api.channels)) return defaultCapture()
  const channels = Array.from({ length: CHANNEL_COUNT }, (_, index) => blankChannel(index))
  for (const entry of api.channels) {
    if (entry.channel < 0 || entry.channel >= CHANNEL_COUNT) continue
    channels[entry.channel] = {
      channel: entry.channel, on: true, name: entry.name ?? '', protocol: entry.protocol ?? 'uart',
      type: entry.type ?? 'rx', bus: entry.bus_name ?? '',
    }
  }
  const rate = String(api.rate ?? '4M')
  const rateMSa = rate.endsWith('M') ? Number(rate.slice(0, -1))
    : rate.endsWith('k') ? Number(rate.slice(0, -1)) / 1000 : Number(rate) / 1e6
  return {
    rateMSa: Number.isFinite(rateMSa) ? rateMSa : 4,
    gap: api.gap ?? '100ms',
    pre: api.pre ?? '10ms',
    post: api.post ?? '50ms',
    channels,
    options: Object.fromEntries((api.buses ?? []).map((bus) => [bus.bus_name, { ...bus.options }])),
  }
}
