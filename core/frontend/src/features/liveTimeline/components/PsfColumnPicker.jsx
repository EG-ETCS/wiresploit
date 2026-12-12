/**
 * Module: PsfColumnPicker
 * Purpose: Add or remove columns backed by the active session's PSF fields.
 * Owner: Full Stack team
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import { readSessionPsfKeys } from '../api.js'

/**
 * @param {object} props
 * @param {string | null} props.sessionId Session shown in the Live timeline.
 * @param {string[]} props.selectedColumns Selected PSF field paths.
 * @param {string[]} props.fallbackKeys PSF fields present in currently visible packets.
 * @param {(columns: string[]) => void} props.onSelectedColumnsChange
 */
export default function PsfColumnPicker({ sessionId, selectedColumns, fallbackKeys, onSelectedColumnsChange }) {
  const [isOpen, setIsOpen] = useState(false)
  const [keys, setKeys] = useState([])
  const [filter, setFilter] = useState('')
  const [isLoading, setIsLoading] = useState(false)
  const [error, setError] = useState(null)
  const [refreshCount, setRefreshCount] = useState(0)

  // Live packets can change fallbackKeys on every render. Remember the latest
  // keys, but only take a snapshot when opening or explicitly refreshing.
  const latestFallbackKeys = useRef(fallbackKeys)
  useEffect(() => {
    latestFallbackKeys.current = fallbackKeys
  }, [fallbackKeys])

  useEffect(() => {
    if (!isOpen || !sessionId) return undefined
    const controller = new AbortController()
    const snapshot = [...new Set(latestFallbackKeys.current)].sort()
    setKeys(snapshot)
    setIsLoading(true)
    setError(null)
    readSessionPsfKeys(sessionId, controller.signal)
      .then((storedKeys) => {
        if (!controller.signal.aborted) {
          setKeys([...new Set([...snapshot, ...storedKeys])].sort())
        }
      })
      .catch((requestError) => {
        if (!controller.signal.aborted && requestError.name !== 'AbortError') {
          setError(String(requestError.message || requestError))
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setIsLoading(false)
      })
    return () => controller.abort()
  }, [isOpen, sessionId, refreshCount])

  const visibleKeys = useMemo(() => {
    const needle = filter.trim().toLocaleLowerCase()
    return needle ? keys.filter((key) => key.toLocaleLowerCase().includes(needle)) : keys
  }, [filter, keys])

  const toggleKey = (key) => {
    const next = selectedColumns.includes(key)
      ? selectedColumns.filter((selected) => selected !== key)
      : [...selectedColumns, key]
    onSelectedColumnsChange(next)
  }

  return (
    <div className="psf-column-picker">
      <button
        type="button"
        className="psf-column-picker-button"
        aria-expanded={isOpen}
        aria-haspopup="true"
        disabled={!sessionId}
        title={sessionId ? 'Choose PSF columns from this session' : 'No session is in view'}
        onClick={() => setIsOpen((open) => !open)}
      >
        + Add column
      </button>
      {isOpen && (
        <div className="psf-column-menu" role="dialog" aria-label="PSF columns">
          <div className="psf-column-menu-heading">
            <strong>PSF fields</strong>
            <div className="psf-column-menu-actions">
              <button type="button" className="psf-column-refresh" disabled={isLoading} onClick={() => setRefreshCount((count) => count + 1)}>
                Refresh
              </button>
              <button type="button" className="btn-icon btn" onClick={() => setIsOpen(false)} aria-label="Close PSF columns">×</button>
            </div>
          </div>
          <p className="psf-column-menu-note">Fields found in all stored packets for this session.</p>
          <input
            className="psf-column-search"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
            placeholder="Filter fields"
            aria-label="Filter PSF fields"
          />
          {isLoading && <div className="psf-column-message">Loading fields…</div>}
          {error && <div className="psf-column-message is-error">Could not load fields: {error}</div>}
          {!isLoading && keys.length === 0 && (
            <div className="psf-column-message">No PSF fields found in the visible packets or Elasticsearch.</div>
          )}
          {!isLoading && keys.length > 0 && visibleKeys.length === 0 && (
            <div className="psf-column-message">No fields match this filter.</div>
          )}
          {!isLoading && visibleKeys.length > 0 && (
            <div className="psf-column-options">
              {visibleKeys.map((key) => (
                <label className="psf-column-option" key={key}>
                  <input
                    type="checkbox"
                    checked={selectedColumns.includes(key)}
                    onChange={() => toggleKey(key)}
                  />
                  <span title={`psf.${key}`}>{key}</span>
                </label>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
