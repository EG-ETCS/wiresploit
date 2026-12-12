/**
 * Module: CaptureChannels
 * Purpose: The Capture tab of the Node settings dialog: turn on the channels that
 *          are wired, say what each one is and which bus it belongs to, set
 *          each bus's decoder settings and the sample rate. Laid out like a
 *          logic analyzer app (prototype: docs/proposals/node-channel-config/).
 * Owner: Full Stack team
 */
import { useState } from 'react'
import { LANES } from '../../../shared/theme/lanes.js'
import {
  BASE_GPIO, OPTION_FIELDS, PROTOCOL_LABELS, TYPES, WIRE_COLORS, allowedRates, busOptions,
  fitsWidths, groupBuses, placeChannel, recordedWidth,
} from '../lib/captureConfig.js'

function readable(value) {
  return String(value).replaceAll('_', ' ')
}

/** The channel's probe wire color (WIRE_COLORS), so the screen matches the harness. */
function WireMark({ channel }) {
  const wire = WIRE_COLORS[channel]
  return <span className={'wire-mark' + (wire.name === 'black' ? ' is-black' : '')} style={{ background: wire.color }}
    title={`${wire.name} wire`} aria-hidden="true" />
}

function LaneMark({ protocol }) {
  const color = LANES[protocol]?.color
  return <span className={'lane-mark' + (color ? '' : ' is-raw')} style={color ? { background: color } : undefined} aria-hidden="true" />
}

/**
 * @param {object} props
 * @param {object} props.capture The capture state (lib/captureConfig.js).
 * @param {(capture: object) => void} props.onChange
 * @param {boolean} props.disabled True while a session is running.
 * @param {{available: boolean|null, reason?: string, widths: number[]}} [props.limits] The logic analyzer's limits (onboardLimits).
 */
export default function CaptureChannels({ capture, onChange, disabled = false, limits = { available: null, widths: [1, 2, 4, 8] } }) {
  const [note, setNote] = useState('')
  const missing = limits.available === false
  disabled = disabled || missing
  const width = recordedWidth(capture.channels)
  const rates = allowedRates(width || 1)
  const buses = groupBuses(capture)

  const setChannel = (index, patch) => {
    const channels = capture.channels.map((entry) => entry.channel === index ? { ...entry, ...patch } : entry)
    const next = { ...capture, channels }
    // Turning on a channel past the block may lower the highest allowed rate.
    const nextWidth = recordedWidth(channels)
    const limit = Math.max(...allowedRates(nextWidth || 1))
    if (next.rateMSa > limit) next.rateMSa = limit
    onChange(next)
  }
  // A channel that is turned on, or given a protocol, joins the bus of that
  // protocol that still lacks a wire (placeChannel), so SPI and I2C wires on
  // several channels form one decoder without typing bus names.
  const toggle = (entry) => {
    if (entry.on) { setNote(''); return setChannel(entry.channel, { on: false }) }
    const channels = capture.channels.map((other) => other.channel === entry.channel ? { ...other, on: true } : other)
    if (!fitsWidths({ ...capture, channels }, limits.widths)) {
      setNote(`This Node's logic analyzer records up to ${Math.max(...limits.widths)} channels.`)
      return undefined
    }
    setNote('')
    return setChannel(entry.channel, {
      on: true,
      name: entry.name || `ch${entry.channel}`,
      ...placeChannel(capture, entry.channel, entry.protocol),
    })
  }
  const setOption = (bus, key, value) => onChange({
    ...capture,
    options: { ...capture.options, [bus.name]: { ...busOptions(capture, bus), [key]: value } },
  })

  return (
    <div className="capture-channels">
      {missing && <p className="field-error" role="status">No logic analyzer on this Node: {limits.reason || 'unavailable'}</p>}
      <h4 className="node-section-title">Channels</h4>
      <p className="hint">Turn on the channels you wired. GPIO = channel + {BASE_GPIO}. Colors follow the probe wire code: ch0 black, ch1 brown, ch2 red, ch3 orange, ch4 yellow, ch5 green, ch6 blue, ch7 violet. Pi GPIO is 3.3 V only: connect a DUT through the 74LVC245 buffer.</p>
      <div className="channel-grid" role="group" aria-label="Turn channels on or off">
        {capture.channels.map((entry) => (
          <button key={entry.channel} type="button" disabled={disabled}
            className={'channel-button' + (entry.on ? ' is-on' : '') + (!entry.on && entry.channel < width ? ' is-recorded' : '')
              + (WIRE_COLORS[entry.channel].name === 'black' ? ' is-black-wire' : '')}
            style={{ '--wire': WIRE_COLORS[entry.channel].color }}
            aria-pressed={entry.on}
            aria-label={`Channel ${entry.channel}, ${WIRE_COLORS[entry.channel].name} wire, GPIO ${BASE_GPIO + entry.channel}, ${entry.on ? 'on' : 'off'}`}
            onClick={() => toggle(entry)}>
            <WireMark channel={entry.channel} />
            <span className="channel-number">{entry.channel}</span>
            <span className="channel-gpio">GPIO{BASE_GPIO + entry.channel}</span>
          </button>
        ))}
      </div>

      {note && <p className="field-error" role="status">{note}</p>}
      {width === 0 ? <p className="hint">No channel is on.</p> : (
        <div className="channel-table" role="table" aria-label="Channels that are on">
          <div className="channel-row is-head" role="row">
            <span role="columnheader">Channel</span><span role="columnheader">Name</span>
            <span role="columnheader">Protocol</span><span role="columnheader">Type</span>
            <span role="columnheader">Bus</span>
          </div>
          {capture.channels.filter((entry) => entry.on).map((entry) => (
            <div key={entry.channel} className="channel-row" role="row">
              <span role="cell" className="channel-id"><WireMark channel={entry.channel} />
                <span>ch{entry.channel}<small>GPIO{BASE_GPIO + entry.channel} · {WIRE_COLORS[entry.channel].name}</small></span></span>
              <span role="cell"><input className="input" type="text" maxLength={32} value={entry.name} disabled={disabled}
                aria-label={`Channel ${entry.channel} name`} placeholder={`ch${entry.channel}`}
                onChange={(event) => setChannel(entry.channel, { name: event.target.value })} /></span>
              <span role="cell" className="channel-protocol">
                <LaneMark protocol={entry.protocol} />
                <select className="input" value={entry.protocol} disabled={disabled} aria-label={`Channel ${entry.channel} protocol`}
                  onChange={(event) => setChannel(entry.channel, {
                    protocol: event.target.value, ...placeChannel(capture, entry.channel, event.target.value),
                  })}>
                  {Object.keys(TYPES).map((protocol) => <option key={protocol} value={protocol}>{PROTOCOL_LABELS[protocol]}</option>)}
                </select>
              </span>
              <span role="cell"><select className="input" value={entry.type} disabled={disabled} aria-label={`Channel ${entry.channel} type`}
                onChange={(event) => setChannel(entry.channel, { type: event.target.value })}>
                {TYPES[entry.protocol].map((type) => <option key={type} value={type}>{type}</option>)}
              </select></span>
              <span role="cell"><input className="input" type="text" maxLength={32} value={entry.bus} disabled={disabled}
                aria-label={`Channel ${entry.channel} bus`} placeholder="bus name"
                onChange={(event) => setChannel(entry.channel, { bus: event.target.value })} /></span>
            </div>
          ))}
        </div>
      )}

      <h4 className="node-section-title">Sample rate</h4>
      <div className="field-row">
        <div className="field">
          <label htmlFor="cap-rate">Rate</label>
          <select id="cap-rate" value={capture.rateMSa} disabled={disabled || width === 0}
            onChange={(event) => onChange({ ...capture, rateMSa: Number(event.target.value) })}>
            {rates.map((rate) => <option key={rate} value={rate}>{rate} MSa/s</option>)}
          </select>
          <div className="hint">
            {width === 1 ? `Records ch0 (1 channel), up to ${Math.max(...rates)} MSa/s.`
              : width ? `Records ch0–ch${width - 1} (${width} channels), up to ${Math.max(...rates)} MSa/s.` : ''}
          </div>
        </div>
        {[['gap', 'Gap'], ['pre', 'Pre'], ['post', 'Post']].map(([key, label]) => (
          <div className="field" key={key}>
            <label htmlFor={`cap-${key}`}>{label}</label>
            <input id={`cap-${key}`} type="text" value={capture[key]} disabled={disabled}
              onChange={(event) => onChange({ ...capture, [key]: event.target.value.trim() })} />
          </div>
        ))}
      </div>

      <h4 className="node-section-title">Decoders</h4>
      <p className="hint">One per bus. Channels with the same bus name form one decoder.</p>
      {buses.length === 0 && <p className="hint">Turn on a channel to add a decoder.</p>}
      {buses.map((bus) => {
        const options = busOptions(capture, bus)
        return (
          <section key={bus.name || bus.problems[0]} className="decoder-card">
            <div className="decoder-head">
              <LaneMark protocol={bus.protocol} />
              <b>{bus.name || 'No bus name'}</b>
              <span className="hint">{PROTOCOL_LABELS[bus.protocol]}</span>
              <span className="decoder-wires">{Object.entries(bus.wires).map(([wire, ch]) => `${wire}=ch${ch}`).join(' ')}</span>
            </div>
            {bus.name && OPTION_FIELDS[bus.protocol].length > 0 && (
              <div className="field-row">
                {OPTION_FIELDS[bus.protocol].map(([key, label, choices]) => (
                  <div className="field" key={key}>
                    <label htmlFor={`opt-${bus.name}-${key}`}>{label}</label>
                    <select id={`opt-${bus.name}-${key}`} value={options[key]} disabled={disabled}
                      onChange={(event) => setOption(bus, key, typeof choices[0] === 'number' ? Number(event.target.value) : event.target.value)}>
                      {choices.map((choice) => <option key={choice} value={choice}>{readable(choice)}</option>)}
                    </select>
                  </div>
                ))}
              </div>
            )}
            {bus.protocol === 'raw' && <p className="hint">Not decoded. Each burst gives one event when this line moved.</p>}
            {bus.problems.map((problem) => <div key={problem} className="field-error">{problem}</div>)}
          </section>
        )
      })}
    </div>
  )
}
