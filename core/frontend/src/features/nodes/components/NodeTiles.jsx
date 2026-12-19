/**
 * Module: NodeTiles
 * Purpose: The Nodes page of the home screen. One tile per Node showing only
 *          its colour, its name and its state, centred in the page: one Node
 *          alone, two side by side, four as a 2 x 2 block, and so on. Click a
 *          paired Node to configure it. A Node that is not paired has no
 *          state yet, so its tile has the Identify and Pair buttons.
 * Owner: Full Stack team
 */
import { NODE_STATUS } from '../lib/nodeConfig.js'
import { groupNodes, ledHex } from '../lib/nodeList.js'
import TileGrid from '../../../shared/components/TileGrid.jsx'
import { LedDot } from './NodeList.jsx'

const STATUS_LABEL = { online: 'Online', ready: 'Ready', running: 'Running', unreachable: 'Unreachable' }
const STATUS_BADGE = { online: 'is-ok', ready: 'is-ok', running: 'is-running', unreachable: 'is-err' }

function Swatch({ node }) {
  if (ledHex(node.ledColor)) return <LedDot colorName={node.ledColor} />
  const isGone = node.status === NODE_STATUS.UNREACHABLE
  return (
    <span className="node-dot tile-swatch" style={{ background: isGone ? 'transparent' : node.config.color, borderColor: node.config.color }} />
  )
}

/**
 * @param {object} props
 * @param {object[]} props.nodes
 * @param {(nodeId: string) => void} props.onSelect
 * @param {(nodeId: string) => void} props.onIdentify
 * @param {(node: object) => void} props.onPair
 * @param {{nodeId: string, text: string} | null} [props.identifyNote]
 */
export default function NodeTiles({ nodes, onSelect, onIdentify, onPair, identifyNote = null }) {
  const { paired, notPaired } = groupNodes(nodes)
  const all = [...paired, ...notPaired]
  if (all.length === 0) return <p className="hint">No Nodes were returned by Core.</p>
  return (
    <TileGrid count={all.length}>
      {paired.map((node) => (
        <button key={node.id} type="button" onClick={() => onSelect(node.id)}
          className={'tile' + (node.status === NODE_STATUS.UNREACHABLE ? ' is-offline' : '')}>
          <span className="tile-head">
            <Swatch node={node} />
            <span className="tile-title mono">{node.config.name || node.id}</span>
          </span>
          <span className={`status-badge ${STATUS_BADGE[node.status]}`}>{STATUS_LABEL[node.status]}</span>
        </button>
      ))}
      {notPaired.map((node) => (
        <div key={node.id} className="tile tile-static">
          <span className="tile-head">
            <span className="node-dot tile-swatch" style={{ borderColor: 'var(--text-faint)' }} />
            <span className="tile-title mono">{node.config.name || node.id}</span>
          </span>
          <span className="status-badge is-pending">Not paired</span>
          <span className="tile-actions">
            <button type="button" className="btn" onClick={() => onIdentify(node.id)}>Identify</button>
            <button type="button" className="btn btn-primary" onClick={() => onPair(node)}>Pair</button>
          </span>
          {identifyNote?.nodeId === node.id && <span className="hint" role="status">{identifyNote.text}</span>}
        </div>
      ))}
    </TileGrid>
  )
}
