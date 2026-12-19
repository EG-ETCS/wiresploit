/**
 * Module: NodesSidebar
 * Purpose: The Nodes side panel on the left of the app. It stays in place
 *          when the analyst switches tabs, can be hidden, and is resized by
 *          dragging its right edge. Owns the node list and the Node settings
 *          dialog, which the gear and a click on a Node open.
 * Owner: Full Stack team
 */
import { useEffect, useRef, useState } from 'react'
import NodeList from './NodeList.jsx'
import NodeTiles from './NodeTiles.jsx'
import NodeSettingsDialog from './NodeSettingsDialog.jsx'
import PairNodeDialog from './PairNodeDialog.jsx'
import { useNodes } from '../hooks/useNodes.js'
import { Icon } from '../../../shared/components/Icons.jsx'
import { useResizable } from '../../../shared/hooks/useResizable.js'
import { NODE_STATUS } from '../lib/nodeConfig.js'
import { identifyErrorText } from '../lib/pairingCode.js'
import '../nodes.css'

const HIDDEN_KEY = 'wiresploit.nodes.hidden'
const MIN_WIDTH_PX = 220
const MAX_WIDTH_PX = 560
const NARROW_SCREEN_PX = 760

function readHidden() {
  try {
    const stored = localStorage.getItem(HIDDEN_KEY)
    if (stored !== null) return stored === '1'
  } catch {
    // Storage can be blocked; fall back to the screen size.
  }
  return window.innerWidth < NARROW_SCREEN_PX
}

/**
 * @param {object} props
 * @param {boolean} [props.asPage] Fill the page (home screen) instead of the side panel.
 */
export default function NodesSidebar({ asPage = false }) {
  const { nodes, isScanning, error, rescan, saveNode, pairNode, identifyNode, forgetNode } = useNodes()
  const [isHidden, setIsHidden] = useState(readHidden)
  const [selectedId, setSelectedId] = useState(null)
  // undefined: closed; null: open on the first Node; an id: open on that Node.
  const [dialogFor, setDialogFor] = useState(undefined)
  // The not paired Node being paired, or null.
  const [pairFor, setPairFor] = useState(null)
  const [identifyNote, setIdentifyNote] = useState(null)
  const width = useResizable({ axis: 'x', min: MIN_WIDTH_PX, max: MAX_WIDTH_PX, storageKey: 'wiresploit.nodes.width' })

  const setHidden = (hidden) => {
    setIsHidden(hidden)
    try {
      localStorage.setItem(HIDDEN_KEY, hidden ? '1' : '0')
    } catch {
      // Not saved; the panel keeps its state until the page reloads.
    }
  }

  const selectNode = (nodeId) => {
    setSelectedId(nodeId)
    setDialogFor(nodeId)
  }
  // Ask the Node to show its colour on its LED for 5 s. The note belongs to
  // that Node, goes away after 5 s and is replaced by the next Identify.
  const identifyTimer = useRef(null)
  useEffect(() => () => window.clearTimeout(identifyTimer.current), [])
  const identify = async (nodeId) => {
    window.clearTimeout(identifyTimer.current)
    setIdentifyNote(null)
    const node = nodes.find((entry) => entry.id === nodeId)
    const name = node?.config.name || nodeId
    let text
    try {
      const result = await identifyNode(nodeId)
      text = `The LED on ${name} shows ${result?.color ?? 'its colour'} for ${result?.seconds ?? 5} s.`
    } catch (cause) {
      text = identifyErrorText(cause?.status)
    }
    setIdentifyNote({ nodeId, text })
    identifyTimer.current = window.setTimeout(() => setIdentifyNote(null), 5000)
  }
  const isSessionRunning = nodes.some((node) => node.status === NODE_STATUS.RUNNING)

  const body = (
    <div className="nodes-sidebar-body">
      {error && <p className="hint" role="alert">Could not load nodes: {error}</p>}
      {!error && isScanning && nodes.length === 0 && <p className="hint">Loading nodes from Core…</p>}
      <NodeList nodes={nodes} selectedId={selectedId} onSelect={selectNode}
        onIdentify={identify} onPair={setPairFor} identifyNote={identifyNote} />
    </div>
  )

  return (
    <>
      {asPage ? (
        <section className="home-page" aria-label="Nodes">
          <header className="home-page-head">
            <h2 className="home-page-title">Nodes</h2>
            <button className="btn btn-icon" aria-label="Node settings" title="Node settings" onClick={() => setDialogFor(null)}><Icon name="gear" /></button>
          </header>
          <div className="home-page-body is-top-left">
            {error && <p className="hint" role="alert">Could not load nodes: {error}</p>}
            {!error && isScanning && nodes.length === 0 && <p className="hint">Loading nodes from Core…</p>}
            {!error && (!isScanning || nodes.length > 0) && (
              <NodeTiles nodes={nodes} onSelect={selectNode} onIdentify={identify} onPair={setPairFor} onUnpair={forgetNode}
                identifyNote={identifyNote} />
            )}
          </div>
        </section>
      ) : isHidden ? (
        <div className="nodes-rail">
          <button className="btn btn-icon" aria-label="Show nodes panel" title="Show nodes panel" onClick={() => setHidden(false)}>»</button>
          <span className="nodes-rail-label">Nodes · {nodes.length}</span>
        </div>
      ) : (
        <>
          <aside
            className="nodes-sidebar"
            aria-label="Nodes"
            ref={width.targetRef}
            style={width.size === null ? undefined : { width: `${width.size}px` }}
          >
            <div className="nodes-sidebar-head">
              <h3>Nodes</h3>
              <button className="btn btn-icon" aria-label="Node settings" title="Node settings" onClick={() => setDialogFor(null)}><Icon name="gear" /></button>
              <button className="btn btn-icon" aria-label="Hide nodes panel" title="Hide nodes panel" onClick={() => setHidden(true)}>«</button>
            </div>
            {body}
          </aside>
          <div {...width.handleProps} aria-label="Resize nodes panel" />
        </>
      )}

      {dialogFor !== undefined && (
        <NodeSettingsDialog
          nodes={nodes}
          initialId={dialogFor}
          isScanning={isScanning}
          isSessionRunning={isSessionRunning}
          onRescan={rescan}
          onSave={saveNode}
          onIdentify={identify}
          onPair={setPairFor}
          onForget={forgetNode}
          identifyNote={identifyNote}
          onClose={() => setDialogFor(undefined)}
        />
      )}

      {pairFor && (
        <PairNodeDialog node={pairFor} onPair={pairNode} onClose={() => setPairFor(null)} />
      )}
    </>
  )
}
