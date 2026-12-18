import test from 'node:test'
import assert from 'node:assert/strict'
import { sessionFolderName, toSafeName } from './sessionFolder.js'

test('characters Windows does not allow in a folder name are replaced', () => {
  assert.equal(toSafeName('Door: test/1?'), 'Door_ test_1_')
})

test('a name that is empty or only dots becomes "session"', () => {
  assert.equal(toSafeName('  ...'), 'session')
  assert.equal(toSafeName(undefined), 'session')
})

test('the folder name holds the session name and its ID', () => {
  assert.equal(sessionFolderName({ name: 'Smart lock', session_id: 'S-1a2b' }), 'Smart lock_S-1a2b')
})
