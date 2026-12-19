/**
 * Module: theme.test
 * Purpose: Tests for choosing the first theme.
 * Owner: Full Stack team
 */
import test from 'node:test'
import assert from 'node:assert/strict'
import { initialTheme } from './theme.js'

test('a saved choice wins', () => {
  assert.equal(initialTheme('dark', false), 'dark')
  assert.equal(initialTheme('light', true), 'light')
})

test('with no saved choice the system setting decides, light by default', () => {
  assert.equal(initialTheme(null, true), 'dark')
  assert.equal(initialTheme(null, false), 'light')
  assert.equal(initialTheme('purple', false), 'light')
})
