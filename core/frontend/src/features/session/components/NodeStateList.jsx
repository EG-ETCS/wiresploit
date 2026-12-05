/**
 * Module: NodeStateList
 * Purpose: Each configured node with its state badge: Online -> Ready ->
 *          Recording, or Error with the node's reason.
 * Owner: Full Stack team
 */

const STATES = {
  online: { label: 'Online', badge: 'is-idle' },
  sending: { label: 'Sending…', badge: 'is-pending' },
  ready: { label: 'Ready', badge: 'is-ok' },
  recording: { label: 'Recording', badge: 'is-running' },
  error: { label: 'Error', badge: 'is-err' },
}

/**
 * @param {{
 *   nodes: {node_id: string, state: string, error: string|null}[],
 *   isSending?: boolean,
 * }} props isSending shows every node as "Sending…" while the info is on its way.
 */
export default function NodeStateList({ nodes, isSending = false }) {
  if (nodes.length === 0) {
    return (
      <div className="hint node-states-empty">
        No node is connected yet. That is fine: the session is saved, and each node gets it
        automatically when it connects. Capture can start once at least one node is ready.
      </div>
    )
  }

  return (
    <div className="node-states">
      <ul className="node-state-list" aria-live="polite">
        {nodes.map((node) => {
          const state = STATES[isSending ? 'sending' : node.state] || STATES.online
          return (
            <li key={node.node_id} className="node-state-row">
              <span className="mono node-state-id">{node.node_id}</span>
              <span className={`status-badge ${state.badge}`}>{state.label}</span>
              {!isSending && node.state === 'error' && node.error && (
                <span className="node-state-error">{node.error}</span>
              )}
            </li>
          )
        })}
      </ul>
      <div className="hint">
        Nodes that connect later get this session automatically. States come from the Core&apos;s
        commands; nodes do not report their own status yet.
      </div>
    </div>
  )
}

/** Short summary for the navbar, e.g. "2/2 ready". */
export function summarizeNodes(nodes, isCapturing) {
  if (nodes.length === 0) return { text: 'waiting for nodes', hasError: false }
  const goal = isCapturing ? 'recording' : 'ready'
  const done = nodes.filter((node) => node.state === goal).length
  const errors = nodes.filter((node) => node.state === 'error').length
  if (errors > 0) return { text: `${errors} node error${errors === 1 ? '' : 's'}`, hasError: true }
  return { text: `${done}/${nodes.length} ${goal}`, hasError: false }
}
