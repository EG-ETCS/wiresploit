/**
 * Module: NodeConfigureDialog
 * Purpose: Configure one node in three tabs: Settings (name, capture limits,
 *          DMA, keep-alive, colour) and capture settings.
 * Owner: Full Stack team
 */
import { useMemo, useState } from 'react'
import NodeDialog from './NodeDialog.jsx'
import TabBar from '../../../shared/components/TabBar.jsx'
import {
  CAPTURE_OPTIONS, DESCRIPTION_MAX_CHARS, LIMITS, NODE_COLORS, NODE_STATUS,
  getDmaPeriodKb, validateConfig,
} from '../lib/nodeConfig.js'

const TABS = [
  { id: 'settings', label: 'Settings' },
  { id: 'capture', label: 'Capture' },
]

function readableOption(value) {
  return String(value).replaceAll('_', ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}

function SelectField({ id, label, value, options, onChange, disabled = false }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} disabled={disabled} onChange={(event) => onChange(typeof options[0] === 'number' ? Number(event.target.value) : event.target.value)}>
        {options.map((option) => <option key={option} value={option}>{option}</option>)}
      </select>
    </div>
  )
}

function NumberField({ id, label, unit, value, onChange, error, hint, disabled = false }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}{unit ? ` (${unit})` : ''}</label>
      <input id={id} type="number" inputMode="numeric" value={Number.isNaN(value) ? '' : value} aria-invalid={Boolean(error)} disabled={disabled}
        onChange={(event) => onChange(event.target.value === '' ? NaN : Number(event.target.value))} />
      {error ? <div className="field-error">{error}</div> : hint && <div className="hint">{hint}</div>}
    </div>
  )
}

function OptionalNumberField({ id, label, unit, value, onChange, disabled = false }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}{unit ? ` (${unit})` : ''}</label>
      <input id={id} type="number" min="1" inputMode="numeric" value={value ?? ''} disabled={disabled}
        onChange={(event) => onChange(event.target.value === '' ? null : Number(event.target.value))} />
      <div className="hint">Leave blank to keep this limit off.</div>
    </div>
  )
}

/**
 * @param {object} props
 * @param {object} props.node
 * @param {(nodeId: string, config: object) => void} props.onSave
 * @param {() => void} props.onClose
 */
export default function NodeConfigureDialog({ node, onSave, onClose, isSessionRunning = false }) {
  const [config, setConfig] = useState(node.config)
  const [tabId, setTabId] = useState('settings')
  const [activeChannelId, setActiveChannelId] = useState(node.config.capture.channels?.[0]?.channel ?? 0)
  const [isSaving, setIsSaving] = useState(false)
  const [saveError, setSaveError] = useState(null)
  const isRunning = isSessionRunning || node.status === NODE_STATUS.RUNNING

  const errors = useMemo(() => validateConfig(config), [config])
  const hasErrors = Object.keys(errors).length > 0
  const periodKb = getDmaPeriodKb(config)

  const set = (patch) => setConfig((previous) => ({ ...previous, ...patch }))
  const channelFields = new Set([
    'trigger', 'channelType', 'protocol', 'protocolType', 'baudRate', 'clockHz', 'dataBits',
    'parity', 'stopBits', 'flowControl', 'bitOrder', 'spiMode', 'chipSelect', 'addressBits',
  ])
  const setCapture = (patch) => setConfig((previous) => {
    const channelPatch = Object.fromEntries(Object.entries(patch).filter(([key]) => channelFields.has(key)))
    const capturePatch = Object.fromEntries(Object.entries(patch).filter(([key]) => !channelFields.has(key)))
    const channels = previous.capture.channels.map((channel) => channel.channel === activeChannelId
      ? { ...channel, ...channelPatch } : channel)
    return { ...previous, capture: { ...previous.capture, ...capturePatch, channels } }
  })
  const addChannel = () => {
    const channels = config.capture.channels
    const used = new Set(channels.map((channel) => channel.channel))
    const channelId = Array.from({ length: 8 }, (_, index) => index).find((index) => !used.has(index))
    if (channelId === undefined) return
    const template = channels.find((channel) => channel.channel === activeChannelId) ?? channels[0]
    setConfig((previous) => ({
      ...previous,
      capture: { ...previous.capture, channels: [...previous.capture.channels, { ...template, channel: channelId }] },
    }))
    setActiveChannelId(channelId)
  }
  const removeChannel = () => {
    if (config.capture.channels.length <= 1) return
    const channels = config.capture.channels.filter((channel) => channel.channel !== activeChannelId)
    setConfig((previous) => ({ ...previous, capture: { ...previous.capture, channels } }))
    setActiveChannelId(channels[0].channel)
  }
  const handleApply = async () => {
    if (hasErrors) {
      setTabId('settings')
      return
    }
    setIsSaving(true)
    setSaveError(null)
    try {
      await onSave(node.id, config)
      onClose()
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : String(error))
    } finally {
      setIsSaving(false)
    }
  }

  const selectedChannel = config.capture.channels.find((channel) => channel.channel === activeChannelId)
    ?? config.capture.channels[0]
  const capture = { ...config.capture, ...selectedChannel }
  const protocolTypes = capture.protocol === 'UART' ? CAPTURE_OPTIONS.uartTypes
    : capture.protocol === 'SPI' ? CAPTURE_OPTIONS.spiTypes : CAPTURE_OPTIONS.i2cTypes
  const clockRateOptions = capture.protocol === 'SPI' ? CAPTURE_OPTIONS.spiClockRatesHz : CAPTURE_OPTIONS.i2cClockRatesHz

  return (
    <NodeDialog
      title={`Configure ${node.config.name || node.id}`}
      subtitle={`${node.role === 'none' ? 'Connected, no role yet' : node.role} · ${node.port} · fw ${node.firmware}`}
      onClose={onClose}
      footer={
        <>
          <span className="modal-note">{saveError || (hasErrors ? 'Fix the highlighted fields to apply' : isRunning ? 'Stop the session to change node settings or configuration' : 'Only this node is sent a configuration')}</span>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" onClick={handleApply} disabled={isSaving || hasErrors || isRunning}>
            {isSaving ? 'Sending…' : 'Apply'}
          </button>
        </>
      }
    >
      <div className="configure-card" style={{ '--node-color': config.color }}>
        <TabBar variant="secondary" tabs={TABS} activeId={tabId} onSelect={setTabId} />
        {isRunning && <div className="hint" role="status" style={{ padding: '8px 16px' }}>
          A session is running. Node settings and configuration are locked until the session stops.
        </div>}

        {tabId === 'settings' && (
          <div className="configure-pane">
            <div className="field-row">
              <div className="field">
                <label htmlFor="node-id">Node ID</label>
                <input id="node-id" type="text" value={node.id} readOnly />
              </div>
              <div className="field">
                <label htmlFor="node-name">Node name</label>
                <input id="node-name" type="text" value={config.name} aria-invalid={Boolean(errors.name)} disabled={isRunning} onChange={(event) => set({ name: event.target.value })} />
                {errors.name && <div className="field-error">{errors.name}</div>}
              </div>
            </div>
            <div className="field">
              <label htmlFor="node-description">Description</label>
              <input id="node-description" type="text" maxLength={DESCRIPTION_MAX_CHARS} value={config.description} disabled={isRunning}
                placeholder="What this node does, e.g. taps the debug UART on header J4" onChange={(event) => set({ description: event.target.value })} />
            </div>

            <h4 className="node-section-title">Capture limits and DMA</h4>
            <div className="field-row">
              <NumberField id="max-capture" label="Max capture size limit" unit={LIMITS.maxCaptureMb.unit} value={config.maxCaptureMb}
                disabled={isRunning} error={errors.maxCaptureMb} hint="The node stops capturing when a session reaches this size."
                onChange={(maxCaptureMb) => set({ maxCaptureMb })} />
            </div>
            <div className="field-row">
              <NumberField id="dma-buffer" label="DMA buffer size" unit={LIMITS.dmaBufferKb.unit} value={config.dmaBufferKb}
                disabled={isRunning} error={errors.dmaBufferKb} onChange={(dmaBufferKb) => set({ dmaBufferKb })} />
              <NumberField id="dma-periods" label="DMA periods" value={config.dmaPeriods} error={errors.dmaPeriods}
                disabled={isRunning} hint={periodKb !== null && Number.isInteger(periodKb) ? `One period = ${periodKb} KB` : undefined}
                onChange={(dmaPeriods) => set({ dmaPeriods })} />
            </div>

            <div className="field">
              <label>Unique color</label>
              <div className="swatches" role="group" aria-label="Unique color">
                {NODE_COLORS.map((color) => (
                  <button key={color} type="button" disabled={isSaving} className={'swatch' + (config.color === color ? ' is-active' : '')} style={{ background: color }}
                    aria-label={`Color ${color}`} aria-pressed={config.color === color} onClick={() => set({ color })} />
                ))}
              </div>
            </div>
          </div>
        )}

        {tabId === 'capture' && (
          <div className="configure-pane">
            <h4 className="node-section-title">Capture-wide settings</h4>
            <p className="hint">These settings apply to every channel in this capture.</p>
              <div className="field-row">
                <SelectField id="cap-sampling-rate" label="Sampling rate (MHz)" value={capture.samplingRateMHz} options={CAPTURE_OPTIONS.samplingRatesMHz} disabled={isRunning} onChange={(samplingRateMHz) => setCapture({ samplingRateMHz })} />
                <NumberField id="cap-gap" label="Gap time" unit="ms" value={capture.gapTimeMs} disabled={isRunning} onChange={(gapTimeMs) => setCapture({ gapTimeMs })} />
                <NumberField id="cap-pre" label="Pre time" unit="ms" value={capture.preTimeMs} disabled={isRunning} onChange={(preTimeMs) => setCapture({ preTimeMs })} />
              </div>
              <div className="field-row">
                <NumberField id="cap-post" label="Post time" unit="ms" value={capture.postTimeMs} disabled={isRunning} onChange={(postTimeMs) => setCapture({ postTimeMs })} />
                <OptionalNumberField id="cap-max-duration" label="Max duration" unit="s" value={capture.maxDurationS} disabled={isRunning} onChange={(maxDurationS) => setCapture({ maxDurationS })} />
                <OptionalNumberField id="cap-silence-timeout" label="Silence timeout" unit="s" value={capture.silenceTimeoutS} disabled={isRunning} onChange={(silenceTimeoutS) => setCapture({ silenceTimeoutS })} />
              </div>

              <h4 className="node-section-title">Channel settings</h4>
              <p className="hint">Each channel has its own protocol, trigger, type, and protocol options. The UI numbers channels from 1; the wire ID in parentheses is sent to the agent.</p>
              <div className="field-row">
                <div className="field">
                  <label htmlFor="cap-channel">Channel being edited</label>
                  <select id="cap-channel" value={activeChannelId} disabled={isRunning}
                    onChange={(event) => setActiveChannelId(Number(event.target.value))}>
                    {config.capture.channels.map((channel) => (
                      <option key={channel.channel} value={channel.channel}>
                        {`Channel ${channel.channel + 1} (wire ID ${channel.channel}) — ${channel.protocol.toUpperCase()} · ${readableOption(channel.channelType)} · ${readableOption(channel.trigger)}`}
                      </option>
                    ))}
                  </select>
                </div>
                <button className="btn" type="button" disabled={isRunning || config.capture.channels.length >= 8} onClick={addChannel}>Add channel</button>
                <button className="btn" type="button" disabled={isRunning || config.capture.channels.length <= 1} onClick={removeChannel}>Remove selected</button>
              </div>
              <div className="field-row">
                <SelectField id="cap-protocol" label="Bus / protocol" value={capture.protocol} options={CAPTURE_OPTIONS.protocols}
                  disabled={isRunning} onChange={(protocol) => setCapture({ protocol, protocolType: protocol === 'UART' ? 'ttl' : 'standard' })} />
                <SelectField id="cap-protocol-type" label="Protocol type" value={capture.protocolType} options={protocolTypes}
                  disabled={isRunning} onChange={(protocolType) => setCapture({ protocolType })} />
                <SelectField id="cap-trigger" label="Trigger" value={capture.trigger} options={CAPTURE_OPTIONS.triggers} disabled={isRunning} onChange={(trigger) => setCapture({ trigger })} />
              </div>
              <div className="field-row">
                <SelectField id="cap-channel-type" label="Channel type" value={capture.channelType} options={CAPTURE_OPTIONS.channelTypes} disabled={isRunning} onChange={(channelType) => setCapture({ channelType })} />
                {capture.protocol === 'UART' && <SelectField id="cap-baud" label="Baud rate" value={capture.baudRate} options={CAPTURE_OPTIONS.baudRates} disabled={isRunning} onChange={(baudRate) => setCapture({ baudRate })} />}
                {capture.protocol !== 'UART' && <SelectField id="cap-clock" label="Clock (Hz)" value={capture.clockHz} options={clockRateOptions} disabled={isRunning} onChange={(clockHz) => setCapture({ clockHz })} />}
              </div>
              {capture.protocol === 'UART' && (
                <div className="field-row">
                  <SelectField id="cap-data" label="Data bits" value={capture.dataBits} options={CAPTURE_OPTIONS.dataBits} disabled={isRunning} onChange={(dataBits) => setCapture({ dataBits })} />
                  <SelectField id="cap-parity" label="Parity" value={capture.parity} options={CAPTURE_OPTIONS.parity} disabled={isRunning} onChange={(parity) => setCapture({ parity })} />
                  <SelectField id="cap-stop" label="Stop bits" value={capture.stopBits} options={CAPTURE_OPTIONS.stopBits} disabled={isRunning} onChange={(stopBits) => setCapture({ stopBits })} />
                </div>
              )}
              {capture.protocol === 'UART' && (
                <div className="field-row">
                  <SelectField id="cap-flow" label="Flow control" value={capture.flowControl} options={CAPTURE_OPTIONS.flowControl} disabled={isRunning} onChange={(flowControl) => setCapture({ flowControl })} />
                  <SelectField id="cap-bit" label="Bit order" value={capture.bitOrder} options={CAPTURE_OPTIONS.bitOrder} disabled={isRunning} onChange={(bitOrder) => setCapture({ bitOrder })} />
                  <div className="field" />
                </div>
              )}
              {capture.protocol === 'SPI' && (
                <div className="field-row">
                  <SelectField id="cap-spi-mode" label="SPI mode" value={capture.spiMode} options={CAPTURE_OPTIONS.spiModes} disabled={isRunning} onChange={(spiMode) => setCapture({ spiMode })} />
                  <SelectField id="cap-chip-select" label="Chip select" value={capture.chipSelect} options={CAPTURE_OPTIONS.chipSelects} disabled={isRunning} onChange={(chipSelect) => setCapture({ chipSelect })} />
                  <SelectField id="cap-spi-bit" label="Bit order" value={capture.bitOrder} options={CAPTURE_OPTIONS.bitOrder} disabled={isRunning} onChange={(bitOrder) => setCapture({ bitOrder })} />
                </div>
              )}
              {capture.protocol === 'I2C' && (
                <div className="field-row">
                  <SelectField id="cap-address-bits" label="Address bits" value={capture.addressBits} options={CAPTURE_OPTIONS.addressBits} disabled={isRunning} onChange={(addressBits) => setCapture({ addressBits })} />
                  <div className="field" />
                  <div className="field" />
                </div>
              )}
          </div>
        )}

      </div>
    </NodeDialog>
  )
}
