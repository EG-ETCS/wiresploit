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
 *
 * Protocols, wire types and options come from the Node's decoder catalog: the
 * decoders its sigrok has, reported as the `sigrok` capability (D-40). A
 * protocol is a sigrok decoder id or raw; options use sigrok's option ids.
 * Until a Node reports its catalog, the built-in UART, SPI and I2C are used.
 */

import { BUILTIN_DECODERS } from './decodersBuiltin.js'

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

export const RAW = 'raw'
const RAW_DECODER = { id: RAW, name: 'Raw', long_name: 'Not decoded', channels: [{ id: 'level', name: 'Level', desc: 'Any line', required: false }], options: [] }
/** Options sr2es sets itself; the analyst does not choose them. */
const FIXED_OPTIONS = new Set(['format'])
/** Decoders listed first in the protocol menu, when the Node has them. */
export const COMMON_DECODERS = ['uart', 'spi', 'i2c', 'can', 'onewire_link', 'jtag', 'swd', 'lin', 'dmx512']
/** Decoders sr2es turns into detailed events; others give generic ones. */
export const DETAILED_DECODERS = new Set(['uart', 'spi', 'i2c'])

function catalogFrom(decoders, info) {
  const byId = new Map(decoders.filter((decoder) => decoder && decoder.id).map((decoder) => [decoder.id, decoder]))
  return { ...info, byId }
}

/** The catalog used while a Node's own is unknown. */
export const BUILTIN_CATALOG = catalogFrom(BUILTIN_DECODERS, { source: 'builtin', reported: false })

/**
 * The decoders a Node offers, from its `sigrok` capability record.
 * @returns {{source: string, reported: boolean, version?: string, reason?: string, byId: Map<string, object>}}
 */
export function decoderCatalog(capabilities) {
  const record = Array.isArray(capabilities) ? capabilities.find((entry) => entry.id === 'sigrok') : null
  const decoders = record?.detail?.decoders
  if (!Array.isArray(decoders) || decoders.length === 0) return BUILTIN_CATALOG
  return catalogFrom(decoders, {
    source: record.detail.source ?? 'sigrok-cli',
    reported: true,
    version: record.detail.sigrok_cli ?? undefined,
    reason: record.detail.reason ?? undefined,
  })
}

/** The decoder description of a protocol; raw included; null when the Node lacks it. */
export function decoderOf(catalog, protocol) {
  if (protocol === RAW) return RAW_DECODER
  return catalog.byId.get(protocol) ?? null
}

/** A protocol's name for menus and cards. */
export function protocolLabel(catalog, protocol) {
  const decoder = decoderOf(catalog, protocol)
  return decoder ? decoder.name || protocol : protocol
}

/**
 * The protocol menu: common decoders first, then all others by name, then Raw.
 * `filter` matches id, name or long name; the current protocol always stays.
 * @returns {{common: object[], others: object[], raw: boolean}}
 */
export function protocolMenu(catalog, filter = '', keep = []) {
  const query = filter.trim().toLowerCase()
  const matches = (decoder) => !query || keep.includes(decoder.id)
    || [decoder.id, decoder.name, decoder.long_name].some((text) => (text ?? '').toLowerCase().includes(query))
  const all = [...catalog.byId.values()].filter(matches)
  const common = COMMON_DECODERS.map((id) => all.find((decoder) => decoder.id === id)).filter(Boolean)
  const others = all.filter((decoder) => !COMMON_DECODERS.includes(decoder.id))
    .sort((a, b) => (a.name || a.id).localeCompare(b.name || b.id))
  return { common, others, raw: !query || 'raw'.includes(query) || keep.includes(RAW) }
}

/** The wire types (sigrok channel ids) of a protocol; the first is the default. */
export function typesOf(catalog, protocol) {
  const decoder = decoderOf(catalog, protocol)
  return decoder ? decoder.channels.map((channel) => channel.id) : []
}

/** The wire types a bus of this protocol cannot do without. */
export function requiredOf(catalog, protocol) {
  const decoder = decoderOf(catalog, protocol)
  return decoder ? decoder.channels.filter((channel) => channel.required).map((channel) => channel.id) : []
}

/** The options the analyst sets for a protocol: [{id, desc, default, values}]. */
export function optionFields(catalog, protocol) {
  const decoder = decoderOf(catalog, protocol)
  return decoder ? decoder.options.filter((option) => !FIXED_OPTIONS.has(option.id)) : []
}

/** A protocol's options with their defaults. */
export function defaultOptions(catalog, protocol) {
  return Object.fromEntries(optionFields(catalog, protocol)
    .filter((option) => option.default !== null && option.default !== undefined)
    .map((option) => [option.id, option.default]))
}

/**
 * Options saved before D-40 under sigrok's names, as Core and the agent do:
 * uart baud -> baudrate, stop_bits 2 -> 1.0; spi mode -> cpol and cpha,
 * bit_order -> bitorder, `_` -> `-`; i2c address_bits dropped.
 */
export function legacyOptions(protocol, options) {
  const out = { ...(options ?? {}) }
  if (protocol === 'uart') {
    if ('baud' in out) { out.baudrate = out.baud; delete out.baud }
    if (out.stop_bits === 2) out.stop_bits = 1.0
  } else if (protocol === 'spi') {
    if ('mode' in out) { out.cpol = Number(out.mode) >> 1; out.cpha = Number(out.mode) & 1; delete out.mode }
    if ('bit_order' in out) { out.bitorder = out.bit_order; delete out.bit_order }
    for (const key of ['bitorder', 'cs_polarity']) if (typeof out[key] === 'string') out[key] = out[key].replaceAll('_', '-')
  } else if (protocol === 'i2c') {
    delete out.address_bits
  }
  return out
}

/** A value typed or picked for an option, with the type of its default. */
export function optionValue(option, text) {
  if (typeof option.default === 'number') {
    const number = Number(text)
    return Number.isFinite(number) && String(text).trim() !== '' ? number : text
  }
  return text
}

/** Rates PIO can make cleanly: 200 MHz divided by a whole number (D-05), in MSa/s. */
export const CLEAN_RATES_MSA = [1, 2, 4, 5, 8, 10, 20, 25, 40, 50, 100, 200]
/** Sustained limit per recorded channel count: 50 MB/s of packed samples (D-05). */
export const MAX_RATE_MSA = { 1: 200, 2: 200, 4: 100, 8: 50 }

/** Common values offered beside free options (the field still takes any value). */
export const OPTION_SUGGESTIONS = {
  baudrate: [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600],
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
    options: { uart0: defaultOptions(BUILTIN_CATALOG, 'uart') },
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
export function groupBuses(capture, catalog = BUILTIN_CATALOG) {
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
      bus.problems.push(`ch${entry.channel} is ${protocolLabel(catalog, entry.protocol)}, but bus ${name} is ${protocolLabel(catalog, bus.protocol)}.`)
    } else if (bus.wires[entry.type] !== undefined) {
      bus.problems.push(`ch${bus.wires[entry.type]} and ch${entry.channel} are both ${entry.type}.`)
    } else {
      bus.wires[entry.type] = entry.channel
    }
  }
  for (const bus of buses.values()) {
    if (!decoderOf(catalog, bus.protocol)) {
      bus.problems.push(`This Node's sigrok has no ${bus.protocol} decoder.`)
    } else {
      for (const wire of requiredOf(catalog, bus.protocol)) {
        if (bus.wires[wire] === undefined) bus.problems.push(`Needs a ${wire} channel.`)
      }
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
export function placeChannel(capture, channel, protocol, catalog = BUILTIN_CATALOG) {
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
    const free = typesOf(catalog, protocol).find((type) => !bus.types.has(type))
    if (free) return { bus: name, type: free }
  }
  let index = 0
  const stem = protocol.split('_')[0]
  while (buses.has(`${stem}${index}`)) index += 1
  return { bus: `${stem}${index}`, type: typesOf(catalog, protocol)[0] ?? '' }
}

/** @returns {string[]} Every problem that stops this capture from being saved. */
export function captureProblems(capture, catalog = BUILTIN_CATALOG) {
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
  for (const entry of on) {
    const types = typesOf(catalog, entry.protocol)
    if (types.length && !types.includes(entry.type)) problems.push(`ch${entry.channel}'s type must be one of ${types.join(', ')}.`)
  }
  for (const bus of groupBuses(capture, catalog)) {
    problems.push(...bus.problems)
    const options = busOptions(capture, bus, catalog)
    for (const option of optionFields(catalog, bus.protocol)) {
      const value = options[option.id]
      if (value === undefined) continue
      if (option.values && !option.values.includes(value)) problems.push(`${bus.name}: ${option.desc} must be one of ${option.values.join(', ')}.`)
      else if (typeof option.default === 'number' && typeof value !== 'number') problems.push(`${bus.name}: ${option.desc} must be a number.`)
    }
  }
  return problems
}

/** The settings of a bus: its saved ones that its decoder has, over the decoder's defaults. */
export function busOptions(capture, bus, catalog = BUILTIN_CATALOG) {
  const fields = optionFields(catalog, bus.protocol)
  const keys = new Set(fields.map((option) => option.id))
  const saved = legacyOptions(bus.protocol, capture.options[bus.name])
  const kept = Object.fromEntries(Object.entries(saved).filter(([key]) => keys.has(key)))
  if (!decoderOf(catalog, bus.protocol)) return saved
  return { ...defaultOptions(catalog, bus.protocol), ...kept }
}

/** The per-Node JSON for the Core API and the Node agent. */
export function toApiCapture(capture, catalog = BUILTIN_CATALOG) {
  const buses = groupBuses(capture, catalog).filter((bus) => bus.name)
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
      bus_name: bus.name, protocol: bus.protocol, wires: bus.wires, options: busOptions(capture, bus, catalog),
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
    options: Object.fromEntries((api.buses ?? []).map((bus) => [bus.bus_name, legacyOptions(bus.protocol, bus.options)])),
  }
}
