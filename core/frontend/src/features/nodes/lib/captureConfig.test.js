import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  allowedRates, captureProblems, defaultCapture, fromApiCapture, groupBuses, placeChannel,
  recordedWidth, toApiCapture, onboardLimits, fitsWidths, WIRE_COLORS, CHANNEL_COUNT,
} from './captureConfig.js'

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
  assert.match(captureProblems(capture).join(' '), /Needs a mosi or miso channel/)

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
    options: { baud: 9600, data_bits: 8, parity: 'none', stop_bits: 1 },
  })
  assert.deepEqual(body.buses[1].options, { mode: 0, bit_order: 'msb_first', cs_polarity: 'active_low' })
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
    { name: 'spi0', protocol: 'spi', wires: { clk: 2, mosi: 3, miso: 4 }, problems: [] })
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
