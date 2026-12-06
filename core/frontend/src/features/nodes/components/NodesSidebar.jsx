/**
 * Module: NodesSidebar
 * Purpose: The Nodes side panel on the left of the app. It stays in place
 *          when the analyst switches tabs, can be hidden, and is resized by
 *          dragging its right edge. Owns the node list and its dialogs.
 * Owner: Full Stack team
 */
import { useState } from 'react'
import NodeList from './NodeList.jsx'
import NodeSettingsDialog from './NodeSettingsDialog.jsx'
import NodeConfigureDialog from './NodeConfigureDialog.jsx'
import { useNodes } from '../hooks/useNodes.js'
import { useResizable } from '../../../shared/hooks/useResizable.js'
import { NODE_STATUS } from '../lib/nodeConfig.js'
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

export default function NodesSidebar() {
  const { nodes, isScanning, error, rescan, applyRoles, saveNodeConfig } = useNodes()
  const [isHidden, setIsHidden] = useState(readHidden)
  const [selectedId, setSelectedId] = useState(null)
  const [isSettingsOpen, setIsSettingsOpen] = useState(false)
  const [configureId, setConfigureId] = useState(null)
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
    setConfigureId(nodeId)
  }
  const nodeToConfigure = nodes.find((node) => node.id === configureId)
  const isSessionRunning = nodes.some((node) => node.status === NODE_STATUS.RUNNING)

  return (
    <>
      {isHidden ? (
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
              <button className="btn btn-icon" aria-label="Node settings" title="Node settings" onClick={() => setIsSettingsOpen(true)}>⚙</button>
              <button className="btn btn-icon" aria-label="Hide nodes panel" title="Hide nodes panel" onClick={() => setHidden(true)}>«</button>
            </div>
            <div className="nodes-sidebar-body">
              {error && <p className="hint" role="alert">Could not load nodes: {error}</p>}
              {!error && isScanning && nodes.length === 0 && <p className="hint">Loading nodes from Core…</p>}
              <NodeList nodes={nodes} selectedId={selectedId} onSelect={selectNode} />
            </div>
          </aside>
          <div {...width.handleProps} aria-label="Resize nodes panel" />
        </>
      )}

      {isSettingsOpen && (
        <NodeSettingsDialog nodes={nodes} isScanning={isScanning} isSessionRunning={isSessionRunning} onRescan={rescan} onApply={applyRoles} onClose={() => setIsSettingsOpen(false)} />
      )}
      {nodeToConfigure && (
        <NodeConfigureDialog key={nodeToConfigure.id} node={nodeToConfigure} isSessionRunning={isSessionRunning} onSave={saveNodeConfig} onClose={() => setConfigureId(null)} />
      )}
    </>
  )
}
