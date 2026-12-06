/** State for the nodes returned by the Core API. */
import { useCallback, useEffect, useState } from 'react'
import { readNodes, rescanNodes, writeNodeConfig } from '../api.js'
import { NODE_COLORS, NODE_ROLES, NODE_STATUS, createDefaultConfig } from '../lib/nodeConfig.js'

function titleCase(value) {
  if (typeof value !== 'string' || !value) return value
  return value.replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function toUiNode(node, index) {
  const id = node.node_id
  const color = node.config?.color || NODE_COLORS[index % NODE_COLORS.length]
  const defaults = createDefaultConfig({ id, color })
  const apiConfig = node.config ?? {}
  const setup = apiConfig.setup ?? {}
  const capture = apiConfig.capture ?? {}
  const uiChannels = (capture.channels ?? []).map((entry) => {
    const protocolConfig = entry.protocol_config ?? {}
    return {
      channel: entry.channel,
      trigger: entry.trigger?.type === 'rising' ? 'rising_edge'
        : entry.trigger?.type === 'falling' ? 'falling_edge'
          : entry.trigger?.type ?? 'immediate',
      protocol: entry.protocol ? entry.protocol.toUpperCase() : 'UART',
      channelType: entry.type ?? 'data',
      protocolType: protocolConfig.electrical_type
        ?? (entry.protocol === 'uart' ? 'ttl' : entry.protocol_type ?? 'standard'),
      baudRate: entry.baud ?? 9600,
      clockHz: entry.clock_hz ?? 1_000_000,
      dataBits: protocolConfig.data_bits ?? 8,
      parity: titleCase(protocolConfig.parity) ?? 'None',
      stopBits: protocolConfig.stop_bits ?? 1,
      flowControl: protocolConfig.flow_control === 'rts_cts' ? 'RTS/CTS'
        : protocolConfig.flow_control === 'xon_xoff' ? 'XON/XOFF' : 'None',
      bitOrder: protocolConfig.bit_order === 'msb_first' ? 'MSB first' : 'LSB first',
      spiMode: protocolConfig.mode ?? 0,
      chipSelect: protocolConfig.chip_select ?? 'active_low',
      addressBits: protocolConfig.address_bits ?? 7,
    }
  })
  const channel = uiChannels[0] ?? defaults.capture.channels[0]
  const state = node.connection !== 'online' || node.state === 'error'
    ? NODE_STATUS.UNREACHABLE
    : node.state === 'recording' ? NODE_STATUS.RUNNING
      : node.state === 'ready' ? NODE_STATUS.READY : NODE_STATUS.ONLINE

  return {
    id,
    port: node.port || node.address || '—',
    link: node.link || '',
    firmware: node.firmware || 'unknown',
    task: node.task || undefined,
    role: node.role || NODE_ROLES.NONE,
    status: state,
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
      capture: {
        ...defaults.capture,
        protocol: channel.protocol,
        samplingRateMHz: capture.sampling_rate_hz != null
          ? capture.sampling_rate_hz / 1_000_000 : defaults.capture.samplingRateMHz,
        gapTimeMs: capture.gap_time_ms ?? defaults.capture.gapTimeMs,
        preTimeMs: capture.pre_time_ms ?? defaults.capture.preTimeMs,
        postTimeMs: capture.post_time_ms ?? defaults.capture.postTimeMs,
        maxDurationS: capture.max_duration_ms != null ? capture.max_duration_ms / 1000 : null,
        silenceTimeoutS: capture.silence_timeout_ms != null ? capture.silence_timeout_ms / 1000 : null,
        ...channel,
        channels: uiChannels.length ? uiChannels : defaults.capture.channels,
      },
    },
  }
}

function toUiNodes(apiNodes) {
  return apiNodes.map(toUiNode)
}

function toApiConfig(config) {
  const capture = config.capture
  const allowedTypes = {
    uart: ['ttl'],
    spi: ['standard', 'dual', 'quad'],
    i2c: ['standard', 'smbus'],
  }
  const channels = capture.channels?.length ? capture.channels : [{
    channel: 0, trigger: capture.trigger, protocol: capture.protocol, channelType: capture.channelType,
    protocolType: capture.protocolType, baudRate: capture.baudRate, clockHz: capture.clockHz,
    dataBits: capture.dataBits, parity: capture.parity, stopBits: capture.stopBits,
    flowControl: capture.flowControl, bitOrder: capture.bitOrder, spiMode: capture.spiMode,
    chipSelect: capture.chipSelect, addressBits: capture.addressBits,
  }]
  const serializeChannel = (entry) => {
    const protocol = entry.protocol.toLowerCase()
    const protocolType = allowedTypes[protocol].includes(entry.protocolType)
      ? entry.protocolType : allowedTypes[protocol][0]
    const protocolConfig = protocol === 'uart'
      ? {
          format: `${entry.dataBits}${entry.parity[0]}${entry.stopBits}`,
          electrical_type: entry.protocolType,
          data_bits: entry.dataBits,
          parity: entry.parity.toLowerCase(),
          stop_bits: entry.stopBits,
          flow_control: entry.flowControl === 'RTS/CTS' ? 'rts_cts'
            : entry.flowControl === 'XON/XOFF' ? 'xon_xoff' : 'none',
          bit_order: entry.bitOrder === 'MSB first' ? 'msb_first' : 'lsb_first',
        }
      : protocol === 'spi'
        ? { mode: entry.spiMode, chip_select: entry.chipSelect,
          bit_order: entry.bitOrder === 'MSB first' ? 'msb_first' : 'lsb_first' }
        : { address_bits: entry.addressBits }
    return {
      channel: entry.channel,
      trigger: { type: entry.trigger === 'rising_edge' ? 'rising'
        : entry.trigger === 'falling_edge' ? 'falling' : entry.trigger },
      protocol,
      type: entry.channelType,
      baud: protocol === 'uart' ? entry.baudRate : null,
      clock_hz: protocol === 'uart' ? null : entry.clockHz,
      protocol_type: protocol === 'uart' ? `${entry.dataBits}${entry.parity[0]}${entry.stopBits}` : protocolType,
      protocol_config: protocolConfig,
    }
  }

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
    capture: {
      sampling_rate_hz: capture.samplingRateMHz * 1_000_000,
      gap_time_ms: capture.gapTimeMs,
      pre_time_ms: capture.preTimeMs,
      post_time_ms: capture.postTimeMs,
      max_duration_ms: Number.isFinite(capture.maxDurationS) ? Math.round(capture.maxDurationS * 1000) : null,
      silence_timeout_ms: Number.isFinite(capture.silenceTimeoutS) ? Math.round(capture.silenceTimeoutS * 1000) : null,
      channels: channels.map(serializeChannel),
    },
  }
}

export function useNodes() {
  const [nodes, setNodes] = useState([])
  const [isScanning, setIsScanning] = useState(true)
  const [error, setError] = useState(null)

  const loadNodes = useCallback(async (scan = false, quiet = false) => {
    if (!quiet) setIsScanning(true)
    setError(null)
    try {
      const apiNodes = scan ? await rescanNodes() : await readNodes()
      setNodes(toUiNodes(apiNodes))
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
    } finally {
      if (!quiet) setIsScanning(false)
    }
  }, [])

  useEffect(() => {
    void loadNodes()
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') void loadNodes(false, true)
    }, 3000)
    return () => window.clearInterval(timer)
  }, [loadNodes])

  const rescan = useCallback(() => { void loadNodes(true) }, [loadNodes])

  // Keep the existing local editing behavior while the write endpoints and
  // Node Agent delivery are connected separately.
  const applyRoles = useCallback((changes) => {
    setNodes((previous) => previous.map((node) => {
      const change = changes[node.id]
      return change
        ? { ...node, role: change.role, config: { ...node.config, description: change.description } }
        : node
    }))
  }, [])

  const saveNodeConfig = useCallback(async (nodeId, config) => {
    const response = await writeNodeConfig(nodeId, toApiConfig(config))
    if (!response.delivery?.ok) {
      throw new Error(response.delivery?.error || 'The Core did not confirm configuration delivery.')
    }
    const updated = toUiNode(response.node, 0)
    setNodes((previous) => previous.map((node) => node.id === nodeId ? updated : node))
    return updated
  }, [])

  return { nodes, isScanning, error, rescan, applyRoles, saveNodeConfig }
}
