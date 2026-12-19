/**
 * Module: PacketDetails
 * Purpose: The selected packet exactly as the wiresploit-event schema
 *          defines it (the same document the node sends and Elasticsearch
 *          stores): schema field names, schema order, unmodified values.
 *          "Fields" lists them; "JSON" shows the raw document.
 * Owner: Full Stack team
 */
import { useState } from 'react'
import EventTypeTag from './EventTypeTag.jsx'
import { EVENT_FIELDS, stringifyEventJson, toSchemaEvent } from '../../../shared/lib/eventJson.js'

const VIEW_MODES = [
  { id: 'fields', label: 'Fields' },
  { id: 'json', label: 'JSON' },
]

/**
 * One value as written in the document: strings without quotes (empty
 * strings marked), numbers and BigInts digit for digit, booleans as
 * true/false, nested objects as compact JSON.
 * @param {object} props
 * @param {any} props.value
 */
function FieldValue({ value }) {
  if (value === undefined) return <span className="field-missing">missing</span>
  if (value === null) return <span className="field-type">null</span>
  if (value === '') return <span className="field-missing">empty</span>
  if (typeof value === 'boolean' || typeof value === 'number' || typeof value === 'bigint') {
    return <span className="field-type">{String(value)}</span>
  }
  if (typeof value === 'object') return stringifyEventJson(value)
  return String(value)
}

/**
 * @param {object} props
 * @param {object} props.packet
 */
function SchemaFields({ packet }) {
  const psf = packet.psf && typeof packet.psf === 'object' ? packet.psf : null
  const psfKeys = psf ? Object.keys(psf) : []

  return (
    <dl className="kv-grid schema-fields">
      {EVENT_FIELDS.filter((field) => field !== 'psf').map((field) => (
        <div className="kv-row" key={field}>
          <dt>{field}</dt>
          <dd>
            <FieldValue value={packet[field]} />
          </dd>
        </div>
      ))}

      <div className="kv-row is-group">
        <dt>psf</dt>
        <dd className="faint">
          {psf ? `${psfKeys.length} protocol-specific ${psfKeys.length === 1 ? 'field' : 'fields'}` : <FieldValue value={packet.psf} />}
        </dd>
      </div>
      {psfKeys.map((key) => (
        <div className="kv-row is-nested" key={`psf.${key}`}>
          <dt>{key}</dt>
          <dd>
            <FieldValue value={psf[key]} />
          </dd>
        </div>
      ))}
    </dl>
  )
}

/**
 * @param {object} props
 * @param {object | null} props.packet The selected packet, or null.
 */
export default function PacketDetails({ packet }) {
  const [viewMode, setViewMode] = useState('fields')
  const [copyState, setCopyState] = useState('idle')

  if (!packet) return <div className="empty-hint">Select a packet to inspect its fields.</div>

  const documentJson = stringifyEventJson(toSchemaEvent(packet), 2)

  async function copyDocument() {
    try {
      await navigator.clipboard.writeText(documentJson)
      setCopyState('copied')
    } catch {
      setCopyState('failed')
    }
    setTimeout(() => setCopyState('idle'), 1500)
  }

  return (
    <div className="packet-details">
      <div className="packet-details-head">
        <div className="packet-details-title">
          <EventTypeTag eventType={packet.event_type} />
          {packet.protocol && <span className="mono">{packet.protocol}</span>}
          <span className="faint mono">#{packet.rowNumber ?? packet.id}</span>
          {packet.late && (
            <span
              className="late-badge"
              title="Arrived after newer packets were already shown; placed at its timestamp."
            >
              late
            </span>
          )}
        </div>
        <div className="packet-details-actions">
          {VIEW_MODES.map((mode) => (
            <button
              key={mode.id}
              type="button"
              className={'chip' + (viewMode === mode.id ? ' is-on' : '')}
              onClick={() => setViewMode(mode.id)}
            >
              {mode.label}
            </button>
          ))}
          {viewMode === 'json' && (
            <button type="button" className="chip" onClick={copyDocument}>
              {copyState === 'copied' ? 'Copied' : copyState === 'failed' ? 'Copy failed' : 'Copy'}
            </button>
          )}
        </div>
      </div>

      {packet.malformed && (
        <div className="banner-warn">Malformed: payload_hex is missing or invalid.</div>
      )}

      {viewMode === 'fields' ? (
        <SchemaFields packet={packet} />
      ) : (
        <pre className="schema-json">{documentJson}</pre>
      )}
    </div>
  )
}
