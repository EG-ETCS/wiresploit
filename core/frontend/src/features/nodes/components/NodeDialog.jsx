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
 * @param {import('react').ReactNode} [props.subtitle]
 * @param {() => void} props.onClose
 * @param {import('react').ReactNode} props.children Dialog body.
 * @param {import('react').ReactNode} [props.footer] Contents of the button row.
 */
export default function NodeDialog({ title, subtitle, onClose, children, footer }) {
  const dialogRef = useRef(null)

  useEffect(() => {
    dialogRef.current?.querySelector('input:not([readonly]), select')?.focus()
    const closeOnEscape = (event) => {
      if (event.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [onClose])

  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div ref={dialogRef} className="modal modal-wide panel" role="dialog" aria-modal="true" aria-label={title}>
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
