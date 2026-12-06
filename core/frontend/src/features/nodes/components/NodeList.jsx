/**
 * Module: NodeList
 * Purpose: The detected nodes as cards. Click a node to configure it.
 * Owner: Full Stack team
 */
import { NODE_ROLES, NODE_STATUS, summarizeConfig } from '../lib/nodeConfig.js'

const STATUS_LABEL = { online: 'Online', running: 'Running', unreachable: 'Unreachable' }
const STATUS_BADGE = { online: 'is-ok', running: 'is-running', unreachable: 'is-err' }

function describeNode(node) {
  if (node.status === NODE_STATUS.UNREACHABLE) return node.statusNote ?? 'Not reachable'
  if (node.role === NODE_ROLES.NONE) return 'Connected, no role yet'
  return node.config.description || (node.role === NODE_ROLES.CAPTURE ? 'Capture node' : 'Snapshot node')
}

/**
 * @param {object} props
 * @param {object[]} props.nodes
 * @param {string | null} props.selectedId
 * @param {(nodeId: string) => void} props.onSelect
 */
export default function NodeList({ nodes, selectedId, onSelect }) {
  return (
    <div className="node-cards">
      {nodes.map((node) => (
        <button
          key={node.id}
          className={'node-card' + (node.id === selectedId ? ' is-selected' : '') + (node.status === NODE_STATUS.UNREACHABLE ? ' is-offline' : '')}
          onClick={() => onSelect(node.id)}
        >
          <span className="node-card-top">
            <span className="node-dot" style={{ background: node.status === NODE_STATUS.UNREACHABLE ? 'transparent' : node.config.color, borderColor: node.config.color }} />
            <span className="node-name">{node.config.name || node.id}</span>
            <span className={`status-badge ${STATUS_BADGE[node.status]}`}>{STATUS_LABEL[node.status]}</span>
          </span>
          <span className="node-line">{describeNode(node)}</span>
          {node.task && <span className="node-line">{node.task}</span>}
          <span className="node-line node-summary">{summarizeConfig(node.config)}</span>
          <span className="node-line">{node.port} · fw {node.firmware}</span>
        </button>
      ))}
      <p className="hint">Click a node to configure it or see its details.</p>
    </div>
  )
}
