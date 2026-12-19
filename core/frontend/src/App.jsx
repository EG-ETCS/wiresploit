/**
 * Module: App
 * Purpose: App shell: navbar, the main tab strip, the Nodes side panel (kept
 *          on every tab) and the active view.
 *          Views come from app/viewRegistry.js; shared state is provided
 *          through AppContext.
 * Owner: Full Stack team
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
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
import { ROUTE, resolveStartRoute } from './app/homeRoute.js'
import { useHashRoute } from './app/useHashRoute.js'

export default function App({ theme }) {
  const session = useSession()
  // The session tabs along the bottom of the Live timeline: Live, then the
  // stored sessions opened from the Sessions page.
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
  // Every home page and the session screen has its own address (the URL hash).
  const { route, go, back } = useHashRoute()
  const isRecording = session.current?.status === 'running'
  // Once the first session read has finished, the address the page was opened
  // with is checked: a recording or an open session shows the session screen,
  // a session screen with nothing to show falls back to the welcome page.
  const { hasLoaded } = session
  const hasStoredTab = sessionTabs.tabs.length > 0
  const hasOpenSession = Boolean(session.current)
  const isStartResolved = useRef(false)
  useEffect(() => {
    if (!hasLoaded || isStartResolved.current) return
    isStartResolved.current = true
    const start = resolveStartRoute(route, { isRecording, hasOpenSession, hasStoredTab })
    if (start.name !== route.name || start.dutId !== route.dutId) go(start, { replace: true })
  }, [hasLoaded, route, isRecording, hasOpenSession, hasStoredTab, go])
  // A recording found after a page reload goes straight to the session screen,
  // so it is not hidden.
  useEffect(() => {
    if (isRecording) go({ name: ROUTE.SESSION })
  }, [isRecording, go])
  // Home is unreachable while a recording runs, also with the browser's own
  // Back button: any other address is replaced with the session screen.
  useEffect(() => {
    if (isRecording && route.name !== ROUTE.SESSION) go({ name: ROUTE.SESSION }, { replace: true })
  }, [isRecording, route.name, go])
  const showStart = useCallback(() => go({ name: ROUTE.WELCOME }), [go])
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
      navigation: { activeViewId, showView: setActiveViewId, showPacket, showStart, route, go, back },
    }),
    [capture, session, sessionTabs, activeViewId, showPacket, showStart, route, go, back, theme, autoSave],
  )

  const ActiveView = findViewById(activeViewId)?.component

  // The address may say 'session' before the first read says if there is one.
  if (!hasLoaded && route.name === ROUTE.SESSION) return null

  if (route.name !== ROUTE.SESSION) {
    return (
      <AppContextProvider value={appState}>
        <HomeScreen />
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
