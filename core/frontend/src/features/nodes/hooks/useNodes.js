/** State for the nodes returned by the Core API. */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  forgetNode as requestForget, identifyNode as requestIdentify, pairNode as requestPair,
  readNodes, readUnpairedNodes, rescanNodes, writeNodeConfig, writeNodeRoles,
} from '../api.js'
import { NODE_COLORS, NODE_ROLES, NODE_STATUS, createDefaultConfig } from '../lib/nodeConfig.js'
import { unpairedNode } from '../lib/nodeList.js'
import { fromApiCapture, toApiCapture } from '../lib/captureConfig.js'

function toUiNode(node, index) {
  const id = node.node_id
  const color = node.config?.color || NODE_COLORS[index % NODE_COLORS.length]
  const defaults = createDefaultConfig({ id, color })
  const apiConfig = node.config ?? {}
  const setup = apiConfig.setup ?? {}
  const state = node.connection !== 'online' || node.state === 'error'
    ? NODE_STATUS.UNREACHABLE
    : node.state === 'recording' ? NODE_STATUS.RUNNING
      : node.state === 'ready' ? NODE_STATUS.READY : NODE_STATUS.ONLINE

  return {
    id,
    port: node.port || node.address || '—',
    address: node.address,
    link: node.link || '',
    firmware: node.firmware || 'unknown',
    task: node.task || undefined,
    role: node.role || NODE_ROLES.NONE,
    status: state,
    pairing: 'paired',
    ledColor: node.led_color ?? null,
    capabilities: node.capabilities ?? null,
    statusNote: node.connection_note || node.state === 'error' ? (node.connection_note || 'Node reported an error') : undefined,
    config: {
      ...defaults,
      name: setup.node_name ?? apiConfig.name ?? defaults.name,
      description: apiConfig.description ?? defaults.description,
      color,
      maxCaptureMb: setup.max_capture_size_bytes != null
        ? setup.max_capture_size_bytes / (1024 * 1024) : defaults.maxCaptureMb,
      dmaBufferKb: setup.dma_buffer_size_bytes != null
        ? setup.dma_buffer_size_bytes / 1024 : defaults.dmaBufferKb,
      dmaPeriods: setup.dma_periods ?? defaults.dmaPeriods,
      capture: fromApiCapture(apiConfig.capture),
    },
  }
}

function toUiNodes(apiNodes) {
  return apiNodes.map(toUiNode)
}

function toApiConfig(config) {
  return {
    name: config.name,
    description: config.description,
    color: config.color,
    setup: {
      node_name: config.name,
      max_capture_size_bytes: Math.round(config.maxCaptureMb * 1024 * 1024),
      dma_buffer_size_bytes: Math.round(config.dmaBufferKb * 1024),
      dma_periods: config.dmaPeriods,
    },
    capture: toApiCapture(config.capture),
  }
}

export function useNodes() {
  const [pairedNodes, setPairedNodes] = useState([])
  const [unpaired, setUnpaired] = useState([])
  const [isScanning, setIsScanning] = useState(true)
  const [error, setError] = useState(null)
  // Paired Nodes first, then the Nodes that only announce themselves.
  const nodes = useMemo(() => {
    const pairedIds = new Set(pairedNodes.map((node) => node.id))
    return [...pairedNodes, ...unpaired.filter((node) => !pairedIds.has(node.id))]
  }, [pairedNodes, unpaired])
  const nodesRef = useRef(pairedNodes)
  nodesRef.current = pairedNodes

  const loadNodes = useCallback(async (scan = false, quiet = false) => {
    if (!quiet) setIsScanning(true)
    setError(null)
    try {
      const apiNodes = scan ? await rescanNodes() : await readNodes()
      setPairedNodes(toUiNodes(apiNodes))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      if (!quiet) setIsScanning(false)
    }
  }, [])

  // A failed poll keeps the last list: the paired list already reports Core errors.
  const loadUnpaired = useCallback(async () => {
    try {
      setUnpaired((await readUnpairedNodes()).map(unpairedNode))
    } catch {
      // Shown again on the next poll.
    }
  }, [])

  useEffect(() => {
    void loadNodes()
    void loadUnpaired()
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void loadNodes(false, true)
    }, 3000)
    const unpairedTimer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void loadUnpaired()
    }, 5000)
    return () => {
      window.clearInterval(timer)
      window.clearInterval(unpairedTimer)
    }
  }, [loadNodes, loadUnpaired])

  const refresh = useCallback(() => Promise.all([loadNodes(false, true), loadUnpaired()]), [loadNodes, loadUnpaired])

  /** Pair with the sticker code; throws an Error with `status` when Core refuses. */
  const pairNode = useCallback(async (nodeId, code) => {
    await requestPair(nodeId, code)
    await refresh()
  }, [refresh])

  const identifyNode = useCallback((nodeId) => requestIdentify(nodeId), [])

  const forgetNode = useCallback(async (nodeId) => {
    const result = await requestForget(nodeId)
    await refresh()
    return result
  }, [refresh])

  const rescan = useCallback(() => { void loadNodes(true) }, [loadNodes])

  const saveNode = useCallback(async (nodeId, { role, config }) => {
    const response = await writeNodeConfig(nodeId, toApiConfig(config))
    if (!response.delivery?.ok) {
      throw new Error(response.delivery?.error || 'The Core did not save the configuration.')
    }
    const rolesResponse = await writeNodeRoles([
      { node_id: nodeId, role, description: config.description },
    ])
    const saved = rolesResponse.nodes?.[0]
    if (!saved) throw new Error('The Core did not return the saved Node.')
    const index = Math.max(0, nodesRef.current.findIndex((node) => node.id === nodeId))
    const updated = toUiNode(saved, index)
    setPairedNodes((previous) => previous.map((node) => node.id === nodeId ? updated : node))
    return updated
  }, [])

  return { nodes, isScanning, error, rescan, saveNode, pairNode, identifyNode, forgetNode }
}
