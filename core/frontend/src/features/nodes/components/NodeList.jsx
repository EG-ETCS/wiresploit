/**
 * Module: NodeList
 * Purpose: The paired nodes as cards (a colour dot shows the colour of the
 *          Node's LED) and the Not paired group, where each Node can be
 *          identified and paired. Click a node to configure it.
 * Owner: Full Stack team
 */
import { NODE_ROLES, NODE_STATUS } from '../lib/nodeConfig.js'
import { groupNodes, ledHex, nodeColor } from '../lib/nodeList.js'

const STATUS_LABEL = { online: 'Online', ready: 'Ready', running: 'Running', unreachable: 'Unreachable' }
const STATUS_BADGE = { online: 'is-ok', ready: 'is-ok', running: 'is-running', unreachable: 'is-err' }

function describeNode(node) {
  if (node.status === NODE_STATUS.UNREACHABLE) return node.statusNote ?? 'Not reachable'
  if (node.status === NODE_STATUS.READY) return 'Session open, ready to capture'
  if (node.status === NODE_STATUS.RUNNING) return 'Capture running'
  if (node.role === NODE_ROLES.NONE) return 'Connected, no role yet'
  return node.config.description || (node.role === NODE_ROLES.CAPTURE ? 'Capture node' : 'Snapshot node')
}

/**
 * The Node's LED colour as a dot. The 1 px ring keeps yellow and white
 * visible on a light background.
 */
export function LedDot({ colorName }) {
  const hex = ledHex(colorName)
  if (!hex) return null
  return <span className="led-dot" style={{ background: hex }} title={`LED ${colorName}`} aria-hidden="true" />
}

/**
 * @param {object} props
 * @param {object[]} props.nodes
 * @param {string | null} props.selectedId
 * @param {(nodeId: string) => void} props.onSelect
 * @param {(nodeId: string) => void} props.onIdentify
 * @param {(node: object) => void} props.onPair
 * @param {{nodeId: string, text: string} | null} [props.identifyNote] Message about the last Identify, shown with its Node.
 */
export default function NodeList({ nodes, selectedId, onSelect, onIdentify, onPair, identifyNote = null }) {
  const { paired, notPaired } = groupNodes(nodes)
  return (
    <div className="node-cards">
      {paired.map((node) => (
        <button
          key={node.id}
          className={'node-card' + (node.id === selectedId ? ' is-selected' : '') + (node.status === NODE_STATUS.UNREACHABLE ? ' is-offline' : '')}
          onClick={() => onSelect(node.id)}
        >
          <span className="node-card-top">
            {ledHex(node.ledColor)
              ? <LedDot colorName={node.ledColor} />
              : <span className="node-dot" style={{ background: node.status === NODE_STATUS.UNREACHABLE ? 'transparent' : nodeColor(node), borderColor: nodeColor(node) }} />}
            <span className="node-name">{node.config.name || node.id}</span>
            <span className={`status-badge ${STATUS_BADGE[node.status]}`}>{STATUS_LABEL[node.status]}</span>
          </span>
          <span className="node-line">{describeNode(node)}</span>
          {node.task && <span className="node-line">{node.task}</span>}
          <span className="node-line">{node.port} · fw {node.firmware}</span>
        </button>
      ))}
      {nodes.length === 0 && <p className="hint">No configured nodes were returned by the Core.</p>}
      {notPaired.length > 0 && (
        <section className="node-unpaired" aria-label="Not paired">
          <h4 className="node-group">Not paired <span className="mono">{notPaired.length}</span></h4>
          {notPaired.map((node) => (
            <div key={node.id} className="node-card node-card-static">
              <span className="node-card-top">
                <span className="node-name">{node.config.name || node.id}</span>
              </span>
              <span className="node-line">{node.address || node.port}</span>
              <span className="node-actions">
                <button type="button" className="btn" onClick={() => onIdentify(node.id)}>Identify</button>
                <button type="button" className="btn btn-primary" onClick={() => onPair(node)}>Pair</button>
              </span>
              {identifyNote?.nodeId === node.id && <span className="node-line" role="status">{identifyNote.text}</span>}
            </div>
          ))}
        </section>
      )}
      <p className="hint">Click a node to configure it or see its details.</p>
    </div>
  )
}
