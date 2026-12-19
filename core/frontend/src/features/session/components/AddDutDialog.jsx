/**
 * Module: AddDutDialog
 * Purpose: Add a DUT from the DUTs page: name, model / board, voltage and
 *          notes. The Core assigns the DUT ID. A saved DUT is never edited
 *          (C-01), so this only creates.
 * Owner: Full Stack team
 */
import { useEffect, useRef, useState } from 'react'
import { createDut } from '../api.js'
import {
  NAME_MAX, NOTES_MAX, VOLTAGE_MAX_V, VOLTAGE_MIN_V, VOLTAGE_STEP_V, emptyForm, toDutPayload, validateNewDut,
} from '../lib/sessionForm.js'
import '../session.css'

const FIELD_ORDER = ['dutName', 'dutModel', 'voltage', 'dutNotes']

/**
 * @param {object} props
 * @param {() => void} props.onClose
 * @param {(dut: object) => void} props.onAdded Called with the saved DUT.
 */
export default function AddDutDialog({ onClose, onAdded }) {
  const [form, setForm] = useState(emptyForm)
  const [errors, setErrors] = useState({})
  const [formError, setFormError] = useState(null)
  const [isSaving, setIsSaving] = useState(false)
  const dialogRef = useRef(null)

  useEffect(() => {
    dialogRef.current?.querySelector('#add-dut-dutName')?.focus()
  }, [])
  useEffect(() => {
    const onEscape = (event) => event.key === 'Escape' && !isSaving && onClose()
    window.addEventListener('keydown', onEscape)
    return () => window.removeEventListener('keydown', onEscape)
  }, [isSaving, onClose])

  const props = (field) => ({
    id: `add-dut-${field}`,
    value: form[field],
    'aria-invalid': errors[field] ? true : undefined,
    onChange: (event) => {
      const value = event.target.value
      setForm((previous) => ({ ...previous, [field]: value }))
      setErrors((previous) => ({ ...previous, [field]: undefined }))
    },
  })

  const submit = async (event) => {
    event.preventDefault()
    setFormError(null)
    const found = validateNewDut(form)
    setErrors(found)
    const first = FIELD_ORDER.find((field) => found[field])
    if (first) {
      dialogRef.current?.querySelector(`#add-dut-${first}`)?.focus()
      return
    }
    setIsSaving(true)
    try {
      onAdded(await createDut(toDutPayload(form)))
    } catch (error) {
      setFormError(String(error.message || error))
      setIsSaving(false)
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && !isSaving && onClose()}>
      <div ref={dialogRef} className="modal panel" role="dialog" aria-modal="true" aria-labelledby="add-dut-title">
        <div className="modal-header">
          <div>
            <h2 id="add-dut-title">Add DUT</h2>
            <p className="hint">A saved DUT cannot be changed later. For another device or voltage, add a new DUT.</p>
          </div>
          <button type="button" className="btn btn-icon" onClick={onClose} disabled={isSaving} aria-label="Close">×</button>
        </div>
        <form onSubmit={submit} noValidate>
          <fieldset className="modal-section" disabled={isSaving}>
            <div className="field-row">
              <Field label="Name" required error={errors.dutName} field="dutName">
                <input type="text" maxLength={NAME_MAX} placeholder="e.g. Smart lock" {...props('dutName')} />
              </Field>
              <Field label="Model / board" error={errors.dutModel} field="dutModel">
                <input type="text" maxLength={NAME_MAX} placeholder="e.g. ESP32-WROOM" {...props('dutModel')} />
              </Field>
            </div>
            <Field label="Voltage (V)" required error={errors.voltage} field="voltage"
              hint={`${VOLTAGE_MIN_V}–${VOLTAGE_MAX_V.toFixed(1)} V in ${VOLTAGE_STEP_V} V steps (protection circuit range).`}>
              <input type="number" inputMode="decimal" min={VOLTAGE_MIN_V} max={VOLTAGE_MAX_V} step={VOLTAGE_STEP_V}
                placeholder="3.3" className="voltage-input" {...props('voltage')} />
            </Field>
            <Field label="Notes" error={errors.dutNotes} field="dutNotes">
              <textarea rows={3} maxLength={NOTES_MAX} placeholder="e.g. UART pads near U3" {...props('dutNotes')} />
            </Field>
          </fieldset>
          {formError && <div className="error-text" role="alert">{formError}</div>}
          <div className="button-row modal-actions">
            <button type="button" className="btn" onClick={onClose} disabled={isSaving}>Cancel</button>
            <button type="submit" className="btn btn-primary" disabled={isSaving}>{isSaving ? 'Saving…' : 'Add DUT'}</button>
          </div>
        </form>
      </div>
    </div>
  )
}

function Field({ label, required = false, error, hint, field, children }) {
  return (
    <div className="field">
      <label htmlFor={`add-dut-${field}`}>
        {label}
        {required && <span className="required-mark" aria-hidden="true"> *</span>}
      </label>
      {children}
      {error ? <div className="field-error">{error}</div> : hint && <div className="hint">{hint}</div>}
    </div>
  )
}
