/**
 * Module: OpenSessionDialog
 * Purpose: The Sessions page. Lists the completed sessions stored on this
 *          Core (the whole team's), newest first, with the selected one's
 *          details beside the list. Load opens a session in a tab below the
 *          Live timeline, read-only; Delete removes it and its packets from
 *          the database after a confirmation (C-15, C-16).
 * Owner: Full Stack team
 *
 * Values Core does not have yet (serial, firmware, DUT profile, Blocks,
 * integrity, clock domain, active recon, storage) are not shown as rows; one
 * line under the details names them. Download gives the zip Core builds from the stored session.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useAppContext } from '../../../app/AppContext.jsx'
import { VIEW_IDS } from '../../../app/viewRegistry.js'
import { deleteSession, listStoredSessions, readSessionSummary, sessionExportUrl } from '../api.js'
import {
  NO_VALUE,
  describeBuses,
  describeTotals,
  formatCount,
  formatDuration,
  formatRecorded,
  missingLine,
  splitDetails,
} from '../lib/storedSessions.js'
import { Icon } from '../../../shared/components/Icons.jsx'
import '../session.css'

/**
 * @param {object} props
 * @param {() => void} props.onClose
 * @param {() => void} [props.onLoaded] Called when a session is loaded.
 * @param {boolean} [props.isEmbedded] Fill the page instead of a dialog.
 * @param {() => void} [props.onCreate] Shows a "Create session" button at the top right.
 */
export default function OpenSessionDialog({ onClose, onLoaded, isEmbedded = false, onCreate }) {
  const { sessionTabs, navigation } = useAppContext()
  // Null while loading
  const [sessions, setSessions] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const [selectedId, setSelectedId] = useState(null)
  // Summaries already asked for, by session ID: {status, data, error}.
  const [summaries, setSummaries] = useState({})
  // The session waiting for the analyst to confirm Delete, or null.
  const [pendingDelete, setPendingDelete] = useState(null)
  const [isDeleting, setIsDeleting] = useState(false)
  const [deleteError, setDeleteError] = useState(null)
  const [notice, setNotice] = useState(null)
  const requestedSummaries = useRef(new Set())

  useEffect(() => {
    let isCurrent = true
    listStoredSessions()
      .then((list) => {
        if (!isCurrent) return
        setSessions(list)
        setSelectedId(list[0]?.session_id ?? null)
      })
      .catch((error) => {
        if (!isCurrent) return
        setSessions([])
        setLoadError(String(error.message || error))
      })
    return () => {
      isCurrent = false
    }
  }, [])

  // The selected session's Nodes and bus errors, asked for once.
  useEffect(() => {
    if (!selectedId || requestedSummaries.current.has(selectedId)) return
    requestedSummaries.current.add(selectedId)
    setSummaries((previous) => ({ ...previous, [selectedId]: { status: 'loading' } }))
    readSessionSummary(selectedId)
      .then((data) => setSummaries((previous) => ({ ...previous, [selectedId]: { status: 'ok', data } })))
      .catch((error) =>
        setSummaries((previous) => ({
          ...previous,
          [selectedId]: { status: 'error', error: String(error.message || error) },
        })),
      )
  }, [selectedId])

  const cancelDelete = useCallback(() => {
    if (isDeleting) return
    setPendingDelete(null)
    setDeleteError(null)
  }, [isDeleting])

  // Escape closes the confirmation first, then the dialog.
  useEffect(() => {
    const handleEscape = (event) => {
      if (event.key !== 'Escape') return
      if (pendingDelete) cancelDelete()
      else onClose()
    }
    window.addEventListener('keydown', handleEscape)
    return () => window.removeEventListener('keydown', handleEscape)
  }, [pendingDelete, cancelDelete, onClose])

  const loadSession = (session) => {
    sessionTabs.open(session)
    navigation.showView(VIEW_IDS.TIMELINE)
    onLoaded?.()
    onClose()
  }

  const askDelete = (session) => {
    setNotice(null)
    setDeleteError(null)
    setPendingDelete(session)
  }

  const confirmDelete = async () => {
    const session = pendingDelete
    setIsDeleting(true)
    setDeleteError(null)
    try {
      const result = await deleteSession(session.session_id)
      // Its tab, if open, has nothing left to show.
      sessionTabs.close(session.session_id)
      const index = sessions.findIndex((item) => item.session_id === session.session_id)
      const remaining = sessions.filter((item) => item.session_id !== session.session_id)
      setSessions(remaining)
      if (selectedId === session.session_id) {
        // Select the session that took its place in the list.
        setSelectedId(remaining[Math.min(index, remaining.length - 1)]?.session_id ?? null)
      }
      setPendingDelete(null)
      setNotice(`Deleted ${session.name} and ${formatCount(result.deleted_events)} packets. The DUT is kept.`)
    } catch (error) {
      setDeleteError(String(error.message || error))
    } finally {
      setIsDeleting(false)
    }
  }

  const selected = sessions?.find((session) => session.session_id === selectedId) ?? null

  const content = (
    <>
        <div className="modal-header">
          <div>
            <h2 id="open-session-title">{isEmbedded ? 'Sessions' : 'Open session'}</h2>
            <p className="hint">
              Completed sessions stored on this Core. A session opens in a tab below the Live timeline, read-only.
            </p>
          </div>
          {!isEmbedded && (
            <button type="button" className="btn btn-icon" onClick={onClose} aria-label="Close">
              ×
            </button>
          )}
          {isEmbedded && onCreate && (
            <button type="button" className="btn btn-primary open-session-create" onClick={onCreate}>
              <Icon name="plus" size={15} />
              Create session
            </button>
          )}
        </div>

        <div className="open-session-body">
          <div className="open-session-list">
            <SessionList
              sessions={sessions}
              loadError={loadError}
              selectedId={selectedId}
              onSelect={setSelectedId}
              onLoad={loadSession}
              onDelete={askDelete}
            />
          </div>
          <SessionDetails session={selected} summary={selected ? summaries[selected.session_id] : null} />
        </div>

        {notice && (
          <div className="session-sent is-ok" role="status">
            {notice}
          </div>
        )}

        <div className="open-session-footer">
          <span className="hint open-session-totals">{sessions ? describeTotals(sessions) : ''}</span>
          {selected && (
            <a className="btn btn-icon" href={sessionExportUrl(selected.session_id)} download
              title="Download" aria-label={`Download ${selected.name}`}>
              <Icon name="export" />
            </a>
          )}
          <button type="button" className="btn btn-icon" onClick={onClose}
            title={isEmbedded ? 'Back' : 'Close'} aria-label={isEmbedded ? 'Back' : 'Close'}>
            {isEmbedded ? <Icon name="back" /> : '×'}
          </button>
          <button
            type="button"
            className="btn btn-icon btn-primary"
            disabled={!selected}
            title="Load"
            aria-label="Load"
            onClick={() => selected && loadSession(selected)}
          >
            <Icon name="play" />
          </button>
        </div>
    </>
  )

  const confirm = pendingDelete && (
    <ConfirmDelete
      session={pendingDelete}
      isDeleting={isDeleting}
      error={deleteError}
      onCancel={cancelDelete}
      onConfirm={confirmDelete}
    />
  )

  if (isEmbedded) {
    return (
      <section className="embedded-page embedded-fit" aria-labelledby="open-session-title">
        {content}
        {confirm}
      </section>
    )
  }
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !pendingDelete) onClose()
      }}
    >
      <div className="modal panel open-session-dialog" role="dialog" aria-modal="true" aria-labelledby="open-session-title">
        {content}
      </div>
      {confirm}
    </div>
  )
}

function SessionList({ sessions, loadError, selectedId, onSelect, onLoad, onDelete }) {
  if (sessions === null) return <div className="empty-hint">Loading sessions…</div>
  if (loadError) {
    return (
      <div className="error-text open-session-error" role="alert">
        Cannot load the sessions: {loadError}
      </div>
    )
  }
  if (sessions.length === 0) {
    return <div className="empty-hint">No completed sessions on this Core yet.</div>
  }
  return (
    <table className="data-table open-session-table">
      <thead>
        <tr>
          <th>Session</th>
          <th>DUT</th>
          <th>Recorded</th>
          <th>Duration</th>
          <th>Blocks</th>
          <th aria-label="Actions" />
        </tr>
      </thead>
      <tbody>
        {sessions.map((session) => {
          const isSelected = session.session_id === selectedId
          return (
            <tr
              key={session.session_id}
              className={'is-clickable' + (isSelected ? ' is-selected' : '')}
              aria-selected={isSelected}
              tabIndex={0}
              onClick={() => onSelect(session.session_id)}
              onDoubleClick={() => onLoad(session)}
              onKeyDown={(event) => {
                if (event.target !== event.currentTarget) return
                if (event.key === 'Enter') onLoad(session)
                else if (event.key === ' ') {
                  event.preventDefault()
                  onSelect(session.session_id)
                }
              }}
            >
              <td>
                <div className="open-session-name">{session.name}</div>
                <div className="hint mono">{session.session_id}</div>
              </td>
              <td>
                <div>{session.dut?.name ?? NO_VALUE}</div>
                <div className="hint mono">fw {NO_VALUE}</div>
              </td>
              <td className="mono">{formatRecorded(session)}</td>
              <td className="mono">{formatDuration(session)}</td>
              <td className="mono">{NO_VALUE}</td>
              <td className="open-session-actions">
                <button
                  type="button"
                  className="btn btn-icon"
                  title="Load"
                  aria-label={`Load ${session.name}`}
                  onClick={(event) => {
                    event.stopPropagation()
                    onLoad(session)
                  }}
                >
                  <Icon name="play" />
                </button>
                <a
                  className="btn btn-icon"
                  href={sessionExportUrl(session.session_id)}
                  download
                  title="Download"
                  aria-label={`Download ${session.name}`}
                  onClick={(event) => event.stopPropagation()}
                >
                  <Icon name="export" />
                </a>
                <button
                  type="button"
                  className="btn btn-icon btn-danger"
                  title="Delete"
                  aria-label={`Delete ${session.name}`}
                  onClick={(event) => {
                    event.stopPropagation()
                    onSelect(session.session_id)
                    onDelete(session)
                  }}
                >
                  <Icon name="trash" />
                </button>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function SessionDetails({ session, summary }) {
  if (!session) {
    return (
      <aside className="open-session-details">
        <div className="empty-hint">Select a session to see its details.</div>
      </aside>
    )
  }
  const rows = [
    ['Device under test', session.dut?.name ?? NO_VALUE],
    ['Hardware ID', session.dut_id],
    ['Serial', NO_VALUE],
    ['Firmware', NO_VALUE],
    ['DUT profile', NO_VALUE],
    ['Operator', session.analyst],
    ['Recorded', formatRecorded(session)],
    ['Duration', formatDuration(session)],
    ['Blocks', NO_VALUE],
    ['Packets', formatCount(session.event_count)],
    ['Integrity', NO_VALUE],
    ['Bus errors', describeSummary(summary, (data) => formatCount(data.bus_errors))],
    ['Clock domain', NO_VALUE],
    ['Capture nodes', captureNodesValue(summary)],
    ['Active recon', NO_VALUE],
    ['Storage', NO_VALUE],
  ]
  const { shown, missing } = splitDetails(rows)
  const missingText = missingLine(missing)
  return (
    <aside className="open-session-details" aria-label="Session details">
      <h3 className="open-session-details-title">{session.name}</h3>
      <div className="hint mono">{session.session_id}</div>
      <dl className="kv-grid">
        {shown.map(([label, value]) => (
          <div className="open-session-row" key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
      {missingText && <p className="hint">{missingText}</p>}
    </aside>
  )
}

/** The capture Nodes cell: text while loading, a list when there are Nodes, else NO_VALUE. */
function captureNodesValue(summary) {
  if (!summary || summary.status === 'loading') return 'Loading…'
  if (summary.status === 'error') return <span className="open-session-inline-error">{summary.error}</span>
  const nodes = summary.data.capture_nodes
  if (nodes.length === 0) return NO_VALUE
  return (
    <ul className="open-session-nodes">
      {nodes.map((node) => (
        <li key={node.node_id}>
          <span className="open-session-node-id">{node.node_id}</span>
          {node.buses.length > 0 && <span className="faint"> {describeBuses(node.buses)}</span>}
        </li>
      ))}
    </ul>
  )
}

/** A summary value once it is loaded; "Loading…" or the error before then. */
function describeSummary(summary, pick) {
  if (!summary || summary.status === 'loading') return 'Loading…'
  if (summary.status === 'error') return `Cannot load: ${summary.error}`
  return pick(summary.data)
}

/** "Are you sure?" before a session and its packets are deleted for good. */
function ConfirmDelete({ session, isDeleting, error, onCancel, onConfirm }) {
  const cancelRef = useRef(null)
  useEffect(() => {
    cancelRef.current?.focus()
  }, [])
  return (
    <div
      className="modal-backdrop open-session-confirm-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onCancel()
      }}
    >
      <div
        className="modal panel open-session-confirm"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="delete-session-title"
        aria-describedby="delete-session-text"
      >
        <h2 id="delete-session-title" className="open-session-confirm-title">
          Delete session?
        </h2>
        <p id="delete-session-text" className="open-session-confirm-text">
          Delete <b>{session.name}</b> and its {formatCount(session.event_count)} packets? This removes them from
          the database for good. The DUT is kept. Core keeps the session's exported folder.
        </p>
        {error && (
          <div className="error-text" role="alert">
            {error}
          </div>
        )}
        <div className="button-row modal-actions">
          <button type="button" className="btn" ref={cancelRef} onClick={onCancel} disabled={isDeleting}>
            Cancel
          </button>
          <button type="button" className="btn btn-primary" onClick={onConfirm} disabled={isDeleting}>
            {isDeleting ? 'Deleting…' : 'Delete session'}
          </button>
        </div>
      </div>
    </div>
  )
}
