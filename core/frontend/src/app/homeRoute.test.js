// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ROUTE, parentRoute, parseRoute, resolveStartRoute, routeHash } from './homeRoute.js'

test('each page has its own address', () => {
  assert.equal(routeHash({ name: ROUTE.NODES }), '#/nodes')
  assert.equal(routeHash({ name: ROUTE.DUT_DETAILS, dutId: 'DUT-80b1' }), '#/duts/DUT-80b1')
  assert.equal(routeHash({ name: ROUTE.WELCOME }), '#/')
  assert.equal(routeHash({ name: ROUTE.SESSION }), '#/session')
})

test('addresses read back to the same page', () => {
  assert.deepEqual(parseRoute('#/duts/DUT-80b1'), { name: ROUTE.DUT_DETAILS, dutId: 'DUT-80b1' })
  assert.deepEqual(parseRoute('#/new-session'), { name: ROUTE.NEW_SESSION, dutId: null })
  assert.deepEqual(parseRoute(''), { name: ROUTE.WELCOME, dutId: null })
  assert.deepEqual(parseRoute('#/nonsense'), { name: ROUTE.WELCOME, dutId: null })
  assert.deepEqual(parseRoute('#/duts/bad id!'), { name: ROUTE.DUTS, dutId: null })
})

test('a DUT page goes up to the DUTs, other pages to the welcome page', () => {
  assert.equal(parentRoute({ name: ROUTE.DUT_DETAILS, dutId: 'D' }).name, ROUTE.DUTS)
  assert.equal(parentRoute({ name: ROUTE.SETTINGS }).name, ROUTE.WELCOME)
})

test('a recording always opens the session screen', () => {
  assert.equal(resolveStartRoute({ name: ROUTE.NODES }, { isRecording: true, hasOpenSession: true, hasStoredTab: false }).name, ROUTE.SESSION)
})

test('the session screen with nothing to show falls back to home', () => {
  assert.equal(resolveStartRoute({ name: ROUTE.SESSION }, { isRecording: false, hasOpenSession: false, hasStoredTab: false }).name, ROUTE.WELCOME)
  assert.equal(resolveStartRoute({ name: ROUTE.SESSION }, { isRecording: false, hasOpenSession: false, hasStoredTab: true }).name, ROUTE.SESSION)
})
