/**
 * Module: NoticeBar
 * Purpose: A bar under the navbar that shows an error (capture or connection)
 *          with a dismiss button.
 * Owner: Full Stack team
 */

/**
 * @param {{ title?: string, message: string, onDismiss: () => void }} props
 */
export default function NoticeBar({ title, message, onDismiss }) {
  return (
    <div className="notice-bar is-error" role="alert">
      <NoticeIcon />
      <div className="notice-text">
        {title && <strong className="notice-title">{title}</strong>}
        <span className="notice-message">{message}</span>
      </div>
      <button type="button" className="btn btn-icon notice-dismiss" onClick={onDismiss} aria-label="Dismiss">
        ×
      </button>
    </div>
  )
}

function NoticeIcon() {
  return (
    <svg className="notice-icon" width="16" height="16" viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7.5v5.5M12 16.5v.01" />
    </svg>
  )
}
