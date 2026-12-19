/**
 * Module: Navbar
 * Purpose: Top bar: Home button, logo, packet count, the session button,
 *          capture status and clock, the capture controls, and a bar under it
 *          for errors.
 * Owner: Full Stack team
 *
 * Opening a session configures its Nodes in Ready. Start capture is a separate
 * action; stopping Capture leaves the session open for another start.
 */
import { useCallback, useEffect, useState } from 'react'
import { useAppContext } from './AppContext.jsx'
import { formatSessionClock } from '../shared/lib/format.js'
import BrandMark from '../shared/components/BrandMark.jsx'
import { Icon } from '../shared/components/Icons.jsx'
import SessionSetupDialog from '../features/session/components/SessionSetupDialog.jsx'
import { summarizeNodes } from '../features/session/components/NodeStateList.jsx'
import NoticeBar from './NoticeBar.jsx'
import { ROUTE } from './homeRoute.js'
import { canStartCapture, topBarModel } from './topBar.js'
import './Navbar.css'

export default function Navbar() {
  const { capture, session, sessionTabs, navigation } = useAppContext()
  const {
    isCapturing, elapsedMs, packetCount, captureError,
    startCapture, stopCapture, closeSession, clearPackets,
  } = capture
  const [isDialogOpen, setIsDialogOpen] = useState(false)
  const [isStarting, setIsStarting] = useState(false)
  // Start was pressed with no session: the session button turns red until one
  // is configured. highlightCount replays its glow on each press.
  const [isSetupRequested, setIsSetupRequested] = useState(false)
  const [highlightCount, setHighlightCount] = useState(0)
  const [isLoadErrorDismissed, setIsLoadErrorDismissed] = useState(false)

  // Once a session is configured, the red reminder is answered.
  const hasSession = Boolean(session.current)
  useEffect(() => {
    if (hasSession) setIsSetupRequested(false)
  }, [hasSession])

  // A new connection problem shows again even if an older one was dismissed.
  useEffect(() => {
    if (!session.loadError) setIsLoadErrorDismissed(false)
  }, [session.loadError])

  const handleStart = async () => {
    capture.clearCaptureError()
    const latest = await session.refresh()
    if (!latest) return // Backend unreachable: shown in the notice bar.
    if (!latest.session) {
      setIsSetupRequested(true)
      setHighlightCount((count) => count + 1)
      return
    }
    setIsStarting(true)
    try {
      // 'configured' starts it; 'running' (started meanwhile in another tab) resumes it.
      const startError = await startCapture(latest.session.session_id)
      // The analyst started a recording: show the Live tab. Stored tabs stay
      // open. (A recording found after a page reload does not switch tabs.)
      if (!startError) sessionTabs.selectLive()
      await session.refresh()
    } finally {
      setIsStarting(false)
    }
  }

  const handleStop = async () => {
    await stopCapture()
    await session.refresh()
  }

  const handleCloseSession = async () => {
    if (!session.current) return
    await closeSession(session.current.session_id)
    await session.refresh()
  }

  const openSetup = useCallback(() => setIsDialogOpen(true), [])
  const closeDialog = useCallback(() => setIsDialogOpen(false), [])

  const bar = topBarModel({ activeTab: sessionTabs.activeTab, current: session.current })
  const startCheck = canStartCapture(session.nodes)

  const notice = pickNotice({
    captureError,
    loadError: isLoadErrorDismissed ? null : session.loadError,
    dismissCaptureError: capture.clearCaptureError,
    dismissLoadError: () => setIsLoadErrorDismissed(true),
  })

  return (
    <>
      <header className="navbar">
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => navigation.go({ name: ROUTE.WELCOME })}
          disabled={isCapturing}
          title={isCapturing ? 'Stop capture to leave this page' : 'Back to the start page'}
        >
          <Icon name="back" size={16} />
          Home
        </button>

        <div className="navbar-brand">
          <BrandMark />
        </div>

        <div className="navbar-spacer" />

        {bar.mode === 'recorded' ? (
          <>
            <span className="navbar-recorded-name">{bar.name}</span>
            <span className="navbar-metric">{bar.dutLabel}</span>
            <span className="navbar-metric">
              <b>{bar.packetCount === null ? '—' : bar.packetCount.toLocaleString()}</b> packets
            </span>
            <span className="status-badge is-idle">Recorded · read-only</span>
            {bar.liveLink && (
              <button type="button" className="link-button" onClick={sessionTabs.selectLive}>
                Live: {bar.liveLink} ›
              </button>
            )}
          </>
        ) : (
          <>
            <span className="navbar-metric">
              <b>{packetCount.toLocaleString()}</b> packets
            </span>

            <SessionButton
              current={session.current}
              nodes={session.nodes}
              isCapturing={isCapturing}
              isSetupRequested={isSetupRequested}
              highlightCount={highlightCount}
              onClick={openSetup}
            />

            <div className={'capture-status' + (isCapturing ? ' is-live' : '')}>
              <span className="capture-dot" />
              <span>{isCapturing ? 'Capturing' : 'Idle'}</span>
              <span className="capture-clock">{formatSessionClock(elapsedMs)}</span>
            </div>

            {isCapturing ? (
              <button className="btn" onClick={handleStop}>
                <StopIcon />
                Stop capture
              </button>
            ) : (
              <button
                className="btn btn-primary"
                onClick={handleStart}
                disabled={isStarting || !startCheck.ok}
                title={
                  !startCheck.ok
                    ? startCheck.title
                    : hasSession ? 'Start recording on every node' : 'Configure the session first'
                }
              >
                <StartIcon />
                {isStarting ? 'Starting…' : 'Start capture'}
              </button>
            )}

            {session.current && (
              <button className="btn btn-ghost" onClick={handleCloseSession} disabled={isStarting}>
                Close session
              </button>
            )}

            <button className="btn btn-ghost" onClick={clearPackets} disabled={packetCount === 0}>
              Clear
            </button>
          </>
        )}
      </header>

      {notice && <NoticeBar {...notice} />}

      {isDialogOpen && <SessionSetupDialog session={session} onClose={closeDialog} />}
    </>
  )
}

/** The one error to show, most important first, or null. */
function pickNotice({ captureError, loadError, dismissCaptureError, dismissLoadError }) {
  if (captureError) {
    return { tone: 'error', title: 'Capture:', message: captureError, onDismiss: dismissCaptureError }
  }
  if (loadError) {
    return {
      tone: 'error',
      title: 'Cannot reach the Backend.',
      message: `Session and node states cannot be loaded (${loadError}). Check that the Core is running.`,
      onDismiss: dismissLoadError,
    }
  }
  return null
}

/**
 * The session button.
 * - No session yet: a calm "Configure session" button.
 * - No session and Start was pressed: the same button in red, with a short
 *   soft glow each time Start is pressed (no glow with reduced motion).
 * - Configured: the DUT, its voltage and how many nodes are ready. Locked
 *   while recording.
 */
function SessionButton({ current, nodes, isCapturing, isSetupRequested, highlightCount, onClick }) {
  if (!current) {
    return (
      <button
        type="button"
        className={'btn session-chip ' + (isSetupRequested ? 'needs-config' : 'is-unset')}
        onClick={onClick}
        title="Configure the device under test and the session before starting capture"
      >
        {isSetupRequested && highlightCount > 0 && (
          // A new key restarts the glow animation on every Start press.
          <span key={highlightCount} className="session-chip-glow" aria-hidden="true" />
        )}
        <span className="session-chip-icon">
          <SetupIcon />
          {isSetupRequested && <span className="session-chip-mark" aria-hidden="true" />}
        </span>
        <span className="session-chip-text">Configure session</span>
      </button>
    )
  }

  const summary = summarizeNodes(nodes, isCapturing)
  const title = isCapturing
    ? 'Session setup is locked while recording'
    : `Session ${current.session_id} · ${current.name} · DUT ${current.dut_id} (click to change)`
  return (
    <button
      type="button"
      className="btn session-chip"
      onClick={onClick}
      disabled={isCapturing}
      title={title}
      aria-label={`Session setup: ${current.dut.name}, ${current.dut.voltage_v} volts, ${summary.text}`}
    >
      <span className="session-chip-icon">
        <SetupIcon />
      </span>
      <span className="session-chip-text">{current.dut.name}</span>
      <span className="session-chip-volt">{current.dut.voltage_v} V</span>
      <span className={'session-chip-nodes' + (summary.hasError ? ' has-error' : '')}>{summary.text}</span>
    </button>
  )
}

function SetupIcon() {
  return (
    <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" aria-hidden="true">
      <path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0" />
      <circle cx="16" cy="6" r="2" />
      <circle cx="10" cy="12" r="2" />
      <circle cx="18" cy="18" r="2" />
    </svg>
  )
}

function StartIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M6 4l14 8-14 8V4z" />
    </svg>
  )
}

function StopIcon() {
  return (
    <svg width="11" height="11" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <rect x="5" y="5" width="14" height="14" rx="1.5" />
    </svg>
  )
}
