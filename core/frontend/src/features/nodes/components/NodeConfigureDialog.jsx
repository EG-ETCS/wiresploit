/**
 * Module: NodeConfigureDialog
 * Purpose: Configure one node in three tabs: Settings (name, capture limits,
 *          DMA, keep-alive, colour), Capture and Actions. Capture and Actions
 *          show their options only once they are switched on.
 * Owner: Full Stack team
 */
import { useMemo, useState } from 'react'
import NodeDialog from './NodeDialog.jsx'
import TabBar from '../../../shared/components/TabBar.jsx'
import {
  ACTIONS, ACTION_HINTS, ACTION_OPTIONS, CAPTURE_OPTIONS, DESCRIPTION_MAX_CHARS, LIMITS, NODE_COLORS, NOTIFY_ACTIONS, PROTOCOL_OPTIONS, TRIGGERS, TRIGGER_HINTS,
  formatClock, getDmaPeriodKb, getProtocolDefaults, parsePayloadList, validateConfig,
} from '../lib/nodeConfig.js'

const TABS = [
  { id: 'settings', label: 'Settings' },
  { id: 'capture', label: 'Capture' },
  { id: 'actions', label: 'Actions' },
]

function Toggle({ id, checked, onChange, label }) {
  return (
    <label className="toggle" htmlFor={id}>
      <input id={id} type="checkbox" role="switch" checked={checked} onChange={(event) => onChange(event.target.checked)} />
      <span className="toggle-track" aria-hidden="true" />
      {label}
    </label>
  )
}

function SelectField({ id, label, value, options, onChange, format = String }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={value} onChange={(event) => onChange(typeof options[0] === 'number' ? Number(event.target.value) : event.target.value)}>
        {options.map((option) => <option key={option} value={option}>{format(option)}</option>)}
      </select>
    </div>
  )
}

function NumberField({ id, label, unit, value, onChange, error, hint }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}{unit ? ` (${unit})` : ''}</label>
      <input id={id} type="number" inputMode="numeric" value={Number.isNaN(value) ? '' : value} aria-invalid={Boolean(error)}
        onChange={(event) => onChange(event.target.value === '' ? NaN : Number(event.target.value))} />
      {error ? <div className="field-error">{error}</div> : hint && <div className="hint">{hint}</div>}
    </div>
  )
}

/** A number that may be left empty: empty means null, and `emptyHint` says what null does. */
function OptionalNumberField({ id, label, unit, value, onChange, error, emptyHint }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}{unit ? ` (${unit})` : ''} · optional</label>
      <input id={id} type="number" inputMode="numeric" value={value === null || Number.isNaN(value) ? '' : value} placeholder={emptyHint}
        aria-invalid={Boolean(error)} onChange={(event) => onChange(event.target.value === '' ? null : Number(event.target.value))} />
      {error ? <div className="field-error">{error}</div> : <div className="hint">Empty: {emptyHint}</div>}
    </div>
  )
}

function TextField({ id, label, value, placeholder, onChange, error }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input id={id} type="text" value={value} placeholder={placeholder} aria-invalid={Boolean(error)} onChange={(event) => onChange(event.target.value)} />
      {error && <div className="field-error">{error}</div>}
    </div>
  )
}

function Segmented({ label, value, options, onChange }) {
  return (
    <div className="field">
      <label>{label}</label>
      <div className="segmented" role="group" aria-label={label}>
        {options.map((option) => (
          <button key={option} type="button" className={value === option ? 'is-active' : ''} aria-pressed={value === option} onClick={() => onChange(option)}>
            {option}
          </button>
        ))}
      </div>
    </div>
  )
}

/**
 * @param {object} props
 * @param {object} props.node
 * @param {object[]} props.peers The other nodes, for the target of Notify single node.
 * @param {boolean} props.isLocked A session is recording: Settings and Capture are read-only, Actions can still change.
 * @param {(nodeId: string, config: object) => void} props.onSave
 * @param {() => void} props.onClose
 */
export default function NodeConfigureDialog({ node, peers, isLocked, onSave, onClose }) {
  const [config, setConfig] = useState(node.config)
  const [tabId, setTabId] = useState(isLocked ? 'actions' : 'settings')

  const errors = useMemo(() => validateConfig(config), [config])
  const hasErrors = Object.keys(errors).length > 0
  const errorKeys = Object.keys(errors)
  const hasSettingsErrors = errorKeys.some((key) => !key.startsWith('capture.') && !key.startsWith('action.'))
  const hasCaptureErrors = errorKeys.some((key) => key.startsWith('capture.'))
  // The tab that holds the first problem; Apply sends the analyst there.
  const errorTabId = hasSettingsErrors ? 'settings' : hasCaptureErrors ? 'capture' : 'actions'
  const periodKb = getDmaPeriodKb(config)

  const set = (patch) => setConfig((previous) => ({ ...previous, ...patch }))
  const setCapture = (patch) => setConfig((previous) => ({ ...previous, capture: { ...previous.capture, ...patch } }))
  const changeProtocol = (protocol) => setCapture({ protocol, ...getProtocolDefaults(protocol) })
  const changeAction = (value) => setAction({
    action: value,
    ...(value === ACTIONS.NOTIFY_ONE && !config.action.targetNodeId && peers.length > 0 ? { targetNodeId: peers[0].id } : {}),
  })
  const setAction = (patch) => setConfig((previous) => ({ ...previous, action: { ...previous.action, ...patch } }))

  const handleApply = () => {
    if (hasErrors) {
      setTabId(errorTabId)
      return
    }
    onSave(node.id, config)
    onClose()
  }

  const { capture, action } = config

  return (
    <NodeDialog
      title={`Configure ${node.config.name || node.id}`}
      subtitle={`${node.role === 'none' ? 'Connected, no role yet' : node.role} · ${node.port} · fw ${node.firmware}`}
      onClose={onClose}
      footer={
        <>
          <span className="modal-note">{hasErrors ? 'Fix the highlighted fields to apply' : isLocked ? 'Session recording: only Actions can be changed' : 'Apply sends only this node a configuration'}</span>
          <button className="btn" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" onClick={handleApply} disabled={hasErrors && tabId === errorTabId}>Apply</button>
        </>
      }
    >
      <div className="configure-card" style={{ '--node-color': config.color }}>
        <TabBar variant="secondary" tabs={TABS} activeId={tabId} onSelect={setTabId} />
        {isLocked && tabId !== 'actions' && (
          <div className="lock-note" role="note">Locked while a session is recording. Stop the session to change these; only Actions can be changed now.</div>
        )}

        {tabId === 'settings' && (
          <fieldset className="configure-pane lock-fieldset" disabled={isLocked}>
            <Toggle id="node-enabled" checked={config.enabled} onChange={(enabled) => set({ enabled })} label="Node enabled" />
            <div className="field-row">
              <div className="field">
                <label htmlFor="node-id">Node ID</label>
                <input id="node-id" type="text" value={node.id} readOnly />
              </div>
              <div className="field">
                <label htmlFor="node-name">Node name</label>
                <input id="node-name" type="text" value={config.name} aria-invalid={Boolean(errors.name)} onChange={(event) => set({ name: event.target.value })} />
                {errors.name && <div className="field-error">{errors.name}</div>}
              </div>
            </div>
            <div className="field">
              <label htmlFor="node-description">Description</label>
              <input id="node-description" type="text" maxLength={DESCRIPTION_MAX_CHARS} value={config.description}
                placeholder="What this node does, e.g. taps the debug UART on header J4" onChange={(event) => set({ description: event.target.value })} />
            </div>

            <h4 className="node-section-title">Capture limits and DMA</h4>
            <div className="field-row">
              <NumberField id="max-capture" label="Max capture size limit" unit={LIMITS.maxCaptureMb.unit} value={config.maxCaptureMb}
                error={errors.maxCaptureMb} hint="The most data the node keeps for one capture."
                onChange={(maxCaptureMb) => set({ maxCaptureMb })} />
              <NumberField id="keep-alive" label="Keep-alive period" unit={LIMITS.keepAliveS.unit} value={config.keepAliveS}
                error={errors.keepAliveS} onChange={(keepAliveS) => set({ keepAliveS })} />
            </div>
            <div className="field-row">
              <NumberField id="dma-buffer" label="DMA buffer size" unit={LIMITS.dmaBufferKb.unit} value={config.dmaBufferKb}
                error={errors.dmaBufferKb} onChange={(dmaBufferKb) => set({ dmaBufferKb })} />
              <NumberField id="dma-periods" label="DMA periods" value={config.dmaPeriods} error={errors.dmaPeriods}
                hint={periodKb !== null && Number.isInteger(periodKb) ? `One period = ${periodKb} KB` : undefined}
                onChange={(dmaPeriods) => set({ dmaPeriods })} />
            </div>

            <div className="field">
              <label>Unique color</label>
              <div className="swatches" role="group" aria-label="Unique color">
                {NODE_COLORS.map((color) => (
                  <button key={color} type="button" className={'swatch' + (config.color === color ? ' is-active' : '')} style={{ background: color }}
                    aria-label={`Color ${color}`} aria-pressed={config.color === color} onClick={() => set({ color })} />
                ))}
              </div>
            </div>
          </fieldset>
        )}

        {tabId === 'capture' && (
          <fieldset className="configure-pane lock-fieldset" disabled={isLocked}>
            <h4 className="node-section-title">Capture · decode a bus on this node</h4>
            <Toggle id="capture-enabled" checked={capture.enabled} onChange={(enabled) => setCapture({ enabled })} label="Enable capture on this node" />
            {capture.enabled ? (
              <>
              <Segmented label="Capture source" value={capture.source} options={CAPTURE_OPTIONS.sources} onChange={(source) => setCapture({ source })} />
              {capture.source === 'Onboard' ? (
                <>
                <h4 className="node-section-title">Capturing configuration</h4>
                <div className="field-row">
                  <SelectField id="cap-rate" label="Sampling rate" value={capture.samplingRateMhz} options={CAPTURE_OPTIONS.samplingRatesMhz}
                    format={(rate) => `${rate}M`} onChange={(samplingRateMhz) => setCapture({ samplingRateMhz })} />
                  <NumberField id="cap-gap" label="Gap time" unit="ms" value={capture.gapTimeMs} error={errors['capture.gapTimeMs']}
                    onChange={(gapTimeMs) => setCapture({ gapTimeMs })} />
                  <NumberField id="cap-pre" label="Pre time" unit="ms" value={capture.preTimeMs} error={errors['capture.preTimeMs']}
                    onChange={(preTimeMs) => setCapture({ preTimeMs })} />
                  <NumberField id="cap-post" label="Post time" unit="ms" value={capture.postTimeMs} error={errors['capture.postTimeMs']}
                    onChange={(postTimeMs) => setCapture({ postTimeMs })} />
                </div>
                <div className="field-row">
                  <OptionalNumberField id="cap-max" label="Max duration" unit="s" value={capture.maxDurationS} error={errors['capture.maxDurationS']}
                    emptyHint="until stop" onChange={(maxDurationS) => setCapture({ maxDurationS })} />
                  <OptionalNumberField id="cap-silence" label="Silence timeout" unit="s" value={capture.silenceTimeoutS} error={errors['capture.silenceTimeoutS']}
                    emptyHint="off" onChange={(silenceTimeoutS) => setCapture({ silenceTimeoutS })} />
                </div>

                <h4 className="node-section-title">Channel config</h4>
                <div className="field-row">
                  <SelectField id="cap-trigger" label="Trigger" value={capture.trigger} options={CAPTURE_OPTIONS.triggers} onChange={(trigger) => setCapture({ trigger })} />
                  <SelectField id="cap-protocol" label="Protocol" value={capture.protocol} options={CAPTURE_OPTIONS.protocols} onChange={changeProtocol} />
                  <SelectField id="cap-channel-type" label="Type" value={capture.channelType} options={CAPTURE_OPTIONS.channelTypes} onChange={(channelType) => setCapture({ channelType })} />
                </div>

                <h4 className="node-section-title">Protocol · {capture.protocol}</h4>
                <div className="field-row">
                  {capture.protocol === 'UART' ? (
                    <SelectField id="cap-baud" label="Baud rate" value={capture.baudRate} options={PROTOCOL_OPTIONS.UART.clocks} onChange={(baudRate) => setCapture({ baudRate })} />
                  ) : (
                    <SelectField id="cap-clock" label="Clock" value={capture.clockHz} options={PROTOCOL_OPTIONS[capture.protocol].clocks}
                      format={(hz) => formatClock(capture.protocol, hz)} onChange={(clockHz) => setCapture({ clockHz })} />
                  )}
                  <SelectField id="cap-protocol-type" label="Type" value={capture.protocolType} options={PROTOCOL_OPTIONS[capture.protocol].types} onChange={(protocolType) => setCapture({ protocolType })} />
                </div>
                <div className="node-sub-title">Protocol config</div>
                {capture.protocol === 'UART' && (
                  <>
                  <div className="field-row">
                    <SelectField id="cap-data" label="Data bits" value={capture.dataBits} options={CAPTURE_OPTIONS.dataBits} onChange={(dataBits) => setCapture({ dataBits })} />
                    <SelectField id="cap-parity" label="Parity" value={capture.parity} options={CAPTURE_OPTIONS.parity} onChange={(parity) => setCapture({ parity })} />
                    <SelectField id="cap-stop" label="Stop bits" value={capture.stopBits} options={CAPTURE_OPTIONS.stopBits} onChange={(stopBits) => setCapture({ stopBits })} />
                  </div>
                  <div className="field-row">
                    <SelectField id="cap-flow" label="Flow control" value={capture.flowControl} options={CAPTURE_OPTIONS.flowControl} onChange={(flowControl) => setCapture({ flowControl })} />
                    <SelectField id="cap-bit" label="Bit order" value={capture.bitOrder} options={CAPTURE_OPTIONS.bitOrder} onChange={(bitOrder) => setCapture({ bitOrder })} />
                    <div className="field" />
                  </div>
                  </>
                )}
                {capture.protocol === 'SPI' && (
                  <div className="field-row">
                    <SelectField id="cap-spi-mode" label="Mode" value={capture.spiMode} options={CAPTURE_OPTIONS.spiModes} onChange={(spiMode) => setCapture({ spiMode })} />
                    <SelectField id="cap-cs" label="Chip select" value={capture.chipSelect} options={CAPTURE_OPTIONS.chipSelects} onChange={(chipSelect) => setCapture({ chipSelect })} />
                    <SelectField id="cap-bit" label="Bit order" value={capture.bitOrder} options={CAPTURE_OPTIONS.bitOrder} onChange={(bitOrder) => setCapture({ bitOrder })} />
                  </div>
                )}
                {capture.protocol === 'I2C' && (
                  <div className="field-row">
                    <SelectField id="cap-addr" label="Address bits" value={capture.addressBits} options={CAPTURE_OPTIONS.addressBits} onChange={(addressBits) => setCapture({ addressBits })} />
                    <div className="field" />
                    <div className="field" />
                  </div>
                )}
                </>
              ) : (
                <div className="hint">Network capture has no node-side settings yet.</div>
              )}
              </>
            ) : (
              <div className="hint">Switch capture on to set the sampling, channel and protocol options.</div>
            )}
          </fieldset>
        )}

        {tabId === 'actions' && (
          <div className="configure-pane">
            <h4 className="node-section-title">Actions · what {config.name || node.id} does when the trigger fires</h4>
            <Toggle id="action-enabled" checked={action.enabled} onChange={(enabled) => setAction({ enabled })} label="Enable action on this node" />
            {action.enabled ? (
              <>
              <div className="field-row">
                <SelectField id="act-action" label="Action" value={action.action} options={ACTION_OPTIONS.actions} onChange={changeAction} />
                <SelectField id="act-trigger" label="Trigger" value={action.trigger} options={ACTION_OPTIONS.triggers} onChange={(trigger) => setAction({ trigger })} />
              </div>
              {TRIGGER_HINTS[action.trigger] && <div className="hint">{TRIGGER_HINTS[action.trigger]}</div>}
              {ACTION_HINTS[action.action] && <div className="hint">{ACTION_HINTS[action.action]}</div>}

              {action.trigger === TRIGGERS.PACKET_MATCH && (
                <TextField id="act-match" label="Match pattern (hex / field)" value={action.matchPattern} placeholder="e.g. AA 55 ?? 01  or  addr==0x50"
                  error={errors['action.matchPattern']} onChange={(matchPattern) => setAction({ matchPattern })} />
              )}
              {action.trigger === TRIGGERS.SCHEDULED && (
                <NumberField id="act-interval" label="Send every" unit="ms" value={action.intervalMs ?? NaN} error={errors['action.intervalMs']}
                  onChange={(intervalMs) => setAction({ intervalMs: Number.isNaN(intervalMs) ? null : intervalMs })} />
              )}
              {action.trigger === TRIGGERS.PEER && (
                <TextField id="act-peer" label="Listen for notification ID" value={action.peerNotificationId} placeholder="e.g. WSN-77C2.armed"
                  error={errors['action.peerNotificationId']} onChange={(peerNotificationId) => setAction({ peerNotificationId })} />
              )}

              {action.action === ACTIONS.INJECT && (
                <>
                <Segmented label="Payload" value={action.payloadMode} options={ACTION_OPTIONS.payloadModes} onChange={(payloadMode) => setAction({ payloadMode })} />
                {action.payloadMode === 'Fixed' ? (
                  <div className="field">
                    <input type="text" aria-label="Payload" value={action.payload} placeholder={'hex, e.g. 3E 01 00 A5  ·  or ASCII in quotes'}
                      onChange={(event) => setAction({ payload: event.target.value })} />
                  </div>
                ) : (
                  <>
                  <div className="field">
                    <textarea aria-label="Payload list" rows={4} value={action.payloadList} placeholder={'one payload per line, e.g.\n3E 01 00 A5\n3E 02 00 5A'}
                      onChange={(event) => setAction({ payloadList: event.target.value })} />
                  </div>
                  <div className="field-row">
                    <SelectField id="act-on-trigger" label="On trigger" value={action.onTrigger} options={ACTION_OPTIONS.listModes} onChange={(onTrigger) => setAction({ onTrigger })} />
                    <div className="field list-count">{parsePayloadList(action.payloadList).length} payloads in list</div>
                  </div>
                  </>
                )}
                </>
              )}

              {action.action === ACTIONS.SCRIPT && (
                <div className="field">
                  <label htmlFor="act-script">Script (runs on the node when the action fires)</label>
                  <textarea id="act-script" rows={6} spellCheck={false} value={action.script} aria-invalid={Boolean(errors['action.script'])}
                    onChange={(event) => setAction({ script: event.target.value })} />
                  {errors['action.script'] && <div className="field-error">{errors['action.script']}</div>}
                </div>
              )}

              {NOTIFY_ACTIONS.includes(action.action) && (
                <>
                {action.action === ACTIONS.NOTIFY_ONE && (
                  <div className="field-row">
                    <div className="field">
                      <label htmlFor="act-target">Target node</label>
                      <select id="act-target" value={action.targetNodeId} aria-invalid={Boolean(errors['action.targetNodeId'])}
                        onChange={(event) => setAction({ targetNodeId: event.target.value })}>
                        <option value="">Choose a node</option>
                        {peers.map((peer) => <option key={peer.id} value={peer.id}>{peer.config.name} · {peer.id}</option>)}
                      </select>
                      {errors['action.targetNodeId'] && <div className="field-error">{errors['action.targetNodeId']}</div>}
                    </div>
                    <TextField id="act-notify-id" label="Notification ID" value={action.notificationId} placeholder={`e.g. ${node.id}.armed`}
                      error={errors['action.notificationId']} onChange={(notificationId) => setAction({ notificationId })} />
                  </div>
                )}
                {action.action !== ACTIONS.NOTIFY_ONE && (
                  <div className="field-row">
                    <TextField id="act-notify-id" label="Notification ID" value={action.notificationId} placeholder={`e.g. ${node.id}.armed`}
                      error={errors['action.notificationId']} onChange={(notificationId) => setAction({ notificationId })} />
                    <TextField id="act-notify-title" label="Title" value={action.notificationTitle} placeholder="e.g. Capture armed"
                      onChange={(notificationTitle) => setAction({ notificationTitle })} />
                  </div>
                )}
                {action.action === ACTIONS.NOTIFY_ONE ? (
                  <div className="field-row">
                    <TextField id="act-notify-title" label="Title" value={action.notificationTitle} placeholder="e.g. Capture armed"
                      onChange={(notificationTitle) => setAction({ notificationTitle })} />
                    <TextField id="act-notify-body" label="Body" value={action.notificationBody} placeholder="short description of the notification"
                      onChange={(notificationBody) => setAction({ notificationBody })} />
                  </div>
                ) : (
                  <TextField id="act-notify-body" label="Body" value={action.notificationBody} placeholder="short description of the notification"
                    onChange={(notificationBody) => setAction({ notificationBody })} />
                )}
                </>
              )}
              </>
            ) : (
              <div className="hint">Switch the action on to choose what it does and when it fires.</div>
            )}
          </div>
        )}
      </div>
    </NodeDialog>
  )
}
