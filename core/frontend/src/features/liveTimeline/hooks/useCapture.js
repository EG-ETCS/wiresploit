/**
 * Module: useCapture
 * Purpose: Live capture state for the whole app: the packet feed, capture
 *          on/off, stream connection, selection and the session clock.
 * Owner: Full Stack team
 *
 * This is a LIVE TIMELINE, not a dashboard: it does not load what is already in
 * the database. The feed starts empty. Start capture tells the Backend to
 * push NEW documents over SSE. "Show now, fix later": each packet is shown
 * as soon as it arrives, and one that belongs before packets already shown
 * is inserted at its place (see lib/packetOrder.js), so the list is always
 * sorted by timestamp. Stop capture pauses recording but keeps the session open.
 * Clear only empties the local display buffer;
 * Elasticsearch keeps the full session.
 *
 * The Backend decides what is recording. This follows the current session it
 * reports (useSession), so after a page reload the recording session is shown
 * again (clock, Stop button, and its newest stored packets, loaded from
 * Elasticsearch), and a pause pressed in another tab ends capture here too.
 * Each new session starts with an empty table and its own
 * clock; the last session's packets stay visible after Stop until the next
 * Start (or Clear).
 *
 * Only the newest packets are held (C-19): `keep` of them, 10,000 while the
 * Live tab is selected and 2,000 behind another tab. Older ones drop off and
 * stay in Elasticsearch; the Live tab reads them again when the analyst
 * scrolls up. packetCount still counts the whole session.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { readSessionPacketPage, startPacketStream } from '../api.js'
import {
  closeSession as closeSessionRequest,
  startSession,
  stopSession,
} from '../../session/api.js'
import { addStoredPackets, keepNewest, mergePackets, restoreNewestPage } from '../lib/packetOrder.js'
import { PAGE_SIZE, cursorFor } from '../lib/storedWindow.js'

const CLOCK_TICK_MS = 1000
// After a page reload the stored packets are loaded twice: the newest page at
// once, and after this, the ones stored after that page, for the packets
// that were still on their way to Elasticsearch (Fluent Bit flushes every
// second) during the reload. At most CATCH_UP_PAGES pages.
const RELOAD_AGAIN_MS = 5000
const CATCH_UP_PAGES = 5
// Packet IDs remembered to drop repeats; beyond this, only the held ones.
const SEEN_ID_LIMIT = 30000
export const LIVE_KEEP_SHOWN = 10000
export const LIVE_KEEP_BEHIND = 2000

/**
 * @param {object | null} currentSession The Backend's current session
 *   (useSession().current): a session set up or recording, or null.
 * @param {{keep?: number}} [options] keep: the most packets held (the newest).
 * @returns {{
 *   packets: object[], packetCount: number, hasOlder: boolean,
 *   clearedThrough: object | null, isCapturing: boolean, isConnected: boolean,
 *   captureError: string | null, selectedPacketId: string | null,
 *   selectPacket: (packetId: string | null) => void, elapsedMs: number,
 *   startCapture: (sessionId: string) => Promise<string | null>,
 *   stopCapture: () => Promise<void>, closeSession: (sessionId: string) => Promise<void>,
 *   clearCaptureError: () => void,
 *   clearPackets: () => void
 * }}
 */
export function useCapture(currentSession, { keep = LIVE_KEEP_SHOWN } = {}) {
  const [packets, setPackets] = useState([])
  // The newest packet when Clear was pressed: older ones are not shown again.
  const [clearedThrough, setClearedThrough] = useState(null)
  const keepRef = useRef(keep)
  keepRef.current = keep
  const packetsRef = useRef(packets)
  packetsRef.current = packets
  const [isCapturing, setIsCapturing] = useState(false)
  const [isConnected, setIsConnected] = useState(false)
  const [captureError, setCaptureError] = useState(null)
  const [selectedPacketId, setSelectedPacketId] = useState(null)
  const [elapsedMs, setElapsedMs] = useState(0)

  // When the session shown started (ms since epoch); the clock counts from it.
  const sessionStartMs = useRef(null)
  const isCapturingRef = useRef(false)
  // Ids already appended, so a repeated frame never creates a duplicate row.
  const seenPacketIds = useRef(new Set())
  // The session being recorded, so Stop knows which one to stop.
  const activeSessionId = useRef(null)
  // The session whose packets the table shows: only packets stamped with this
  // session_id (the one the Core generated) are kept. It stays set after Stop,
  // so packets still on their way through Fluent Bit are added too; the
  // Backend stops sending them a few seconds after Stop.
  const shownSessionId = useRef(null)
  // Bumped by Clear and by each new session: a load of stored packets started
  // before that is ignored (Clear must not be undone by it).
  const loadGeneration = useRef(0)

  const appendPackets = useCallback((incomingPackets) => {
    // Dedup OUTSIDE the state updater: the updater must be pure, or React
    // StrictMode's double-invoke would mark the id seen on the first call and
    // drop the packet on the second (nothing would render).
    const freshPackets = incomingPackets.filter(
      (packet) => !seenPacketIds.current.has(String(packet.id)),
    )
    if (freshPackets.length === 0) return
    rememberSeen(freshPackets)
    // isLive makes the table flash newly arrived rows. mergePackets keeps the
    // list sorted and marks late=true on any packet it had to insert above.
    const taggedPackets = freshPackets.map((packet) => ({ ...packet, isLive: true }))
    setPackets((previous) => keepNewest(mergePackets(previous, taggedPackets), keepRef.current))
  }, [])

  // Repeats come close together: past the limit, only the held IDs are kept.
  function rememberSeen(newPackets) {
    if (seenPacketIds.current.size + newPackets.length > SEEN_ID_LIMIT) {
      seenPacketIds.current = new Set(packetsRef.current.map((packet) => String(packet.id)))
    }
    newPackets.forEach((packet) => seenPacketIds.current.add(String(packet.id)))
  }

  // Fewer kept (the Live tab is behind another tab): drop the oldest now.
  useEffect(() => {
    setPackets((previous) => keepNewest(previous, keep))
  }, [keep])

  // Open the stream once. The Backend only pushes while capturing, so nothing
  // arrives until the user presses Start capture.
  useEffect(() => {
    const eventSource = startPacketStream({
      onOpen: () => setIsConnected(true),
      onError: () => setIsConnected(false),
      // One state update per stream frame (a batch), not one per packet.
      onPackets: (batch) => {
        const sessionId = shownSessionId.current
        if (!sessionId) return
        const ofThisSession = batch.filter((packet) => packet.session_id === sessionId)
        if (ofThisSession.length > 0) appendPackets(ofThisSession)
      },
    })
    return () => eventSource.close()
  }, [appendPackets])

  const elapsedSinceStart = () => Math.max(0, Date.now() - sessionStartMs.current)

  // Session clock: ticks while capturing.
  useEffect(() => {
    if (!isCapturing) return undefined
    const tick = () => setElapsedMs(elapsedSinceStart())
    tick()
    const timer = setInterval(tick, CLOCK_TICK_MS)
    return () => clearInterval(timer)
  }, [isCapturing])

  // Capture a session: a session not shown yet starts with an empty table.
  const beginSession = useCallback((sessionId, startedAtMs) => {
    if (shownSessionId.current !== sessionId) {
      setPackets([])
      setClearedThrough(null)
      setSelectedPacketId(null)
      seenPacketIds.current.clear()
      loadGeneration.current += 1
    }
    activeSessionId.current = sessionId
    shownSessionId.current = sessionId
    sessionStartMs.current = startedAtMs
    isCapturingRef.current = true
    setIsCapturing(true)
  }, [])

  // Capture ended: the clock keeps the session's length, the table its packets
  // (and the ones still on their way, which the Backend sends a few seconds more).
  const endSession = useCallback(() => {
    activeSessionId.current = null
    isCapturingRef.current = false
    if (sessionStartMs.current !== null) setElapsedMs(elapsedSinceStart())
    setIsCapturing(false)
  }, [])

  // A session recording since before this page opened: load its newest
  // stored packets (one page), so the table continues from them and the
  // count covers the whole session. Older ones load as the analyst scrolls up.
  // Returns {after}: the cursor after that page (null: nothing was stored
  // yet), or null when the load failed or is no longer wanted.
  const loadStoredPackets = useCallback(async (sessionId) => {
    const generation = loadGeneration.current
    // Cleared, or another session shown, meanwhile: these are not wanted now.
    const isWanted = () => generation === loadGeneration.current && shownSessionId.current === sessionId
    try {
      const { packets: stored, total } = await readSessionPacketPage(sessionId, { isNewestPage: true, size: PAGE_SIZE })
      if (!isWanted()) return null
      rememberSeen(stored.filter((packet) => !seenPacketIds.current.has(String(packet.id))))
      setPackets((previous) => keepNewest(restoreNewestPage(previous, stored, total), keepRef.current))
      return { after: stored.length > 0 ? cursorFor(stored[stored.length - 1]) : null }
    } catch (error) {
      if (isWanted()) {
        setCaptureError(`Could not load the packets recorded before this page opened: ${error.message || error}`)
      }
      return null
    }
  }, [])

  // The second load: the packets stored after the first load's page (from
  // the start if it had none), page by page, until a page brings nothing new
  // (the stream has them) or the end.
  const loadMissedPackets = useCallback(async (sessionId, after) => {
    const generation = loadGeneration.current
    const isWanted = () => generation === loadGeneration.current && shownSessionId.current === sessionId
    let cursor = after
    try {
      for (let pageNumber = 0; (pageNumber === 0 || cursor) && pageNumber < CATCH_UP_PAGES; pageNumber += 1) {
        const request = cursor ? { after: cursor } : {}
        const answer = await readSessionPacketPage(sessionId, { ...request, size: PAGE_SIZE })
        if (!isWanted()) return
        const missing = answer.packets.filter((packet) => !seenPacketIds.current.has(String(packet.id)))
        if (missing.length > 0) {
          rememberSeen(missing)
          setPackets((previous) => keepNewest(addStoredPackets(previous, missing), keepRef.current))
        }
        if (missing.length === 0) return
        cursor = answer.next
      }
    } catch (error) {
      if (isWanted()) {
        setCaptureError(`Could not load the packets recorded during the page reload: ${error.message || error}`)
      }
    }
  }, [])

  // Follow the Backend: a session recording that is not shown here (page
  // reloaded, or started in another tab) is shown; a pause or close in another
  // tab ends capture here while the open session can remain current.
  const currentId = currentSession?.session_id ?? null
  const currentStatus = currentSession?.status ?? null
  const currentStartedAt = currentSession?.started_at ?? null
  useEffect(() => {
    const activeId = activeSessionId.current
    if (currentStatus === 'running') {
      if (currentId !== activeId) {
        beginSession(currentId, Date.parse(currentStartedAt) || Date.now())
        loadStoredPackets(currentId).then((loaded) => {
          if (loaded) setTimeout(() => loadMissedPackets(currentId, loaded.after), RELOAD_AGAIN_MS)
        })
      }
    } else if (activeId) {
      endSession()
    }
  }, [currentId, currentStatus, currentStartedAt, beginSession, endSession, loadStoredPackets, loadMissedPackets])

  // Start = the Backend sends the session + DUT info to every configured node
  // and starts them. Returns an error message, or null once capturing.
  const startCapture = useCallback(async (sessionId) => {
    setCaptureError(null)
    try {
      await startSession(sessionId)
      beginSession(sessionId, Date.now())
      return null
    } catch (error) {
      const message = String(error.message || error)
      setCaptureError(message)
      return message
    }
  }, [beginSession])

  const stopCapture = useCallback(async () => {
    setCaptureError(null)
    const sessionId = activeSessionId.current
    try {
      if (sessionId) {
        const result = await stopSession(sessionId)
        const notStopped = result.nodes.filter((node) => !node.ok).map((node) => node.node_id)
        if (notStopped.length > 0) {
          setCaptureError(`Stopped, but ${notStopped.join(', ')} did not confirm and may still be recording`)
        }
      }
    } catch (error) {
      // 409: the Backend says it is not recording any more, so stop here too.
      if (error.status !== 409) {
        setCaptureError(String(error.message || error))
        return
      }
    }
    endSession()
  }, [endSession])

  const closeSession = useCallback(async (sessionId) => {
    setCaptureError(null)
    try {
      const result = await closeSessionRequest(sessionId)
      const notClosed = result.nodes.filter((node) => !node.ok).map((node) => node.node_id)
      if (notClosed.length > 0) {
        setCaptureError(`Session closed in Core, but ${notClosed.join(', ')} did not confirm and may need attention`)
      }
    } catch (error) {
      setCaptureError(String(error.message || error))
      return
    }
    endSession()
  }, [endSession])

  const clearCaptureError = useCallback(() => setCaptureError(null), [])

  // Clear empties the table. While capturing, the clock keeps running.
  const clearPackets = useCallback(() => {
    loadGeneration.current += 1
    const newest = packetsRef.current[packetsRef.current.length - 1]
    if (newest) setClearedThrough(newest)
    setPackets([])
    setSelectedPacketId(null)
    seenPacketIds.current.clear()
    if (!isCapturingRef.current) {
      sessionStartMs.current = null
      setElapsedMs(0)
    }
  }, [])

  return {
    packets,
    // Rows are numbered by their place in the session, so the last one's
    // number is the session's count.
    packetCount: packets[packets.length - 1]?.rowNumber ?? 0,
    hasOlder: (packets[0]?.rowNumber ?? 1) > 1,
    clearedThrough,
    isCapturing,
    isConnected,
    captureError,
    selectedPacketId,
    selectPacket: setSelectedPacketId,
    elapsedMs,
    startCapture,
    stopCapture,
    closeSession,
    clearCaptureError,
    clearPackets,
  }
}
