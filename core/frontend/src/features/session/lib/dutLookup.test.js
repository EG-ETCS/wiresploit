// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { classifyDutError } from './dutLookup.js'

test('a 404 means the DUT does not exist', () => {
  assert.equal(classifyDutError(Object.assign(new Error('DUT not found'), { status: 404 })), 'missing')
})

test('any other failure is an error, not a missing DUT', () => {
  assert.equal(classifyDutError(Object.assign(new Error('boom'), { status: 503 })), 'error')
  assert.equal(classifyDutError(new Error('Backend unreachable')), 'error')
  assert.equal(classifyDutError(null), 'error')
})
