// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  checkVoltage,
  NEW_DUT,
  emptyForm,
  toDutPayload,
  toSessionPayload,
  validateSessionForm,
  withDut,
} from './sessionForm.js'
import { describeApiError } from '../api.js'

const SAVED_DUT = { dut_id: 'DUT-1', name: 'Smart lock', model: 'ESP32', voltage_v: 3.3, notes: null }

function filledForm(overrides = {}) {
  return { ...withDut(emptyForm(), SAVED_DUT), sessionName: 'Run 1', analyst: 'Analyst A', ...overrides }
}

test('voltage inside 1.8-5 V in 0.1 V steps is accepted', () => {
  for (const text of ['1.8', '2.5', '3.3', ' 3.3 ', '5', '5.0']) assert.equal(checkVoltage(text), null, text)
})

test('voltage outside the range, off-step or not a number is rejected', () => {
  for (const text of ['', '1.7', '5.1', '0', '-3.3', '12', '3.33', 'abc', '3.3V', 'NaN', 'Infinity']) {
    assert.notEqual(checkVoltage(text), null, text)
  }
})

test('a complete form has no errors', () => {
  assert.deepEqual(validateSessionForm(filledForm()), {})
})

test('required fields and lengths are checked for a new DUT', () => {
  const errors = validateSessionForm(
    filledForm({ dutId: NEW_DUT, dutName: '  ', sessionName: '', voltage: '', dutNotes: 'x'.repeat(1001) }),
  )
  assert.deepEqual(Object.keys(errors).sort(), ['dutName', 'dutNotes', 'sessionName', 'voltage'])
})

test('DUT body: trimmed, blanks become null, voltage snapped to the step', () => {
  const body = toDutPayload(filledForm({ dutName: ' Lock ', dutModel: ' ', voltage: '3.3' }))
  assert.deepEqual(body, { name: 'Lock', model: null, voltage_v: 3.3, notes: null })
})

test('a saved DUT is used as it is: its details are not checked again', () => {
  // e.g. a DUT saved before the voltage rule: the Backend explains it at Confirm.
  assert.deepEqual(validateSessionForm(filledForm({ voltage: '12' })), {})
  assert.ok(validateSessionForm(filledForm({ dutId: NEW_DUT, voltage: '12' })).voltage)
})

test('session body', () => {
  assert.deepEqual(toSessionPayload(filledForm({ analyst: '  Analyst A ' }), 'DUT-1'), {
    name: 'Run 1',
    analyst: 'Analyst A',
    dut_id: 'DUT-1',
  })
})

test('the analyst name is required', () => {
  for (const analyst of ['', '   ']) {
    assert.equal(validateSessionForm(filledForm({ analyst })).analyst, 'Enter the analyst name.')
  }
  assert.ok(validateSessionForm(filledForm({ analyst: 'x'.repeat(101) })).analyst)
})

test('Backend errors become readable messages', () => {
  assert.equal(describeApiError({ detail: 'No configured nodes.' }, 409), 'No configured nodes.')
  assert.equal(
    describeApiError(
      { detail: [{ loc: ['body', 'voltage_v'], msg: 'Value error, voltage must be between 1.8 and 5.0 V, got 12' }] },
      422,
    ),
    'voltage_v: voltage must be between 1.8 and 5.0 V, got 12',
  )
  assert.equal(
    describeApiError(
      {
        detail: '1 of 2 node(s) did not accept the session info.',
        stage: 'session',
        nodes: [
          { node_id: 'pi-a', ok: true, error: null },
          { node_id: 'pi-b', ok: false, error: 'did not answer in time' },
        ],
      },
      502,
    ),
    '1 of 2 node(s) did not accept the session info. pi-b: did not answer in time',
  )
  assert.equal(describeApiError(null, 500), 'Request failed (HTTP 500)')
})
