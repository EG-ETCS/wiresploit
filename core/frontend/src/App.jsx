/**
 * Module: App
 * Purpose: App shell: navbar, the main tab strip, the Nodes side panel (kept
 *          on every tab) and the active view.
 *          Views come from app/viewRegistry.js; shared state is provided
 *          through AppContext.
 * Owner: Full Stack team
 */
import { useCallback, useMemo, useState } from 'react'
import Navbar from './app/Navbar.jsx'
import TabBar from './shared/components/TabBar.jsx'
import { AppContextProvider } from './app/AppContext.jsx'
import { DEFAULT_VIEW_ID, VIEWS, VIEW_IDS, findViewById } from './app/viewRegistry.js'
import NodesSidebar from './features/nodes/components/NodesSidebar.jsx'
import { useCapture } from './features/liveTimeline/hooks/useCapture.js'
import { useSession } from './features/session/hooks/useSession.js'

export default function App() {
  const session = useSession()
  // Capture follows the session the Backend reports (e.g. after a page reload).
  const capture = useCapture(session.current)
  const [activeViewId, setActiveViewId] = useState(DEFAULT_VIEW_ID)
  const { selectPacket } = capture

  // An evidence link anywhere in the app jumps to the Live timeline and
  // selects that packet.
  const showPacket = useCallback(
    (packetId) => {
      selectPacket(packetId)
      setActiveViewId(VIEW_IDS.TIMELINE)
    },
    [selectPacket],
  )

  const appState = useMemo(
    () => ({
      capture,
      session,
      navigation: { activeViewId, showView: setActiveViewId, showPacket },
    }),
    [capture, session, activeViewId, showPacket],
  )

  const ActiveView = findViewById(activeViewId)?.component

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
