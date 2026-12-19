/**
 * Module: App
 * Purpose: App shell: navbar, the main tab strip, the Nodes side panel (kept
 *          on every tab) and the active view.
 *          Views come from app/viewRegistry.js; shared state is provided
 *          through AppContext.
 * Owner: Full Stack team
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import Navbar from './app/Navbar.jsx'
import TabBar from './shared/components/TabBar.jsx'
import { AppContextProvider } from './app/AppContext.jsx'
import { DEFAULT_VIEW_ID, VIEWS, VIEW_IDS, findViewById } from './app/viewRegistry.js'
import NodesSidebar from './features/nodes/components/NodesSidebar.jsx'
import { LIVE_KEEP_BEHIND, LIVE_KEEP_SHOWN, useCapture } from './features/liveTimeline/hooks/useCapture.js'
import { useSession } from './features/session/hooks/useSession.js'
import { useSessionTabs } from './features/session/hooks/useSessionTabs.js'
import { useAutoSave } from './features/session/hooks/useAutoSave.js'
import HomeScreen from './features/start/HomeScreen.jsx'
import { readPlace, writePlace } from './features/start/lib/place.js'

export default function App({ theme }) {
  const session = useSession()
  // The session tabs along the bottom of the Live timeline: Live, then the
  // stored sessions opened from File > Open session.
  const sessionTabs = useSessionTabs()
  const autoSave = useAutoSave()
  // The analyst scrolled up on the Live tab: it reads from the database then
  // (LiveTimelineView), so the stream's packets are not on screen.
  const [isLiveScrolledUp, setIsLiveScrolledUp] = useState(false)
  // Capture follows the session the Backend reports (e.g. after a page
  // reload). It holds fewer packets while the Live tab is behind another tab
  // or scrolled up, so a tab never holds more than 10,000 (C-19).
  const capture = useCapture(session.current, {
    keep: sessionTabs.isLiveActive && !isLiveScrolledUp ? LIVE_KEEP_SHOWN : LIVE_KEEP_BEHIND,
  })
  const [activeViewId, setActiveViewId] = useState(DEFAULT_VIEW_ID)
  // The app opens on the start page. A recording found after a page reload
  // goes straight to the main page, so it is not hidden. After a refresh the
  // page the analyst was on comes back.
  const [isStartShown, setIsStartShown] = useState(() => !readPlace().isMain)
  const isRecording = session.current?.status === 'running'
  const leaveStart = useCallback(() => {
    writePlace({ isMain: true })
    setIsStartShown(false)
  }, [])
  const showStart = useCallback(() => {
    writePlace({ isMain: false })
    setIsStartShown(true)
  }, [])
  useEffect(() => {
    if (isRecording) leaveStart()
  }, [isRecording, leaveStart])
  const { selectPacket } = capture
  const { selectLive } = sessionTabs

  // An evidence link anywhere in the app jumps to the Live timeline's Live
  // tab and selects that packet.
  const showPacket = useCallback(
    (packetId) => {
      selectPacket(packetId)
      selectLive()
      setActiveViewId(VIEW_IDS.TIMELINE)
    },
    [selectPacket, selectLive],
  )

  const appState = useMemo(
    () => ({
      capture,
      session,
      sessionTabs,
      setIsLiveScrolledUp,
      theme,
      autoSave,
      navigation: { activeViewId, showView: setActiveViewId, showPacket, showStart },
    }),
    [capture, session, sessionTabs, activeViewId, showPacket, showStart, theme, autoSave],
  )

  const ActiveView = findViewById(activeViewId)?.component

  if (isStartShown) {
    return (
      <AppContextProvider value={appState}>
        <HomeScreen onEnter={leaveStart} />
      </AppContextProvider>
    )
  }

  return (
    <AppContextProvider value={appState}>
      <div className="app">
        <Navbar />
        <TabBar tabs={VIEWS} activeId={activeViewId} onSelect={setActiveViewId} />
        <div className="app-body">
          <NodesSidebar />
          <div className="app-main">{ActiveView && <ActiveView />}</div>
        </div>
      </div>
    </AppContextProvider>
  )
}
