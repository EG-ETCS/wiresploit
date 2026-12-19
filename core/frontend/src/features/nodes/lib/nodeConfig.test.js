import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createDefaultConfig, getDmaPeriodKb, validateConfig } from './nodeConfig.js'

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
})

test('capture starts with one UART receive channel and no action settings', () => {
  const config = valid()
  const on = config.capture.channels.filter((entry) => entry.on)
  assert.equal(on.length, 1)
  assert.deepEqual([on[0].channel, on[0].protocol, on[0].type], [0, 'uart', 'rx'])
  assert.equal('action' in config, false)
})
