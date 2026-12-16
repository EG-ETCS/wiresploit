import assert from 'node:assert/strict'
import { test } from 'node:test'
import { identifyErrorText, isCompleteCode, normalizeCode, pairErrorText } from './pairingCode.js'

test('normalizeCode upper-cases, drops spaces and adds the dash', () => {
  assert.equal(normalizeCode(' abcde fgh23 '), 'ABCDE-FGH23')
  assert.equal(normalizeCode('abcde-fgh23'), 'ABCDE-FGH23')
  assert.equal(normalizeCode('ABCDEFGH23'), 'ABCDE-FGH23')
})

test('normalizeCode gives an empty string for an incomplete or invalid code', () => {
  assert.equal(normalizeCode('abc'), '')
  assert.equal(normalizeCode(''), '')
  assert.equal(normalizeCode('ABCDE-FGH2'), '')
  assert.equal(normalizeCode('ABCDE-FGH234'), '')
  assert.equal(normalizeCode('ABCDE-FGH10'), '')
  assert.equal(normalizeCode('ABCDE-FGH2!'), '')
})

test('isCompleteCode', () => {
  assert.equal(isCompleteCode('abcde fgh23'), true)
  assert.equal(isCompleteCode('abcde'), false)
})

test('pairErrorText maps the Core statuses', () => {
  assert.equal(pairErrorText(403), 'That code does not match this Node.')
  assert.equal(pairErrorText(409), 'This Node is paired with another Core. Reset it on the Node first.')
  assert.equal(pairErrorText(404), 'This Node is no longer announcing. Check it is on and on this network.')
  assert.equal(pairErrorText(502), 'Could not reach this Node. Check it is on and try again.')
  assert.equal(pairErrorText(500), 'Pairing failed. Try again.')
})

test('identifyErrorText maps 404 and 502 and hides other statuses', () => {
  assert.equal(identifyErrorText(404), 'This Node is no longer announcing. Check it is on and on this network.')
  assert.equal(identifyErrorText(502), 'Could not reach this Node. Check it is on and try again.')
  assert.equal(identifyErrorText(500), 'Could not identify this Node. Try again.')
  assert.equal(identifyErrorText(undefined), 'Could not identify this Node. Try again.')
})
