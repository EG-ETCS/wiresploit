/**
 * Module: OpenSessionStrip
 * Purpose: The line at the top of every home page while a session is open:
 *          its name and state, and a button back to the session screen.
 * Owner: Full Stack team
 */
import { useEffect, useRef } from 'react'
import { openSessionStrip } from './openSession.js'

/**
 * @param {object} props
 * @param {{name: string, status: string}|null} props.current The open session.
 * @param {() => void} props.onReturn
 */
export default function OpenSessionStrip({ current, onReturn }) {
  const strip = openSessionStrip(current)
  if (!strip) return null
  return (
    <div className="open-strip" role="status">
      <span className="open-strip-text">{strip.name} · {strip.stateLabel}</span>
      <button type="button" className="btn" onClick={onReturn}>Return to session</button>
    </div>
  )
}

/**
 * Asks before New session closes the open session.
 * @param {object} props
 * @param {string} props.question
 * @param {string|null} props.error Why Close failed, if it did.
 * @param {boolean} props.isBusy
 * @param {() => void} props.onCancel
 * @param {() => void} props.onConfirm
 */
export function CloseSessionDialog({ question, error, isBusy, onCancel, onConfirm }) {
  const confirmRef = useRef(null)
  useEffect(() => {
    confirmRef.current?.focus()
  }, [])
  useEffect(() => {
    const onEscape = (event) => event.key === 'Escape' && !isBusy && onCancel()
    window.addEventListener('keydown', onEscape)
    return () => window.removeEventListener('keydown', onEscape)
  }, [isBusy, onCancel])
  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && !isBusy && onCancel()}>
      <div className="modal panel" role="dialog" aria-modal="true" aria-labelledby="close-session-title">
        <div className="modal-header">
          <div>
            <h2 id="close-session-title" className="close-dialog-title">Close the open session?</h2>
            <p className="close-dialog-text">{question}</p>
          </div>
        </div>
        {error && <div className="error-text" role="alert">{error}</div>}
        <div className="button-row modal-actions">
          <button type="button" className="btn" onClick={onCancel} disabled={isBusy}>Cancel</button>
          <button type="button" ref={confirmRef} className="btn btn-primary" onClick={onConfirm} disabled={isBusy}>
            {isBusy ? 'Closing…' : 'Close and continue'}
          </button>
        </div>
      </div>
    </div>
  )
}
