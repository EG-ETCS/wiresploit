/**
 * Module: NodeDialog
 * Purpose: Dialog shell for the Nodes view: title, body, button row, Esc and
 *          backdrop-click to close. Uses the same .modal styles as the
 *          session setup dialog (features/session/session.css).
 * Owner: Full Stack team
 */
import { useEffect, useRef } from 'react'

/**
 * @param {object} props
 * @param {string} props.title
 * @param {boolean} [props.narrow] Use the narrow dialog width instead of the wide one.
 * @param {import('react').ReactNode} [props.subtitle]
 * @param {() => void} props.onClose
 * @param {import('react').ReactNode} props.children Dialog body.
 * @param {import('react').ReactNode} [props.footer] Contents of the button row.
 */
export default function NodeDialog({ title, subtitle, narrow = false, onClose, children, footer }) {
  const dialogRef = useRef(null)
  // The parent passes a new onClose on every render (the Nodes list reloads
  // every 3 s), so keep the latest in a ref: the effects below then run once,
  // and focus is not pulled back to the first field while someone types.
  const onCloseRef = useRef(onClose)
  onCloseRef.current = onClose

  useEffect(() => {
    dialogRef.current?.querySelector('input:not([readonly]), select')?.focus()
  }, [])

  useEffect(() => {
    const closeOnEscape = (event) => {
      if (event.key === 'Escape') onCloseRef.current()
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [])

  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div ref={dialogRef} className={'modal panel' + (narrow ? '' : ' modal-wide')} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-header">
          <div>
            <h2>{title}</h2>
            {subtitle && <div className="modal-sub">{subtitle}</div>}
          </div>
          <button className="btn btn-icon" aria-label="Close" onClick={onClose}>×</button>
        </div>
        {children}
        {footer && <div className="button-row modal-actions">{footer}</div>}
      </div>
    </div>
  )
}
