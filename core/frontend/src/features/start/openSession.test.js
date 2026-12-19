// Run: npm test   (Node's built-in test runner, no extra dependencies)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { closeThenSetup, newSessionPrompt, openSessionStrip } from './openSession.js'

test('no strip when no session is open', () => {
  assert.equal(openSessionStrip(null), null)
})

test('the strip names the open session and its state', () => {
  assert.deepEqual(openSessionStrip({ name: 'Smart lock UART', status: 'configured' }), { name: 'Smart lock UART', stateLabel: 'Ready' })
  assert.deepEqual(openSessionStrip({ name: 'X', status: 'running' }), { name: 'X', stateLabel: 'Running' })
})

test('New session asks first while a session is open', () => {
  assert.equal(newSessionPrompt({ name: 'Smart lock UART', status: 'configured' }),
    'Smart lock UART is still open. Close it and set up a new session?')
  assert.equal(newSessionPrompt(null), null)
})

test('the setup opens only after Close succeeds', async () => {
  const calls = []
  const ok = await closeThenSetup({ current: { session_id: 'S-1' }, closeSession: async (id) => calls.push(id), refresh: async () => { calls.push('refresh'); return { session: null } } })
  assert.deepEqual(ok, { ok: true })
  assert.deepEqual(calls, ['S-1', 'refresh'])
})

test('a failed Close keeps the setup closed and says why', async () => {
  const result = await closeThenSetup({ current: { session_id: 'S-1' }, closeSession: async () => { throw new Error('Session S-1 is recording') }, refresh: async () => {} })
  assert.deepEqual(result, { ok: false, error: 'Session S-1 is recording' })
})

test('a Close that does not throw but leaves the session open is a failure', async () => {
  const same = { session_id: 'S-1', name: 'Smart lock UART' }
  const result = await closeThenSetup({ current: same, closeSession: async () => {}, refresh: async () => ({ session: same }) })
  assert.deepEqual(result, { ok: false, error: 'Session Smart lock UART could not be closed.' })
  const withError = await closeThenSetup({ current: same, closeSession: async () => {}, refresh: async () => ({ session: same }), getCaptureError: () => 'Backend refused' })
  assert.deepEqual(withError, { ok: false, error: 'Backend refused' })
})

test('a failed refresh is not proof the session closed', async () => {
  const result = await closeThenSetup({ current: { session_id: 'S-1', name: 'X' }, closeSession: async () => {}, refresh: async () => null })
  assert.equal(result.ok, false)
})

test('no open session needs no Close', async () => {
  assert.deepEqual(await closeThenSetup({ current: null, closeSession: async () => {}, refresh: async () => null }), { ok: true })
})
