/**
 * Module: sessionForm
 * Purpose: The session setup form's values, its checks and the request
 *          bodies built from it. The same rules as the Backend, so most
 *          mistakes are shown before anything is sent.
 * Owner: Full Stack team
 */

// The protection circuit and level shifter accept this range (Backend: app/config.py).
export const VOLTAGE_MIN_V = 1.8
export const VOLTAGE_MAX_V = 5.0
export const VOLTAGE_STEP_V = 0.1
export const NAME_MAX = 100
export const NOTES_MAX = 1000

/** Value of the "Saved DUT" select meaning "a new DUT". */
export const NEW_DUT = ''

export function emptyForm() {
  return {
    dutId: NEW_DUT,
    dutName: '',
    dutModel: '',
    voltage: '',
    dutNotes: '',
    sessionName: '',
    analyst: '',
  }
}

/** Copy a saved DUT's details into the form (or clear them for a new DUT). */
export function withDut(form, dut) {
  if (!dut) return { ...form, dutId: NEW_DUT, dutName: '', dutModel: '', voltage: '', dutNotes: '' }
  return {
    ...form,
    dutId: dut.dut_id,
    dutName: dut.name,
    dutModel: dut.model || '',
    voltage: String(dut.voltage_v),
    dutNotes: dut.notes || '',
  }
}

/**
 * Check the voltage text. Returns an error message, or null when valid.
 * @param {string} text
 */
export function checkVoltage(text) {
  const trimmed = String(text).trim()
  if (trimmed === '') return 'Voltage is required.'
  const value = Number(trimmed)
  if (!Number.isFinite(value)) return 'Voltage must be a number, e.g. 3.3.'
  if (value < VOLTAGE_MIN_V || value > VOLTAGE_MAX_V) {
    return `Voltage must be between ${VOLTAGE_MIN_V} and ${VOLTAGE_MAX_V.toFixed(1)} V.`
  }
  const steps = value / VOLTAGE_STEP_V
  if (Math.abs(steps - Math.round(steps)) > 1e-6) {
    return `Voltage must be in ${VOLTAGE_STEP_V} V steps, e.g. 3.3.`
  }
  return null
}

/**
 * Every problem in the form, by field name. Empty object when valid.
 * @returns {Record<string, string>}
 */
export function validateSessionForm(form) {
  const errors = {}
  // A saved DUT is used as it is (it cannot be edited); the Backend re-checks its voltage.
  if (form.dutId === NEW_DUT) Object.assign(errors, validateNewDut(form))
  const sessionName = form.sessionName.trim()
  if (!sessionName) errors.sessionName = 'Session name is required.'
  else if (sessionName.length > NAME_MAX) errors.sessionName = `At most ${NAME_MAX} characters.`
  const analyst = form.analyst.trim()
  if (!analyst) errors.analyst = 'Enter the analyst name.'
  else if (analyst.length > NAME_MAX) errors.analyst = `At most ${NAME_MAX} characters.`
  return errors
}

/** Problems in the details of a new DUT, by field name. */
export function validateNewDut(form) {
  const errors = {}
  const name = form.dutName.trim()
  if (!name) errors.dutName = 'DUT name is required.'
  else if (name.length > NAME_MAX) errors.dutName = `At most ${NAME_MAX} characters.`
  if (form.dutModel.trim().length > NAME_MAX) errors.dutModel = `At most ${NAME_MAX} characters.`
  const voltageError = checkVoltage(form.voltage)
  if (voltageError) errors.voltage = voltageError
  if (form.dutNotes.trim().length > NOTES_MAX) errors.dutNotes = `At most ${NOTES_MAX} characters.`
  return errors
}

/** Body for POST /duts (a new DUT). */
export function toDutPayload(form) {
  return {
    name: form.dutName.trim(),
    model: form.dutModel.trim() || null,
    // Snap to the step without float noise: 3.3, never 3.3000000000000003.
    voltage_v: Number((Math.round(Number(form.voltage) / VOLTAGE_STEP_V) * VOLTAGE_STEP_V).toFixed(6)),
    notes: form.dutNotes.trim() || null,
  }
}

/** Body for POST /sessions. */
export function toSessionPayload(form, dutId) {
  return {
    name: form.sessionName.trim(),
    analyst: form.analyst.trim(),
    dut_id: dutId,
  }
}

/** A starting session name, e.g. "Session 2026-12-03 14:05". */
export function defaultSessionName(date = new Date()) {
  const pad = (number) => String(number).padStart(2, '0')
  return (
    `Session ${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ` +
    `${pad(date.getHours())}:${pad(date.getMinutes())}`
  )
}
