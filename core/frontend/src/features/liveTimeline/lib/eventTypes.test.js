import assert from 'node:assert/strict'
import test from 'node:test'

import { LANES, NEUTRAL_MARK_COLOR, SIGNAL_COLOR } from '../../../shared/theme/lanes.js'
import { formatEventType, getEventTypeColor } from './eventTypes.js'

test('injection events read "action"; the other types keep their name', () => {
  assert.equal(formatEventType('injection'), 'action')
  assert.equal(formatEventType('onboard'), 'onboard')
  assert.equal(formatEventType('network'), 'network')
  assert.equal(formatEventType('snapshot'), 'snapshot')
  assert.equal(formatEventType(undefined), '')
})

test('each event type has the same colour as its filter chip', () => {
  assert.equal(getEventTypeColor('onboard'), LANES.spi.color)
  assert.equal(getEventTypeColor('network'), LANES.network.color)
  assert.equal(getEventTypeColor('injection'), SIGNAL_COLOR)
  assert.equal(getEventTypeColor('snapshot'), NEUTRAL_MARK_COLOR)
})
