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
  unreachable: { label: 'Unreachable', badge: 'is-err' },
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
        No node is connected yet. The session can be opened now; a node that misses its
        heartbeat must reconnect before it can join a newly opened session.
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
        Ready means the session is open and Capture is stopped. Stopping Capture returns the
        Node to Ready; closing the session returns it to Online. An Unreachable Node must join
        a new session after it reconnects.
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
  const unreachable = nodes.filter((node) => node.state === 'unreachable').length
  if (unreachable > 0) {
    return { text: `${unreachable} node${unreachable === 1 ? '' : 's'} unreachable`, hasError: true }
  }
  if (errors > 0) return { text: `${errors} node error${errors === 1 ? '' : 's'}`, hasError: true }
  return { text: `${done}/${nodes.length} ${goal}`, hasError: false }
}
