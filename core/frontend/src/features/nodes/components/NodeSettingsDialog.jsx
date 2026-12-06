/**
 * Module: NodeSettingsDialog
 * Purpose: Give every detected node a role (Capture or Snapshot) and a
 *          short description in one step.
 * Owner: Full Stack team
 */
import { useState } from 'react'
import NodeDialog from './NodeDialog.jsx'
import { DESCRIPTION_MAX_CHARS, NODE_ROLES } from '../lib/nodeConfig.js'

/**
 * @param {object} props
 * @param {object[]} props.nodes
 * @param {boolean} props.isScanning
 * @param {() => void} props.onRescan
 * @param {(changes: Record<string, {role: string, description: string}>) => void} props.onApply
 * @param {() => void} props.onClose
 */
export default function NodeSettingsDialog({ nodes, isScanning, isSessionRunning = false, onRescan, onApply, onClose }) {
  const [draft, setDraft] = useState(() =>
    Object.fromEntries(nodes.map((node) => [node.id, { role: node.role, description: node.config.description }])),
  )

  const countRole = (role) => nodes.filter((node) => (draft[node.id]?.role ?? NODE_ROLES.NONE) === role).length
  const unassigned = countRole(NODE_ROLES.NONE)
  const update = (nodeId, patch) => setDraft((previous) => ({ ...previous, [nodeId]: { ...previous[nodeId], ...patch } }))

  const handleApply = () => {
    onApply(draft)
    onClose()
  }

  return (
    <NodeDialog
      title="Node settings"
      subtitle={`${nodes.length} nodes detected on the Brain · give each one a role, then set it up`}
      onClose={onClose}
      footer={
        <>
          <span className="modal-note">{unassigned} {unassigned === 1 ? 'node' : 'nodes'} without a role will stay idle</span>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" onClick={handleApply} disabled={isSessionRunning}>Apply roles</button>
        </>
      }
    >
      {isSessionRunning && <div className="hint" role="status">
        A session is running. Node settings are locked until the session stops.
      </div>}
      <div className="role-summary">
        <span className="stat-pill"><b>{countRole(NODE_ROLES.CAPTURE)}</b> Capture</span>
        <span className="stat-pill"><b>{countRole(NODE_ROLES.SNAPSHOT)}</b> Snapshot</span>
        <span className="stat-pill"><b>{unassigned}</b> Unassigned</span>
        <button className="btn" style={{ marginLeft: 'auto' }} onClick={onRescan} disabled={isScanning || isSessionRunning}>
          {isScanning ? 'Scanning…' : 'Rescan'}
        </button>
      </div>

      {nodes.map((node) => {
        const entry = draft[node.id]
        return (
          <section key={node.id} className="role-row" style={{ '--node-color': node.config.color }}>
            <div className="role-row-head">
              <div>
                <div className="node-name">{node.config.name || node.id}</div>
                <div className="node-line">{node.port} · {node.link} · fw {node.firmware}</div>
              </div>
              <div className="segmented" role="group" aria-label={`Role of ${node.id}`}>
                {[NODE_ROLES.CAPTURE, NODE_ROLES.SNAPSHOT].map((role) => (
                  <button
                    key={role}
                    className={entry.role === role ? 'is-active' : ''}
                    aria-pressed={entry.role === role}
                    disabled={isSessionRunning}
                    onClick={() => update(node.id, { role: entry.role === role ? NODE_ROLES.NONE : role })}
                  >
                    {role === NODE_ROLES.CAPTURE ? 'Capture' : 'Snapshot'}
                  </button>
                ))}
              </div>
              <span className="node-line">{entry.role === NODE_ROLES.NONE ? 'no role' : entry.role}</span>
            </div>
            <div className="role-row-desc">
              <label htmlFor={`desc-${node.id}`}>Description</label>
              <input
                id={`desc-${node.id}`}
                className="input"
                maxLength={DESCRIPTION_MAX_CHARS}
                disabled={isSessionRunning}
                placeholder="What this node does, e.g. taps the debug UART on header J4"
                value={entry.description}
                onChange={(event) => update(node.id, { description: event.target.value })}
              />
              <span className="node-line">{entry.description.length}/{DESCRIPTION_MAX_CHARS}</span>
            </div>
          </section>
        )
      })}
    </NodeDialog>
  )
}
