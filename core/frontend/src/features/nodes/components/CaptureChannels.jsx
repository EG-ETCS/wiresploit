/**
 * Module: CaptureChannels
 * Purpose: The Capture tab of the Node settings dialog: turn on the channels that
 *          are wired, say what each one is and which bus it belongs to, set
 *          each bus's decoder settings and the sample rate. Laid out like a
 *          logic analyzer app (prototype: docs/proposals/node-channel-config/).
 *          The protocols, wire types and decoder options are the ones the
 *          Node's sigrok reported (D-40).
 * Owner: Full Stack team
 */
import { useState } from 'react'
import { LANES } from '../../../shared/theme/lanes.js'
import {
  BASE_GPIO, BUILTIN_CATALOG, DETAILED_DECODERS, OPTION_SUGGESTIONS, RAW, WIRE_COLORS, allowedRates,
  busOptions, decoderOf, fitsWidths, groupBuses, optionFields, optionValue, placeChannel, protocolLabel,
  protocolMenu, recordedWidth,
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

function decoderOption(decoder) {
  const label = decoder.name && decoder.name.toLowerCase() !== decoder.id ? `${decoder.name} (${decoder.id})` : decoder.name || decoder.id
  return <option key={decoder.id} value={decoder.id} title={decoder.long_name}>{label}</option>
}

/** The protocol menu of one channel: common decoders, all others, Raw. */
function ProtocolSelect({ catalog, filter, value, disabled, label, onChange }) {
  const menu = protocolMenu(catalog, filter, [value])
  const missing = value !== RAW && !decoderOf(catalog, value)
  return (
    <select className="input" value={value} disabled={disabled} aria-label={label} onChange={(event) => onChange(event.target.value)}>
      {missing && <option value={value}>{value} (not on this Node)</option>}
      {menu.common.length > 0 && <optgroup label="Common">{menu.common.map(decoderOption)}</optgroup>}
      {menu.others.length > 0 && <optgroup label="All decoders">{menu.others.map(decoderOption)}</optgroup>}
      {menu.raw && <option value={RAW}>Raw (not decoded)</option>}
    </select>
  )
}

/** One decoder option: a list when sigrok gives its values, else a number or text field. */
function OptionField({ bus, option, value, disabled, onChange }) {
  const id = `opt-${bus.name}-${option.id}`
  const suggestions = OPTION_SUGGESTIONS[option.id]
  let control
  if (option.values) {
    control = (
      <select id={id} value={String(value)} disabled={disabled}
        onChange={(event) => onChange(option.values.find((choice) => String(choice) === event.target.value))}>
        {option.values.map((choice) => <option key={String(choice)} value={String(choice)}>{readable(choice)}</option>)}
      </select>
    )
  } else {
    control = (
      <>
        <input id={id} className="input" type="text" inputMode={typeof option.default === 'number' ? 'decimal' : undefined}
          value={value ?? ''} placeholder={option.default ?? ''} disabled={disabled}
          list={suggestions ? `${id}-list` : undefined}
          onChange={(event) => onChange(optionValue(option, event.target.value))} />
        {suggestions && <datalist id={`${id}-list`}>{suggestions.map((choice) => <option key={choice} value={choice} />)}</datalist>}
      </>
    )
  }
  return (
    <div className="field">
      <label htmlFor={id} title={option.id}>{option.desc || readable(option.id)}</label>
      {control}
    </div>
  )
}

/**
 * @param {object} props
 * @param {object} props.capture The capture state (lib/captureConfig.js).
 * @param {(capture: object) => void} props.onChange
 * @param {boolean} props.disabled True while a session is running.
 * @param {{available: boolean|null, reason?: string, widths: number[]}} [props.limits] The logic analyzer's limits (onboardLimits).
 * @param {object} [props.catalog] The Node's decoders (decoderCatalog); the built-in UART, SPI and I2C by default.
 */
export default function CaptureChannels({
  capture, onChange, disabled = false, limits = { available: null, widths: [1, 2, 4, 8] }, catalog = BUILTIN_CATALOG,
}) {
  const [note, setNote] = useState('')
  const [filter, setFilter] = useState('')
  const missing = limits.available === false
  disabled = disabled || missing
  const width = recordedWidth(capture.channels)
  const rates = allowedRates(width || 1)
  const buses = groupBuses(capture, catalog)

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
    const protocol = decoderOf(catalog, entry.protocol) ? entry.protocol : RAW
    return setChannel(entry.channel, {
      on: true,
      name: entry.name || `ch${entry.channel}`,
      protocol,
      ...placeChannel(capture, entry.channel, protocol, catalog),
    })
  }
  const setOption = (bus, key, value) => onChange({
    ...capture,
    options: { ...capture.options, [bus.name]: { ...busOptions(capture, bus, catalog), [key]: value } },
  })
  const decoderCount = catalog.byId.size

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
        <>
          <div className="decoder-filter">
            <input className="input" type="search" value={filter} placeholder="Find a decoder: can, 1-wire, jtag"
              aria-label="Find a decoder" onChange={(event) => setFilter(event.target.value)} />
            <span className="hint">
              {catalog.reported
                ? `${decoderCount} decoders from this Node's sigrok-cli${catalog.version ? ` ${catalog.version}` : ''}.`
                : 'This Node has not reported its decoders yet: UART, SPI and I2C only.'}
            </span>
          </div>
          <div className="channel-table" role="table" aria-label="Channels that are on">
            <div className="channel-row is-head" role="row">
              <span role="columnheader">Channel</span><span role="columnheader">Name</span>
              <span role="columnheader">Protocol</span><span role="columnheader">Type</span>
              <span role="columnheader">Bus</span>
            </div>
            {capture.channels.filter((entry) => entry.on).map((entry) => {
              const decoder = decoderOf(catalog, entry.protocol)
              const wires = decoder ? decoder.channels : [{ id: entry.type, name: entry.type, required: false }]
              return (
                <div key={entry.channel} className="channel-row" role="row">
                  <span role="cell" className="channel-id"><WireMark channel={entry.channel} />
                    <span>ch{entry.channel}<small>GPIO{BASE_GPIO + entry.channel} · {WIRE_COLORS[entry.channel].name}</small></span></span>
                  <span role="cell"><input className="input" type="text" maxLength={32} value={entry.name} disabled={disabled}
                    aria-label={`Channel ${entry.channel} name`} placeholder={`ch${entry.channel}`}
                    onChange={(event) => setChannel(entry.channel, { name: event.target.value })} /></span>
                  <span role="cell" className="channel-protocol">
                    <LaneMark protocol={entry.protocol} />
                    <ProtocolSelect catalog={catalog} filter={filter} value={entry.protocol} disabled={disabled}
                      label={`Channel ${entry.channel} protocol`}
                      onChange={(protocol) => setChannel(entry.channel, { protocol, ...placeChannel(capture, entry.channel, protocol, catalog) })} />
                  </span>
                  <span role="cell"><select className="input" value={entry.type} disabled={disabled} aria-label={`Channel ${entry.channel} type`}
                    onChange={(event) => setChannel(entry.channel, { type: event.target.value })}>
                    {wires.map((wire) => (
                      <option key={wire.id} value={wire.id} title={wire.desc}>
                        {wire.id}{wire.name && wire.name.toLowerCase() !== wire.id ? ` (${wire.name})` : ''}{wire.required ? ' · required' : ''}
                      </option>
                    ))}
                  </select></span>
                  <span role="cell"><input className="input" type="text" maxLength={32} value={entry.bus} disabled={disabled}
                    aria-label={`Channel ${entry.channel} bus`} placeholder="bus name"
                    onChange={(event) => setChannel(entry.channel, { bus: event.target.value })} /></span>
                </div>
              )
            })}
          </div>
        </>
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
        const options = busOptions(capture, bus, catalog)
        const fields = optionFields(catalog, bus.protocol)
        const decoder = decoderOf(catalog, bus.protocol)
        return (
          <section key={bus.name || bus.problems[0]} className="decoder-card">
            <div className="decoder-head">
              <LaneMark protocol={bus.protocol} />
              <b>{bus.name || 'No bus name'}</b>
              <span className="hint">{protocolLabel(catalog, bus.protocol)}{decoder?.long_name && bus.protocol !== RAW ? `: ${decoder.long_name}` : ''}</span>
              <span className="decoder-wires">{Object.entries(bus.wires).map(([wire, ch]) => `${wire}=ch${ch}`).join(' ')}</span>
            </div>
            {bus.name && fields.length > 0 && (
              <div className="field-row">
                {fields.map((option) => (
                  <OptionField key={option.id} bus={bus} option={option} value={options[option.id]} disabled={disabled}
                    onChange={(value) => setOption(bus, option.id, value)} />
                ))}
              </div>
            )}
            {bus.protocol === RAW && <p className="hint">Not decoded. Each burst gives one event when this line moved.</p>}
            {decoder && bus.protocol !== RAW && !DETAILED_DECODERS.has(bus.protocol) && (
              <p className="hint">Decoded by sigrok. Each event holds the decoder's annotations; bytes are kept when the decoder prints them.</p>
            )}
            {bus.problems.map((problem) => <div key={problem} className="field-error">{problem}</div>)}
          </section>
        )
      })}
    </div>
  )
}
