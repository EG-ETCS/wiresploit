/**
 * Module: NodeTiles
 * Purpose: The Nodes page of the home screen. One card per Node, in a grid
 *          from the top left. A paired card shows the Node's colour with a
 *          status light, its name and state, when it last reported, its
 *          address and its session, and has Identify and Unpair. Click the
 *          card to configure the Node. A Node that is not paired has the
 *          Identify and Pair buttons.
 * Owner: Full Stack team
 */
import { useState } from 'react'
import { useAppContext } from '../../../app/AppContext.jsx'
import { useNow } from '../../../shared/hooks/useNow.js'
import TileGrid from '../../../shared/components/TileGrid.jsx'
import { NODE_STATUS } from '../lib/nodeConfig.js'
import { formatLastReport, groupNodes, nodeColor, sessionNameFor, stateLabel } from '../lib/nodeList.js'
import UnpairDialog from './UnpairDialog.jsx'

const NO_VALUE = '—'
const LIGHT = { online: 'var(--status-ok)', ready: 'var(--status-ok)', running: 'var(--text)', unreachable: 'var(--status-err)' }

function Facts({ rows }) {
  return (
    <dl className="tile-facts">
      {rows.map(([label, value]) => (
        <div key={label}><dt>{label}</dt><dd className="mono">{value}</dd></div>
      ))}
    </dl>
  )
}

function PairedCard({ node, now, sessionName, note, onSelect, onIdentify, onUnpair }) {
  const isGone = node.status === NODE_STATUS.UNREACHABLE
  const isRunning = node.status === NODE_STATUS.RUNNING
  const color = nodeColor(node)
  const stop = (action) => (event) => { event.stopPropagation(); action() }
  return (
    <div className="tile-node-wrap">
      <div role="button" tabIndex={0} className={'tile tile-node' + (isGone ? ' is-offline' : '')}
        onClick={() => onSelect(node.id)}
        onKeyDown={(event) => {
          if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) {
            event.preventDefault()
            onSelect(node.id)
          }
        }}>
        <span className="tile-head">
          <span className="node-mark" aria-hidden="true">
            <span className="node-mark-dot" style={{ background: isGone ? 'transparent' : color, borderColor: color }} />
            <span className="node-mark-light" style={{ background: LIGHT[node.status] }} />
          </span>
          <span className="node-title-block">
            <span className="tile-title mono">{node.config.name || node.id}</span>
            <span className="node-state" style={{ color: LIGHT[node.status] }}>{stateLabel(node)}</span>
          </span>
        </span>
        <Facts rows={[
          ['Last report', formatLastReport(node.lastSeen, now)],
          ['Address', node.address || NO_VALUE],
          ['Session', sessionName],
        ]} />
        <span className="tile-actions">
          <button type="button" className="btn" onClick={stop(() => onIdentify(node.id))}>Identify</button>
          <button type="button" className="btn btn-danger" disabled={isRunning}
            title={isRunning ? 'Stop capture to unpair' : undefined} onClick={stop(() => onUnpair(node))}>
            Unpair
          </button>
        </span>
      </div>
      {note && <span className="hint" role="status">{note}</span>}
    </div>
  )
}

/**
 * @param {object} props
 * @param {object[]} props.nodes
 * @param {(nodeId: string) => void} props.onSelect
 * @param {(nodeId: string) => void} props.onIdentify
 * @param {(node: object) => void} props.onPair
 * @param {(nodeId: string) => Promise<unknown>} props.onUnpair useNodes().forgetNode.
 * @param {{nodeId: string, text: string} | null} [props.identifyNote]
 */
export default function NodeTiles({ nodes, onSelect, onIdentify, onPair, onUnpair, identifyNote = null }) {
  const { session } = useAppContext()
  const now = useNow(1000)
  const [unpairing, setUnpairing] = useState(null)
  const { paired, notPaired } = groupNodes(nodes)
  if (paired.length + notPaired.length === 0) return <p className="hint">No Nodes were returned by Core.</p>
  const noteFor = (node) => (identifyNote?.nodeId === node.id ? identifyNote.text : null)
  return (
    <>
      <TileGrid>
        <h3 className="group-heading">{`Paired · ${paired.length}`}</h3>
        {paired.map((node) => (
          <PairedCard key={node.id} node={node} now={now} note={noteFor(node)}
            sessionName={sessionNameFor(node, session.nodes, session.current)}
            onSelect={onSelect} onIdentify={onIdentify} onUnpair={setUnpairing} />
        ))}
        {notPaired.length > 0 && <h3 className="group-heading">{`Found on the network · ${notPaired.length}`}</h3>}
        {notPaired.map((node) => (
          <div key={node.id} className="tile-node-wrap">
            <div className="tile tile-node tile-static">
              <span className="tile-head">
                <span className="node-mark" aria-hidden="true">
                  <span className="node-mark-dot is-unpaired" style={{ borderColor: 'var(--text-faint)' }} />
                </span>
                <span className="node-title-block">
                  <span className="tile-title mono">{node.config.name || node.id}</span>
                  <span className="node-state" style={{ color: 'var(--text-dim)' }}>Not paired</span>
                </span>
              </span>
              <Facts rows={[['Address', node.address || NO_VALUE]]} />
              <span className="tile-actions">
                <button type="button" className="btn" onClick={() => onIdentify(node.id)}>Identify</button>
                <button type="button" className="btn btn-primary" onClick={() => onPair(node)}>Pair</button>
              </span>
            </div>
            {noteFor(node) && <span className="hint" role="status">{noteFor(node)}</span>}
          </div>
        ))}
      </TileGrid>
      {unpairing && (
        <UnpairDialog name={unpairing.config.name || unpairing.id} onClose={() => setUnpairing(null)}
          onConfirm={() => onUnpair(unpairing.id)} />
      )}
    </>
  )
}
