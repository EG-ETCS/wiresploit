/**
 * Module: TileGrid
 * Purpose: Lays out cards centred in the page. 1, 2 or 3 cards share one row;
 *          4 make a 2 x 2 block; 5 or 6 use 3 columns; more use 4. A short
 *          last row stays centred.
 * Owner: Full Stack team
 */
import { columnsFor } from '../lib/tileColumns.js'

/**
 * @param {object} props
 * @param {number} props.count Number of cards.
 * @param {React.ReactNode} props.children The cards.
 */
export default function TileGrid({ count, children }) {
  return (
    <div className="tile-grid" style={{ '--cols': columnsFor(count) }}>
      {children}
    </div>
  )
}
