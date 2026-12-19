/**
 * Module: NodeSettingsTab
 * Purpose: The Settings tab of the Node settings dialog: Node ID, name,
 *          capture limits, DMA and the Node color. Moved unchanged from the
 *          old Configure dialog; the description now lives on Overview.
 * Owner: Full Stack team
 */
import { LIMITS, NODE_COLORS, getDmaPeriodKb } from '../lib/nodeConfig.js'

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
 * @param {object} props.node The saved Node (for its ID).
 * @param {object} props.config The draft config being edited.
 * @param {Record<string, string>} props.errors From validateConfig(config).
 * @param {(patch: object) => void} props.onChange Merges the patch into the config.
 * @param {boolean} props.disabled True while a session is running.
 */
export default function NodeSettingsTab({ node, config, errors, onChange, disabled = false }) {
  const periodKb = getDmaPeriodKb(config)

  return (
    <div className="ns-pane">
      <div className="field-row">
        <div className="field">
          <label htmlFor="node-id">Node ID</label>
          <input id="node-id" type="text" value={node.id} readOnly />
        </div>
        <div className="field">
          <label htmlFor="node-name">Node name</label>
          <input id="node-name" type="text" value={config.name} aria-invalid={Boolean(errors.name)} disabled={disabled}
            onChange={(event) => onChange({ name: event.target.value })} />
          {errors.name && <div className="field-error">{errors.name}</div>}
        </div>
      </div>

      <h4 className="node-section-title">Capture limits and DMA</h4>
      <div className="field-row">
        <NumberField id="max-capture" label="Max capture size limit" unit={LIMITS.maxCaptureMb.unit} value={config.maxCaptureMb}
          disabled={disabled} error={errors.maxCaptureMb} hint="The node stops capturing when a session reaches this size."
          onChange={(maxCaptureMb) => onChange({ maxCaptureMb })} />
      </div>
      <div className="field-row">
        <NumberField id="dma-buffer" label="DMA buffer size" unit={LIMITS.dmaBufferKb.unit} value={config.dmaBufferKb}
          disabled={disabled} error={errors.dmaBufferKb} onChange={(dmaBufferKb) => onChange({ dmaBufferKb })} />
        <NumberField id="dma-periods" label="DMA periods" value={config.dmaPeriods} error={errors.dmaPeriods}
          disabled={disabled} hint={periodKb !== null && Number.isInteger(periodKb) ? `One period = ${periodKb} KB` : undefined}
          onChange={(dmaPeriods) => onChange({ dmaPeriods })} />
      </div>

      <div className="field">
        <label>Unique color</label>
        <div className="swatches" role="group" aria-label="Unique color">
          {NODE_COLORS.map((color) => (
            <button key={color} type="button" disabled={disabled} className={'swatch' + (config.color === color ? ' is-active' : '')} style={{ background: color }}
              aria-label={`Color ${color}`} aria-pressed={config.color === color} onClick={() => onChange({ color })} />
          ))}
        </div>
      </div>
    </div>
  )
}
