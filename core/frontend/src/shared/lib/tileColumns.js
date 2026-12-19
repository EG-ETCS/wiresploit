/**
 * Module: tileColumns
 * Purpose: How many cards share one row on the home pages. Pure function.
 * Owner: Full Stack team
 */

/**
 * 1, 2 or 3 cards share one row; 4 make a 2 x 2 block; 5 or 6 use 3 columns;
 * more use 4.
 * @param {number} count Number of cards.
 * @returns {number}
 */
export function columnsFor(count) {
  if (count <= 3) return Math.max(count, 1)
  if (count === 4) return 2
  if (count <= 6) return 3
  return 4
}
