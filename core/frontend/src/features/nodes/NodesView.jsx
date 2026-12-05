/**
 * Module: NodesView
 * Purpose: Nodes tab: the node list on the left, an overview of every
 *          node's configuration on the right, and the dialogs to set them up.
 * Owner: Full Stack team
 */
import { useState } from 'react'
import NodeList from './components/NodeList.jsx'
import NodeSettingsDialog from './components/NodeSettingsDialog.jsx'
import NodeConfigureDialog from './components/NodeConfigureDialog.jsx'
import { useNodes } from './hooks/useNodes.js'
import { getDmaPeriodKb } from './lib/nodeConfig.js'
import './nodes.css'

export default function NodesView() {
  const { nodes, isScanning, rescan, applyRoles, saveNodeConfig } = useNodes()
  const [selectedId, setSelectedId] = useState(null)
  const [isSettingsOpen, setIsSettingsOpen] = useState(false)
  const [configureId, setConfigureId] = useState(null)

  const selectNode = (nodeId) => {
    setSelectedId(nodeId)
    setConfigureId(nodeId)
  }
  const nodeToConfigure = nodes.find((node) => node.id === configureId)

  return (
    <div className="view nodes-view">
      <NodeList nodes={nodes} selectedId={selectedId} onSelect={selectNode} onOpenSettings={() => setIsSettingsOpen(true)} />

      <main className="nodes-main">
        <div className="view-header">
          <div className="titles">
            <h2>Node configuration</h2>
            <div className="subtitle">Click a node on the left to change its settings. Sample nodes until the nodes endpoint exists.</div>
          </div>
        </div>
        <div className="nodes-table-wrap">
          <table className="data-table">
            <thead>
              <tr><th>Node</th><th>Name</th><th>Max capture</th><th>DMA buffer</th><th>DMA periods</th><th>Period size</th><th>Keep-alive</th></tr>
            </thead>
            <tbody>
              {nodes.map((node) => {
                const { config } = node
                const periodKb = getDmaPeriodKb(config)
                return (
                  <tr key={node.id} className={node.id === selectedId ? 'is-selected' : ''} onClick={() => selectNode(node.id)}>
                    <td>{node.id}</td>
                    <td>{config.name}</td>
                    <td>{config.maxCaptureMb} MB</td>
                    <td>{config.dmaBufferKb} KB</td>
                    <td>{config.dmaPeriods}</td>
                    <td>{periodKb === null ? '-' : `${periodKb} KB`}</td>
                    <td>{config.keepAliveS} s</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      </main>

      {isSettingsOpen && (
        <NodeSettingsDialog nodes={nodes} isScanning={isScanning} onRescan={rescan} onApply={applyRoles} onClose={() => setIsSettingsOpen(false)} />
      )}
      {nodeToConfigure && (
        <NodeConfigureDialog key={nodeToConfigure.id} node={nodeToConfigure} onSave={saveNodeConfig} onClose={() => setConfigureId(null)} />
      )}
    </div>
  )
}
