/**
 * Module: SessionTabStrip
 * Purpose: The session tabs along the bottom of the Live timeline, as in a
 *          logic analyzer: the Live tab (the session recording now) first,
 *          then one closable tab per stored session opened from
 *          File > Open session.
 * Owner: Full Stack team
 */
import { useAppContext } from '../../../app/AppContext.jsx'
import TabBar from '../../../shared/components/TabBar.jsx'
import { LIVE_TAB_ID } from '../lib/sessionTabs.js'
import '../session.css'

export default function SessionTabStrip() {
  const { sessionTabs, capture } = useAppContext()
  const liveTab = {
    id: LIVE_TAB_ID,
    label: (
      <>
        <span className={'session-tab-dot' + (capture.isCapturing ? ' is-live' : '')} aria-hidden="true" />
        Live
      </>
    ),
  }
  const storedTabs = sessionTabs.tabs.map((tab) => ({ id: tab.id, label: tab.name, isClosable: true }))

  return (
    <div className="session-tabstrip" aria-label="Sessions">
      <TabBar
        tabs={[liveTab, ...storedTabs]}
        activeId={sessionTabs.activeId}
        onSelect={sessionTabs.select}
        onClose={sessionTabs.close}
        variant="secondary"
      />
    </div>
  )
}
