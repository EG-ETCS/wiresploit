/**
 * Module: useNodes
 * Purpose: State for the nodes detected on the Brain: the list, each node's
 *          role and saved configuration.
 * Owner: Full Stack team
 *
 * TODO(backend): there is no nodes endpoint yet. Until there is, the list
 * below is sample data and nothing is sent anywhere. Replace
 * detectNodes() and sendNodeConfig() with calls in src/features/nodes/api.js (read/send verbs, built on shared/api/http.js).
 */
import { useCallback, useState } from 'react'
import { NODE_COLORS, NODE_ROLES, NODE_STATUS, createDefaultConfig, getProtocolDefaults } from '../lib/nodeConfig.js'

const SAMPLE_NODES = [
  { id: 'WSN-3A1F', port: '/dev/ttyACM0', link: 'usb-c', firmware: 'v2.3.1', status: NODE_STATUS.ONLINE },
  { id: 'WSN-77C2', port: '/dev/ttyACM1', link: 'usb-c', firmware: 'v2.3.1', status: NODE_STATUS.ONLINE },
  { id: 'WSN-19E0', port: '/dev/ttyACM2', link: 'usb-c', firmware: 'v2.3.1', status: NODE_STATUS.ONLINE },
  { id: 'WSN-40BB', port: '/dev/ttyACM3', link: 'usb-c', firmware: 'v2.3.1', status: NODE_STATUS.ONLINE },
  { id: 'WSN-8D42', port: 'wlan', link: '10.4.1.31', firmware: 'v2.3.0', status: NODE_STATUS.UNREACHABLE, statusNote: 'Heartbeat timeout' },
  { id: 'WSN-5B19', port: '/dev/ttyACM4', link: 'usb-c', firmware: 'v2.3.1', status: NODE_STATUS.RUNNING, role: NODE_ROLES.CAPTURE, task: 'I2C capture · CN-01 · Performing its task' },
]

function detectNodes() {
  return SAMPLE_NODES.map((node, index) => {
    const withColor = { ...node, color: NODE_COLORS[index % NODE_COLORS.length], role: node.role ?? NODE_ROLES.NONE }
    const config = createDefaultConfig(withColor)
    if (withColor.id === 'WSN-5B19') {
      config.description = 'Monitors the sensor I2C bus'
      config.capture = { ...config.capture, enabled: true, protocol: 'I2C', ...getProtocolDefaults('I2C') }
    }
    return { ...withColor, config }
  })
}

/**
 * @returns {{
 *   nodes: object[], isScanning: boolean,
 *   rescan: () => void,
 *   applyRoles: (changes: Record<string, {role: string, description: string}>) => void,
 *   saveNodeConfig: (nodeId: string, config: object) => void,
 * }}
 */
export function useNodes() {
  const [nodes, setNodes] = useState(detectNodes)
  const [isScanning, setIsScanning] = useState(false)

  const rescan = useCallback(() => {
    setIsScanning(true)
    // TODO(backend): ask the Brain for the nodes it currently sees.
    setTimeout(() => setIsScanning(false), 600)
  }, [])

  const applyRoles = useCallback((changes) => {
    setNodes((previous) =>
      previous.map((node) => {
        const change = changes[node.id]
        if (!change) return node
        return { ...node, role: change.role, config: { ...node.config, description: change.description } }
      }),
    )
  }, [])

  const saveNodeConfig = useCallback((nodeId, config) => {
    setNodes((previous) => previous.map((item) => (item.id === nodeId ? { ...item, config, color: config.color } : item)))
    // TODO(backend): send the configuration to the node.
  }, [])

  return { nodes, isScanning, rescan, applyRoles, saveNodeConfig }
}
