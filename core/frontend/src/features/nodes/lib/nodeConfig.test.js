import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createDefaultConfig, getDmaPeriodKb, ACTIONS, TRIGGERS, getProtocolDefaults, parsePayloadList, summarizeConfig, validateConfig } from './nodeConfig.js'

const node = { id: 'WSN-3A1F', color: '#c4a1ff' }
const valid = () => createDefaultConfig(node)

test('the default configuration is valid', () => {
  assert.deepEqual(validateConfig(valid()), {})
})

test('node name is required', () => {
  assert.ok(validateConfig({ ...valid(), name: '  ' }).name)
})

test('DMA buffer must divide evenly by the periods', () => {
  const errors = validateConfig({ ...valid(), dmaBufferKb: 512, dmaPeriods: 5 })
  assert.match(errors.dmaPeriods, /divide evenly/)
  assert.equal(getDmaPeriodKb({ dmaBufferKb: 512, dmaPeriods: 4 }), 128)
})

test('numbers outside the limits or not whole are rejected', () => {
  assert.ok(validateConfig({ ...valid(), maxCaptureMb: 0 }).maxCaptureMb)
  assert.ok(validateConfig({ ...valid(), dmaPeriods: 1 }).dmaPeriods)
  assert.ok(validateConfig({ ...valid(), dmaBufferKb: 10.5 }).dmaBufferKb)
  assert.ok(validateConfig({ ...valid(), keepAliveS: NaN }).keepAliveS)
})

test('capture and action options start switched off', () => {
  const config = valid()
  assert.equal(config.capture.enabled, false)
  assert.equal(config.action.enabled, false)
})

test('the summary shows the bus and size, and only what is switched on', () => {
  assert.equal(summarizeConfig(valid()), '256 MB')
  const config = valid()
  config.capture.enabled = true
  assert.equal(summarizeConfig(config), 'UART 9600 · 256 MB')
  Object.assign(config.capture, { protocol: 'I2C' }, getProtocolDefaults('I2C'))
  config.action.enabled = true
  assert.equal(summarizeConfig(config), 'I2C 100 kHz · 256 MB · action on')
})

test('onboard capture timing is checked only when capture is on, and optional values may be empty', () => {
  const config = valid()
  config.capture.gapTimeMs = -1
  assert.deepEqual(validateConfig(config), {})
  config.capture.enabled = true
  assert.ok(validateConfig(config)['capture.gapTimeMs'])
  config.capture.gapTimeMs = 10
  config.capture.maxDurationS = null
  config.capture.silenceTimeoutS = null
  assert.deepEqual(validateConfig(config), {})
  config.capture.maxDurationS = 0
  assert.ok(validateConfig(config)['capture.maxDurationS'])
})

test('changing the protocol gives that protocol its own type and clock', () => {
  assert.deepEqual(getProtocolDefaults('UART'), { protocolType: 'TTL', baudRate: 9600 })
  assert.deepEqual(getProtocolDefaults('SPI'), { protocolType: 'Standard', clockHz: 1000000 })
  assert.deepEqual(getProtocolDefaults('I2C'), { protocolType: 'Standard', clockHz: 100000 })
})

test('a payload list counts only its non-empty lines', () => {
  assert.deepEqual(parsePayloadList('3E 01 00 A5\n\n  3E 02 00 5A  \n'), ['3E 01 00 A5', '3E 02 00 5A'])
  assert.deepEqual(parsePayloadList(''), [])
})

test('each trigger and action asks only for the fields it uses', () => {
  const config = valid()
  config.action.enabled = true
  assert.deepEqual(validateConfig(config), {})

  config.action.trigger = TRIGGERS.PACKET_MATCH
  assert.ok(validateConfig(config)['action.matchPattern'])
  config.action.matchPattern = 'AA 55 ?? 01'
  config.action.trigger = TRIGGERS.SCHEDULED
  assert.ok(validateConfig(config)['action.intervalMs'])
  config.action.intervalMs = 500
  config.action.trigger = TRIGGERS.PEER
  assert.ok(validateConfig(config)['action.peerNotificationId'])
  config.action.peerNotificationId = 'WSN-77C2.armed'
  assert.deepEqual(validateConfig(config), {})

  config.action.action = ACTIONS.NOTIFY_ONE
  const errors = validateConfig(config)
  assert.ok(errors['action.notificationId'] && errors['action.targetNodeId'])
  config.action.action = ACTIONS.SCRIPT
  config.action.script = ' '
  assert.ok(validateConfig(config)['action.script'])
})

