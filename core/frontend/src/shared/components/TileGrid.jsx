/**
 * Module: TileGrid
 * Purpose: Lays out cards in a grid that starts at the top left of the page
 *          and fills each row with as many cards as fit.
 * Owner: Full Stack team
 */

/**
 * @param {object} props
 * @param {React.ReactNode} props.children The cards.
 */
export default function TileGrid({ children }) {
  return <div className="tile-grid">{children}</div>
}
