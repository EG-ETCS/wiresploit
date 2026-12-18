/**
 * Module: SessionSetupDialog
 * Purpose: Set up a session: pick a saved DUT or add a new one, its voltage
 *          and details, and the session name. Confirm saves it and sends it
 *          to every node connected now; the dialog stays open so the analyst
 *          sees each node go Online -> Ready (or Error, with the reason).
 *          Opening a session prepares reachable Nodes in Ready; Capture starts separately.
 * Owner: Full Stack team
 *
 * A saved DUT cannot be edited: once picked, its details are read-only, so
 * every session keeps the details it was recorded with. A different device
 * (or another voltage) is added as a new DUT. Nodes are not part of the DUT:
 * every node on the network gets the session, including ones that connect
 * later, and none of them is stored.
 *
 * On Confirm: a new DUT is created (the Core makes its ID) if "+ New DUT" is
 * picked; then the session is created and the Backend sends the session + DUT
 * info to every configured node.
 */
import { useEffect, useRef, useState } from 'react'
import { createDut, createSession, listDuts } from '../api.js'
import {
  NAME_MAX,
  NEW_DUT,
  NOTES_MAX,
  VOLTAGE_MAX_V,
  VOLTAGE_MIN_V,
  VOLTAGE_STEP_V,
  defaultSessionName,
  emptyForm,
  toDutPayload,
  toSessionPayload,
  validateSessionForm,
  withDut,
} from '../lib/sessionForm.js'
import NodeStateList from './NodeStateList.jsx'
import '../session.css'

// The saved DUT list shows only the newest ones; every DUT stays stored.
const RECENT_DUT_COUNT = 5

const FIELD_ORDER = ['dutName', 'dutModel', 'voltage', 'dutNotes', 'sessionName', 'analyst']

// editing: the form is being filled; sending: Confirm is in progress;
// sent: saved and sent (changing the form goes back to editing).
const PHASE = { EDITING: 'editing', SENDING: 'sending', SENT: 'sent' }

/**
 * @param {{
 *   session: ReturnType<typeof import('../hooks/useSession.js').useSession>,
 *   onClose: () => void,
 *   isEmbedded?: boolean,
 *   onCreated?: () => void,
 * }} props
 *   isEmbedded: shown in the page instead of a dialog, with "Create session"
 *   as its button; onCreated is called once the session is saved.
 */
export default function SessionSetupDialog({ session, onClose, isEmbedded = false, onCreated }) {
  const [form, setForm] = useState(() => initialForm(session.current, session.lastAnalyst))
  const [duts, setDuts] = useState([])
  const [isLoadingDuts, setIsLoadingDuts] = useState(true)
  const [fieldErrors, setFieldErrors] = useState({})
  const [formError, setFormError] = useState(null)
  const [phase, setPhase] = useState(PHASE.EDITING)
  const [sentNote, setSentNote] = useState(null)
  const dialogRef = useRef(null)
  const isSending = phase === PHASE.SENDING

  // Once, when the dialog opens: load the newest saved DUTs and pre-select the
  // one from the current (or last) session, with its latest saved details.
  const preferredDutId = useRef(session.current?.dut_id || session.lastDutId)
  useEffect(() => {
    let isActive = true
    listDuts(RECENT_DUT_COUNT)
      .then((saved) => {
        if (!isActive) return
        setDuts(saved)
        const preferred = saved.find((dut) => dut.dut_id === preferredDutId.current)
        if (preferred) setForm((previous) => withDut(previous, preferred))
      })
      .catch((error) => isActive && setFormError(`Could not load saved DUTs: ${error.message}`))
      .finally(() => isActive && setIsLoadingDuts(false))
    return () => {
      isActive = false
    }
  }, [])

  useEffect(() => {
    dialogRef.current?.querySelector('select, input')?.focus()
  }, [])

  useEffect(() => {
    const closeOnEscape = (event) => {
      if (event.key === 'Escape' && !isSending) onClose()
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [isSending, onClose])

  // A saved DUT is picked: its details are shown, not edited.
  const isSavedDut = form.dutId !== NEW_DUT

  // Any change after sending means the nodes hold older info: back to editing.
  const markEdited = () => setPhase((previous) => (previous === PHASE.SENT ? PHASE.EDITING : previous))

  const setField = (field) => (event) => {
    const value = event.target.value
    setForm((previous) => ({ ...previous, [field]: value }))
    setFieldErrors((previous) => ({ ...previous, [field]: undefined }))
    markEdited()
  }

  const pickDut = (event) => {
    const dut = duts.find((saved) => saved.dut_id === event.target.value) || null
    setForm((previous) => withDut(previous, dut))
    setFieldErrors({})
    markEdited()
  }

  const submit = async (event) => {
    event.preventDefault()
    if (phase === PHASE.SENT) {
      onClose()
      return
    }
    setFormError(null)
    const errors = validateSessionForm(form)
    setFieldErrors(errors)
    const firstInvalid = FIELD_ORDER.find((field) => errors[field])
    if (firstInvalid) {
      dialogRef.current?.querySelector(`#session-${firstInvalid}`)?.focus()
      return
    }

    setPhase(PHASE.SENDING)
    try {
      let dutId = form.dutId
      if (dutId === NEW_DUT) {
        const created = await createDut(toDutPayload(form))
        dutId = created.dut_id
        // Saved now: a retry after a later error must not create it twice.
        setDuts((previous) => [created, ...previous].slice(0, RECENT_DUT_COUNT))
        setForm((previous) => ({ ...previous, dutId }))
      }

      const result = await createSession(toSessionPayload(form, dutId))
      await session.refresh()
      setSentNote(describeSent(result.nodes))
      setPhase(PHASE.SENT)
      onCreated?.()
    } catch (error) {
      setFormError(String(error.message || error))
      setPhase(PHASE.EDITING)
    }
  }

  const fieldProps = (field) => ({
    id: `session-${field}`,
    value: form[field],
    onChange: setField(field),
    'aria-invalid': fieldErrors[field] ? true : undefined,
    'aria-describedby': fieldErrors[field] ? `session-${field}-error` : undefined,
  })

  // The DUT's own fields: read-only once a saved DUT is picked.
  // (No placeholder key for a new DUT, so the field's own example stays.)
  const dutFieldProps = (field) => ({
    ...fieldProps(field),
    readOnly: isSavedDut,
    ...(isSavedDut && { placeholder: '' }),
  })

  const isDone = phase === PHASE.SENT

  const header = (
    <div className="modal-header">
      <div>
        <h2 id="session-dialog-title">Session setup</h2>
        <p className="hint">Opening the session prepares reachable Nodes in Ready. Capture stays stopped until you start it.</p>
      </div>
      {!isEmbedded && (
        <button type="button" className="btn btn-icon" onClick={onClose} disabled={isSending} aria-label="Close">
          ×
        </button>
      )}
    </div>
  )

  return (
    <Frame
      isEmbedded={isEmbedded}
      frameRef={dialogRef}
      labelId="session-dialog-title"
      onBackdropClick={() => !isSending && onClose()}
    >
      {header}
      <>

        <form onSubmit={submit} noValidate>
          <fieldset className="modal-section" disabled={isSending}>
            <legend className="section-title">Device under test</legend>

            <div className="field">
              <label htmlFor="session-dutPicker">Saved DUT</label>
              <select id="session-dutPicker" value={form.dutId} onChange={pickDut} disabled={isLoadingDuts}>
                <option value={NEW_DUT}>{isLoadingDuts ? 'Loading saved DUTs…' : '+ New DUT'}</option>
                {duts.map((dut) => (
                  <option key={dut.dut_id} value={dut.dut_id}>
                    {dut.name}
                    {dut.model ? ` · ${dut.model}` : ''} · {dut.voltage_v} V
                  </option>
                ))}
              </select>
              <div className="hint">
                DUT ID:{' '}
                {form.dutId === NEW_DUT ? (
                  'assigned by the Core when saved'
                ) : (
                  <span className="mono">{form.dutId}</span>
                )}
              </div>
            </div>

            <div className="field-row">
              <Field label="Name" required error={fieldErrors.dutName} field="dutName">
                <input type="text" maxLength={NAME_MAX} placeholder="e.g. Smart lock" {...dutFieldProps('dutName')} />
              </Field>
              <Field label="Model / board" error={fieldErrors.dutModel} field="dutModel">
                <input type="text" maxLength={NAME_MAX} placeholder="e.g. ESP32-WROOM" {...dutFieldProps('dutModel')} />
              </Field>
            </div>

            <Field
              label="Voltage (V)"
              required
              error={fieldErrors.voltage}
              field="voltage"
              hint={
                isSavedDut
                  ? undefined
                  : `${VOLTAGE_MIN_V}–${VOLTAGE_MAX_V.toFixed(1)} V in ${VOLTAGE_STEP_V} V steps (protection circuit range).`
              }
            >
              <input
                type="number"
                inputMode="decimal"
                min={VOLTAGE_MIN_V}
                max={VOLTAGE_MAX_V}
                step={VOLTAGE_STEP_V}
                placeholder="3.3"
                className="voltage-input"
                {...dutFieldProps('voltage')}
              />
            </Field>

            <Field label="Notes" error={fieldErrors.dutNotes} field="dutNotes">
              <textarea rows={2} maxLength={NOTES_MAX} placeholder="e.g. UART pads near U3" {...dutFieldProps('dutNotes')} />
            </Field>

            {isSavedDut && (
              <div className="hint">
                A saved DUT cannot be changed. For another device or voltage, pick + New DUT.
              </div>
            )}
          </fieldset>

          <fieldset className="modal-section" disabled={isSending}>
            <legend className="section-title">Session</legend>
            <div className="field-row">
              <Field label="Session name" required error={fieldErrors.sessionName} field="sessionName">
                <input type="text" maxLength={NAME_MAX} {...fieldProps('sessionName')} />
              </Field>
              <Field label="Analyst" required error={fieldErrors.analyst} field="analyst">
                <input type="text" maxLength={NAME_MAX} placeholder="Your name" {...fieldProps('analyst')} />
              </Field>
            </div>
            <div className="hint">
              Session ID:{' '}
              {session.current && phase !== PHASE.EDITING ? (
                <span className="mono">{session.current.session_id}</span>
              ) : (
                'assigned by the Core when confirmed'
              )}
            </div>
          </fieldset>

          <section className="modal-section" aria-labelledby="session-nodes-title">
            <h3 id="session-nodes-title" className="section-title">Nodes</h3>
            <NodeStateList nodes={session.nodes} isSending={isSending} />
          </section>

          {isDone && sentNote && (
            <div className={`session-sent is-${sentNote.tone}`} role="status">
              {sentNote.text}
            </div>
          )}
          {formError && (
            <div className="error-text" role="alert">
              {formError}
            </div>
          )}

          <div className="button-row modal-actions">
            {!isDone && (
              <button type="button" className="btn" onClick={onClose} disabled={isSending}>
                Cancel
              </button>
            )}
            <button type="submit" className="btn btn-primary" disabled={isSending}>
              {submitLabel(phase, isEmbedded)}
            </button>
          </div>
        </form>
      </>
    </Frame>
  )
}

/** A dialog over the page, or (isEmbedded) a panel filling the page. */
function Frame({ isEmbedded, frameRef, labelId, onBackdropClick, children }) {
  if (isEmbedded) {
    return (
      <section ref={frameRef} className="embedded-page" aria-labelledby={labelId}>
        {children}
      </section>
    )
  }
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => event.target === event.currentTarget && onBackdropClick()}
    >
      <div ref={frameRef} className="modal panel" role="dialog" aria-modal="true" aria-labelledby={labelId}>
        {children}
      </div>
    </div>
  )
}

function Field({ label, required = false, error, hint, field, children }) {
  return (
    <div className="field">
      <label htmlFor={`session-${field}`}>
        {label}
        {required && <span className="required-mark" aria-hidden="true"> *</span>}
      </label>
      {children}
      {error ? (
        <div className="field-error" id={`session-${field}-error`}>
          {error}
        </div>
      ) : (
        hint && <div className="hint">{hint}</div>
      )}
    </div>
  )
}

function initialForm(current, lastAnalyst) {
  // A new session: the analyst of the previous one, until someone changes it.
  const form = { ...emptyForm(), sessionName: defaultSessionName(), analyst: lastAnalyst || '' }
  if (!current) return form
  // Editing a session that is set up but not started: start from it.
  return {
    ...withDut(form, current.dut),
    sessionName: current.name,
    analyst: current.analyst || '',
  }
}

function submitLabel(phase, isEmbedded) {
  if (phase === PHASE.SENDING) return 'Saving…'
  if (phase === PHASE.SENT) return 'Done'
  return isEmbedded ? 'Create session' : 'Open session'
}

/** What to tell the analyst once the setup is saved, from each node's answer. */
function describeSent(nodeResults) {
  if (nodeResults.length === 0) {
    return {
      tone: 'ok',
      text: 'Session is open. Nodes will be prepared when they connect; start Capture separately when a Node is Ready.',
    }
  }
  const failed = nodeResults.filter((node) => !node.ok).length
  if (failed > 0) {
    return {
      tone: 'warn',
      text:
        `Session saved. ${failed} of ${nodeResults.length} node${nodeResults.length === 1 ? '' : 's'} ` +
        'did not take it yet; the Core retries while they remain reachable. A Node that becomes Unreachable must join a new session after recovery.',
    }
  }
  return { tone: 'ok', text: 'Session is open and sent to every node. They are Ready; press Start capture when you are ready.' }
}
