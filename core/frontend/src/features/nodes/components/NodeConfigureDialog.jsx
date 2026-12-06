/**
 * Module: NodeConfigureDialog
 * Purpose: Configure one node in two tabs: Settings (name, capture limits,
 *          DMA, colour) and Capture (channels, buses, rate; CaptureChannels).
 *          Apply saves the configuration in the Core; the Node gets its
 *          capture part when a session starts (D-33, D-34).
 * Owner: Full Stack team
 */
import { useMemo, useState } from 'react'
import NodeDialog from './NodeDialog.jsx'
import TabBar from '../../../shared/components/TabBar.jsx'
import CaptureChannels from './CaptureChannels.jsx'
import { captureProblems } from '../lib/captureConfig.js'
import {
  DESCRIPTION_MAX_CHARS, LIMITS, NODE_COLORS, NODE_STATUS, getDmaPeriodKb, validateConfig,
} from '../lib/nodeConfig.js'

const TABS = [
  { id: 'settings', label: 'Settings' },
  { id: 'capture', label: 'Capture' },
]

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

/**
 * @param {object} props
 * @param {object} props.node
 * @param {(nodeId: string, config: object) => void} props.onSave
 * @param {() => void} props.onClose
 */
export default function NodeConfigureDialog({ node, onSave, onClose, isSessionRunning = false }) {
  const [config, setConfig] = useState(node.config)
  const [tabId, setTabId] = useState('settings')
  const [isSaving, setIsSaving] = useState(false)
  const [saveError, setSaveError] = useState(null)
  const isRunning = isSessionRunning || node.status === NODE_STATUS.RUNNING

  const errors = useMemo(() => validateConfig(config), [config])
  const problems = useMemo(() => captureProblems(config.capture), [config.capture])
  const settingsHaveErrors = Object.keys(errors).length > 0
  const hasErrors = settingsHaveErrors || problems.length > 0
  const periodKb = getDmaPeriodKb(config)

  const set = (patch) => setConfig((previous) => ({ ...previous, ...patch }))
  const setCapture = (capture) => setConfig((previous) => ({ ...previous, capture }))
  const handleApply = async () => {
    if (hasErrors) {
      setTabId(settingsHaveErrors ? 'settings' : 'capture')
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

  return (
    <NodeDialog
      title={`Configure ${node.config.name || node.id}`}
      subtitle={`${node.role === 'none' ? 'Connected, no role yet' : node.role} · ${node.port} · fw ${node.firmware}`}
      onClose={onClose}
      footer={
        <>
          <span className="modal-note">{saveError || (hasErrors ? (settingsHaveErrors ? 'Fix the highlighted fields to apply' : problems[0]) : isRunning ? 'Stop the session to change node settings or configuration' : 'Saved in the Core. The Node gets it when a session starts.')}</span>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" onClick={handleApply} disabled={isSaving || hasErrors || isRunning}>
            {isSaving ? 'Saving…' : 'Apply'}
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
            <CaptureChannels capture={config.capture} onChange={setCapture} disabled={isRunning} />
          </div>
        )}

      </div>
    </NodeDialog>
  )
}
