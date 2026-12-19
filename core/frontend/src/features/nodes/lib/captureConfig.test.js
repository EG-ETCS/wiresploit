import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFileSync } from 'node:fs'
import {
  allowedRates, captureProblems, defaultCapture, fromApiCapture, groupBuses, placeChannel,
  recordedWidth, toApiCapture, onboardLimits, fitsWidths, WIRE_COLORS, CHANNEL_COUNT,
  BUILTIN_CATALOG, busOptions, decoderCatalog, optionFields, optionValue, protocolMenu, typesOf,
} from './captureConfig.js'
import { BUILTIN_DECODERS } from './decodersBuiltin.js'

/** POC 1's example: a UART console on ch0-1 and an SPI flash on ch2-3. */
function example() {
  const capture = defaultCapture()
  capture.rateMSa = 50
  capture.channels[0] = { channel: 0, on: true, name: 'console_rx', protocol: 'uart', type: 'rx', bus: 'console' }
  capture.channels[1] = { channel: 1, on: true, name: 'console_tx', protocol: 'uart', type: 'tx', bus: 'console' }
  capture.channels[2] = { channel: 2, on: true, name: 'flash_clk', protocol: 'spi', type: 'clk', bus: 'flash' }
  capture.channels[3] = { channel: 3, on: true, name: 'flash_mosi', protocol: 'spi', type: 'mosi', bus: 'flash' }
  capture.options = { console: { baud: 9600, data_bits: 8, parity: 'none', stop_bits: 1 } }
  return capture
}

test('the default capture is valid and records one channel', () => {
  const capture = defaultCapture()
  assert.deepEqual(captureProblems(capture), [])
  assert.equal(recordedWidth(capture.channels), 1)
})

test('the highest channel that is on sets the recorded block', () => {
  const capture = example()
  assert.equal(recordedWidth(capture.channels), 4)
  capture.channels[7] = { channel: 7, on: true, name: 'reset', protocol: 'raw', type: 'level', bus: 'reset' }
  assert.equal(recordedWidth(capture.channels), 8)
})

test('rates are clean dividers within the limit for the block', () => {
  assert.deepEqual(allowedRates(8), [1, 2, 4, 5, 8, 10, 20, 25, 40, 50])
  assert.equal(allowedRates(4).at(-1), 100)
  assert.equal(allowedRates(2).at(-1), 200)
  const capture = example()
  capture.rateMSa = 100
  capture.channels[7] = { channel: 7, on: true, name: 'reset', protocol: 'raw', type: 'level', bus: 'reset' }
  assert.match(captureProblems(capture).join(' '), /100 MSa\/s is not allowed with 8/)
})

test('channels group into buses with their wires', () => {
  const buses = groupBuses(example())
  assert.deepEqual(buses.map((bus) => [bus.name, bus.protocol, bus.wires]), [
    ['console', 'uart', { rx: 0, tx: 1 }],
    ['flash', 'spi', { clk: 2, mosi: 3 }],
  ])
  assert.ok(buses.every((bus) => bus.problems.length === 0))
})

test('wiring mistakes are reported', () => {
  const capture = example()
  capture.channels[3] = { ...capture.channels[3], type: 'clk' }
  assert.match(captureProblems(capture).join(' '), /ch2 and ch3 are both clk/)

  const i2c = defaultCapture()
  i2c.channels[0] = { channel: 0, on: true, name: 'sda', protocol: 'i2c', type: 'sda', bus: 'sensor' }
  assert.match(captureProblems(i2c).join(' '), /Needs a scl channel/)

  const mixed = example()
  mixed.channels[2] = { ...mixed.channels[2], bus: 'console' }
  assert.match(captureProblems(mixed).join(' '), /ch2 is SPI, but bus console is UART/)
})

test('the API body matches what the Node agent accepts', () => {
  const body = toApiCapture(example())
  assert.equal(body.rate, '50M')
  assert.deepEqual(body.channels[2], { channel: 2, name: 'flash_clk', protocol: 'spi', type: 'clk', bus_name: 'flash' })
  assert.deepEqual(body.buses[0], {
    bus_name: 'console', protocol: 'uart', wires: { rx: 0, tx: 1 },
    options: {
      baudrate: 9600, data_bits: 8, parity: 'none', stop_bits: 1, bit_order: 'lsb-first',
      invert_rx: 'no', invert_tx: 'no', rx_packet_delim: -1, tx_packet_delim: -1, rx_packet_len: -1, tx_packet_len: -1,
    },
  })
  assert.deepEqual(body.buses[1].options, { cs_polarity: 'active-low', cpol: 0, cpha: 0, bitorder: 'msb-first', wordsize: 8 })
})

test('reading the API body back gives the same capture', () => {
  const body = toApiCapture(example())
  assert.deepEqual(toApiCapture(fromApiCapture(body)), body)
  assert.equal(fromApiCapture(body).channels[5].on, false)
})

test('SPI channels picked one after another form one bus', () => {
  const capture = defaultCapture()
  const turnOn = (channel, protocol) => {
    capture.channels[channel] = {
      ...capture.channels[channel], on: true, name: `ch${channel}`, protocol,
      ...placeChannel(capture, channel, protocol),
    }
  }
  turnOn(2, 'spi')
  turnOn(3, 'spi')
  turnOn(4, 'spi')
  assert.deepEqual(groupBuses(capture).find((bus) => bus.protocol === 'spi'),
    { name: 'spi0', protocol: 'spi', wires: { clk: 2, miso: 3, mosi: 4 }, problems: [] })
  assert.deepEqual(captureProblems(capture), [])
})

test('a full bus makes the next channel start a new one', () => {
  const capture = defaultCapture()          // uart0 has rx on ch0
  assert.deepEqual(placeChannel(capture, 1, 'uart'), { bus: 'uart0', type: 'tx' })
  capture.channels[1] = { channel: 1, on: true, name: 'tx', protocol: 'uart', type: 'tx', bus: 'uart0' }
  assert.deepEqual(placeChannel(capture, 2, 'uart'), { bus: 'uart1', type: 'rx' })
  assert.deepEqual(placeChannel(capture, 6, 'i2c'), { bus: 'i2c0', type: 'scl' })
})

test('each channel has its probe wire color in resistor code order', () => {
  assert.equal(WIRE_COLORS.length, CHANNEL_COUNT)
  assert.deepEqual(WIRE_COLORS.map((wire) => wire.name),
    ['black', 'brown', 'red', 'orange', 'yellow', 'green', 'blue', 'violet'])
})

const onboard = (available, detail) => [{ id: 'onboard', kind: 'logic_analyzer', available, capture_supported: true, detail }]

test('onboardLimits with channels [1,2,4] gives those widths', () => {
  const limits = onboardLimits(onboard(true, { channels: [1, 2, 4] }))
  assert.deepEqual(limits, { available: true, widths: [1, 2, 4] })
})

test('onboardLimits reports an unavailable logic analyzer with its reason', () => {
  const limits = onboardLimits(onboard(false, { channels: [1, 2, 4, 8], reason: 'pi5la not installed' }))
  assert.equal(limits.available, false)
  assert.equal(limits.reason, 'pi5la not installed')
  assert.equal(onboardLimits(onboard(false, {})).reason, 'unavailable')
})

test('null capabilities keep today\'s behaviour', () => {
  assert.deepEqual(onboardLimits(null), { available: null, widths: [1, 2, 4, 8] })
  assert.deepEqual(onboardLimits(undefined), { available: null, widths: [1, 2, 4, 8] })
})

test('a known list without an onboard record means no logic analyzer', () => {
  const expected = { available: false, reason: 'no logic analyzer', widths: [] }
  assert.deepEqual(onboardLimits([]), expected)
  assert.deepEqual(onboardLimits([{ id: 'eth0', kind: 'network', available: true }]), expected)
})

test('onboard is matched by id only', () => {
  const limits = onboardLimits([{ id: 'onboard', kind: 'other', available: true, detail: {} }])
  assert.equal(limits.available, true)
})

test('fitsWidths refuses a capture that needs a width the analyzer lacks', () => {
  const capture = defaultCapture()
  assert.equal(fitsWidths(capture, [1, 2, 4]), true)
  capture.channels[7] = { channel: 7, on: true, name: 'x', protocol: 'raw', type: 'level', bus: 'x' }
  assert.equal(fitsWidths(capture, [1, 2, 4]), false)
  assert.equal(fitsWidths(capture, [1, 2, 4, 8]), true)
})

// --- decoder catalog (D-40) ------------------------------------------------

const CAN = {
  id: 'can', name: 'CAN', long_name: 'Controller Area Network',
  channels: [{ id: 'can_rx', name: 'CAN RX', desc: 'CAN bus line', required: true }],
  options: [
    { id: 'nominal_bitrate', desc: 'Nominal bitrate (bits/s)', default: 1000000, values: null },
    { id: 'sample_point', desc: 'Sample point (%)', default: 70.0, values: null },
  ],
}
const SIGROK = {
  id: 'sigrok', kind: 'decoders', name: 'sigrok-cli 0.7.2', available: true, capture_supported: true,
  detail: { source: 'sigrok-cli', sigrok_cli: '0.7.2', decoders: [...BUILTIN_DECODERS, CAN] },
}

test('the catalog comes from the sigrok record, else the built-in one', () => {
  const catalog = decoderCatalog([SIGROK])
  assert.equal(catalog.reported, true)
  assert.equal(catalog.version, '0.7.2')
  assert.deepEqual(typesOf(catalog, 'can'), ['can_rx'])
  assert.equal(decoderCatalog(null), BUILTIN_CATALOG)
  assert.equal(decoderCatalog([{ id: 'onboard' }]), BUILTIN_CATALOG)
  assert.deepEqual(typesOf(BUILTIN_CATALOG, 'raw'), ['level'])
})

test('the protocol menu lists common decoders first and filters', () => {
  const lin = { id: 'lin', name: 'LIN', long_name: 'Local Interconnect Network', channels: [{ id: 'data', required: true }], options: [] }
  const z80 = { id: 'z80', name: 'Z80', long_name: 'Zilog Z80 CPU', channels: [{ id: 'd0', required: true }], options: [] }
  const catalog = decoderCatalog([{ id: 'sigrok', detail: { decoders: [z80, ...BUILTIN_DECODERS, CAN, lin] } }])
  const menu = protocolMenu(catalog)
  assert.deepEqual(menu.common.map((d) => d.id), ['uart', 'spi', 'i2c', 'can', 'lin'])
  assert.deepEqual(menu.others.map((d) => d.id), ['z80'])
  assert.equal(menu.raw, true)
  const filtered = protocolMenu(catalog, 'zilog', ['uart'])
  assert.deepEqual(filtered.common.map((d) => d.id), ['uart'])
  assert.deepEqual(filtered.others.map((d) => d.id), ['z80'])
  assert.equal(filtered.raw, false)
})

test('a CAN bus takes its wires and options from the catalog', () => {
  const catalog = decoderCatalog([SIGROK])
  const capture = defaultCapture()
  capture.channels[0] = { channel: 0, on: true, name: 'can_rx', protocol: 'can', ...placeChannel(capture, 0, 'can', catalog) }
  assert.equal(capture.channels[0].type, 'can_rx')
  assert.equal(capture.channels[0].bus, 'can0')
  assert.deepEqual(captureProblems(capture, catalog), [])
  const [bus] = toApiCapture(capture, catalog).buses
  assert.deepEqual(bus, { bus_name: 'can0', protocol: 'can', wires: { can_rx: 0 }, options: { nominal_bitrate: 1000000, sample_point: 70 } })
  assert.deepEqual(optionFields(catalog, 'can').map((o) => o.id), ['nominal_bitrate', 'sample_point'])
  assert.equal(optionValue(CAN.options[0], '500000'), 500000)
  assert.equal(optionValue(CAN.options[0], 'fast'), 'fast')
})

test('a decoder the Node lacks and bad option values are problems', () => {
  const capture = defaultCapture()
  capture.channels[0] = { channel: 0, on: true, name: 'can_rx', protocol: 'can', type: 'can_rx', bus: 'can0' }
  assert.match(captureProblems(capture).join(' '), /no can decoder/)
  const catalog = decoderCatalog([SIGROK])
  capture.options = { can0: { nominal_bitrate: 'fast' } }
  assert.match(captureProblems(capture, catalog).join(' '), /must be a number/)
})

test('options saved under the old names are read as sigrok\'s', () => {
  const capture = fromApiCapture({
    rate: '4M',
    channels: [{ channel: 0, name: 'rx', protocol: 'uart', type: 'rx', bus_name: 'uart0' }],
    buses: [{ bus_name: 'uart0', protocol: 'uart', wires: { rx: 0 }, options: { baud: 9600, data_bits: 8, parity: 'odd', stop_bits: 2 } }],
  })
  const [bus] = groupBuses(capture)
  const options = busOptions(capture, bus)
  assert.equal(options.baudrate, 9600)
  assert.equal(options.parity, 'odd')
  assert.equal(options.stop_bits, 1)
  assert.equal('baud' in options, false)
})

test('the built-in decoders match the agent\'s and Core\'s copies', () => {
  for (const path of ['../../../../../../node/agent/decoders_builtin.json', '../../../../../backend/app/models/decoders_builtin.json']) {
    const copy = JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'))
    assert.deepEqual(copy.decoders, BUILTIN_DECODERS)
  }
})
