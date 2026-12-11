/**
 * Module: virtualRows
 * Purpose: Which rows of a long table to draw. Only the rows in view, plus a
 *          margin above and below, are put in the page; spacers stand in for
 *          the rest, so scrolling stays smooth at any number of rows. Pure
 *          functions, no I/O.
 * Owner: Full Stack team
 */

export const DEFAULT_ROW_HEIGHT_PX = 28
export const OVERSCAN_ROWS = 30

/**
 * @param {object} view
 * @param {number} view.scrollTop Pixels scrolled from the top of the rows.
 * @param {number} view.viewportHeight Visible height in pixels.
 * @param {number} view.rowHeight Height of one row in pixels (all rows are equal).
 * @param {number} view.rowCount Number of rows.
 * @param {number} [view.overscan] Extra rows drawn above and below.
 * @returns {{start: number, end: number}} Rows [start, end) to draw.
 */
export function visibleRange({ scrollTop, viewportHeight, rowHeight, rowCount, overscan = OVERSCAN_ROWS }) {
  if (rowCount <= 0 || rowHeight <= 0) return { start: 0, end: 0 }
  const first = Math.floor(Math.max(0, scrollTop) / rowHeight)
  const inView = Math.ceil(Math.max(0, viewportHeight) / rowHeight) + 1
  const start = Math.min(rowCount, Math.max(0, first - overscan))
  const end = Math.min(rowCount, first + inView + overscan)
  return { start, end: Math.max(start, end) }
}

/**
 * How far the rows moved when the list changed at its top, so the view can
 * stay on the same rows: positive when rows were added above, negative when
 * rows were dropped from above, 0 when the top did not change or cannot be
 * matched.
 * @param {object[]} previousRows Rows before the change, each with an id.
 * @param {object[]} rows Rows after the change.
 * @returns {number} Rows to move the scroll position by.
 */
export function topShift(previousRows, rows) {
  if (previousRows.length === 0 || rows.length === 0) return 0
  const oldFirst = String(previousRows[0].id)
  const newFirst = String(rows[0].id)
  if (oldFirst === newFirst) return 0
  const added = rows.findIndex((row) => String(row.id) === oldFirst)
  if (added > 0) return added
  const dropped = previousRows.findIndex((row) => String(row.id) === newFirst)
  if (dropped > 0) return -dropped
  return 0
}
