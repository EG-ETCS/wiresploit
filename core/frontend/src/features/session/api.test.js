/**
 * Module: api.test
 * Purpose: Tests for the export URL helper of the session API.
 * Owner: Full Stack team
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { sessionExportUrl } from './api.js'

test('sessionExportUrl points at the Backend export of that session', () => {
  assert.equal(sessionExportUrl('S-1a2b'), '/api/sessions/S-1a2b/export')
})

test('sessionExportUrl encodes the session ID', () => {
  assert.equal(sessionExportUrl('a/b c'), '/api/sessions/a%2Fb%20c/export')
})
