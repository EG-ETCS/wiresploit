import test from 'node:test'
import assert from 'node:assert/strict'
import { columnsFor } from './tileColumns.js'

test('1, 2 and 3 cards share one row', () => {
  assert.deepEqual([0, 1, 2, 3].map(columnsFor), [1, 1, 2, 3])
})

test('4 cards make a 2 x 2 block', () => {
  assert.equal(columnsFor(4), 2)
})

test('5 and 6 cards use 3 columns, more use 4', () => {
  assert.deepEqual([5, 6, 7, 12].map(columnsFor), [3, 3, 4, 4])
})
