/**
 * Module: FileMenu
 * Purpose: The File menu next to the logo: New session (the same session
 *          setup the Configure session button opens) and Open session (the
 *          stored sessions).
 * Owner: Full Stack team
 */
import { useEffect, useRef, useState } from 'react'

/**
 * @param {object} props
 * @param {() => void} props.onNewSession Opens the session setup dialog.
 * @param {boolean} props.isNewSessionLocked True while recording.
 * @param {() => void} props.onOpenSession Opens the Open session dialog.
 */
export default function FileMenu({ onNewSession, isNewSessionLocked, onOpenSession }) {
  const [isOpen, setIsOpen] = useState(false)
  const containerRef = useRef(null)
  const buttonRef = useRef(null)
  const listRef = useRef(null)

  // While open: a click outside or Escape closes it; the first item has focus.
  useEffect(() => {
    if (!isOpen) return undefined
    const closeOnOutsideClick = (event) => {
      if (!containerRef.current?.contains(event.target)) setIsOpen(false)
    }
    const closeOnEscape = (event) => {
      if (event.key !== 'Escape') return
      setIsOpen(false)
      buttonRef.current?.focus()
    }
    document.addEventListener('mousedown', closeOnOutsideClick)
    document.addEventListener('keydown', closeOnEscape)
    enabledItems(listRef.current)[0]?.focus()
    return () => {
      document.removeEventListener('mousedown', closeOnOutsideClick)
      document.removeEventListener('keydown', closeOnEscape)
    }
  }, [isOpen])

  const choose = (action) => {
    setIsOpen(false)
    action()
  }

  // Arrow keys move between the items.
  const handleListKeyDown = (event) => {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
    event.preventDefault()
    const items = enabledItems(listRef.current)
    const index = items.indexOf(document.activeElement)
    const step = event.key === 'ArrowDown' ? 1 : -1
    items[(index + step + items.length) % items.length]?.focus()
  }

  return (
    <div className="file-menu" ref={containerRef}>
      <button
        type="button"
        ref={buttonRef}
        className={'file-menu-button' + (isOpen ? ' is-open' : '')}
        aria-haspopup="menu"
        aria-expanded={isOpen}
        onClick={() => setIsOpen((open) => !open)}
      >
        File
      </button>
      {isOpen && (
        <div className="file-menu-list" role="menu" aria-label="File" ref={listRef} onKeyDown={handleListKeyDown}>
          <button
            type="button"
            role="menuitem"
            className="file-menu-item"
            disabled={isNewSessionLocked}
            title={isNewSessionLocked ? 'Session setup is locked while recording' : undefined}
            onClick={() => choose(onNewSession)}
          >
            New session
          </button>
          <button type="button" role="menuitem" className="file-menu-item" onClick={() => choose(onOpenSession)}>
            Open session…
          </button>
        </div>
      )}
    </div>
  )
}

function enabledItems(list) {
  return list ? Array.from(list.querySelectorAll('[role="menuitem"]:not(:disabled)')) : []
}
