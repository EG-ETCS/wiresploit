// Same query semantics as backend app/session/event_search.py.
const aliases = { node: 'node_id', event: 'event_type', length: 'length_bytes', ascii: 'payload' }
const fields = new Set(['payload', 'hex', 'all', 'protocol', 'node_id', 'event_type', 'length_bytes', 'duration', 'timestamp', 'timestamp_ns', 'session_id', 'dut_id', 'payload_hex', 'psf'])
const ignored = new Set(['id', 'rowNumber', 'isLive', 'late'])
function decodeHex(value) {
  const clean = String(value ?? '').replace(/[\s:]/g, '')
  if (!/^(?:[0-9a-fA-F]{2})+$/.test(clean)) return null
  return clean.toLowerCase()
}
function payloadText(packet) {
  const hex = decodeHex(packet.payload_hex) || ''
  return (hex.match(/../g) || []).map(pair => String.fromCharCode(parseInt(pair, 16))).join('').toLowerCase()
}
function contains(value, needle) {
  if (value == null) return false
  if (typeof value === 'object') return Object.values(value).some(child => contains(child, needle))
  return String(value).toLowerCase().includes(needle)
}
function valueAt(event, field) {
  const parts = field.split('.')
  let value = event
  for (let i = 0; i < parts.length; i++) {
    if (!value || typeof value !== 'object') return undefined
    const remaining = parts.slice(i).join('.')
    if (Object.hasOwn(value, remaining)) return value[remaining]
    value = value[parts[i]]
  }
  return value
}
export function parseSearch(query) {
  const groups = [[]]
  let current = ''
  for (const part of query.trim().split(/("(?:[^"\\]|\\.)*"|\s+AND\s+|\s+OR\s+)/)) {
    if (part !== part.trim() && ['AND', 'OR'].includes(part.trim())) {
      groups.at(-1).push(current.trim()); current = ''
      if (part.trim() === 'OR') groups.push([])
    } else current += part
  }
  groups.at(-1).push(current.trim())
  return groups.map(group => group.map(raw => {
    const negate = raw.startsWith('NOT ')
    const term = negate ? raw.slice(4).trim() : raw
    const match = term.match(/^([A-Za-z_][\w.]*|):/)
    let field = match ? match[1].toLowerCase() || 'payload' : 'payload'
    field = aliases[field] || field
    let value = match ? term.slice(match[0].length).trim() : term
    if (!fields.has(field) && !field.startsWith('psf.')) throw new Error(`Unknown search field: ${field}`)
    if (value.startsWith('"') && value.endsWith('"') && value.length >= 2) value = value.slice(1, -1).replace(/\\"/g, '"').replace(/\\\\/g, '\\')
    else if (value.includes('"')) throw new Error('Unclosed or misplaced quote')
    if (!value) throw new Error('Search condition requires a value')
    if (field === 'hex') {
      value = decodeHex(value)
      if (!value) throw new Error('HEX requires complete byte pairs, e.g. hex:FF AA 01')
    } else value = value.toLowerCase()
    return {field, value, negate}
  }))
}
function matchClause(packet, {field, value}) {
  if (field === 'payload') return payloadText(packet).includes(value)
  if (field === 'hex') {
    const hex = decodeHex(packet.payload_hex) || ''
    for (let i = 0; i + value.length <= hex.length; i += 2) if (hex.startsWith(value, i)) return true
    return false
  }
  if (field === 'all') return payloadText(packet).includes(value) || Object.entries(packet).some(([key, child]) => !ignored.has(key) && contains(child, value))
  const actual = valueAt(packet, field)
  if (actual == null) return false
  return ['psf', 'payload_hex'].includes(field) ? contains(actual, value) : String(actual).toLowerCase() === value
}
export function compileSearch(query) {
  const groups = parseSearch(query)
  return packet => groups.some(group => group.every(clause => matchClause(packet, clause) !== clause.negate))
}
export function payloadHighlightTerm(query) {
  try { return parseSearch(query).flat().find(clause => !clause.negate && ['payload', 'all'].includes(clause.field))?.value || '' }
  catch { return '' }
}
