import test from 'node:test'
import assert from 'node:assert/strict'
import { SECTION, readPlace, writePlace } from './place.js'

function fakeStorage(initial = {}) {
  const data = { ...initial }
  return { getItem: (key) => data[key] ?? null, setItem: (key, value) => { data[key] = value } }
}

test('nothing saved: the welcome page', () => {
  assert.deepEqual(readPlace(fakeStorage()), { section: SECTION.WELCOME, dut: null, isMain: false })
})

test('a written place is read back, and a change keeps the other parts', () => {
  const storage = fakeStorage()
  writePlace({ section: SECTION.DUT_DETAILS, dut: { dut_id: 'DUT-1', name: 'x' } }, storage)
  writePlace({ isMain: true }, storage)
  const place = readPlace(storage)
  assert.equal(place.section, SECTION.DUT_DETAILS)
  assert.equal(place.dut.dut_id, 'DUT-1')
  assert.equal(place.isMain, true)
})

test('DUT details without a DUT fall back to the DUTs page', () => {
  const storage = fakeStorage()
  writePlace({ section: SECTION.DUT_DETAILS }, storage)
  assert.equal(readPlace(storage).section, SECTION.DUTS)
})

test('unknown sections, broken JSON and no storage give the welcome page', () => {
  assert.equal(readPlace(fakeStorage({ 'wiresploit.home.place': '{"section":"nope"}' })).section, SECTION.WELCOME)
  assert.equal(readPlace(fakeStorage({ 'wiresploit.home.place': '{oops' })).section, SECTION.WELCOME)
  assert.equal(readPlace(null).section, SECTION.WELCOME)
})
