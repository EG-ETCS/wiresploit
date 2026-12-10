/**
 * Module: useSessionTabs
 * Purpose: The session tabs along the bottom of the Live timeline, for the
 *          whole app: which stored sessions are open and which tab is
 *          selected. Kept in the browser, so the tabs survive a page reload.
 *          The rules are in lib/sessionTabs.js.
 * Owner: Full Stack team
 */
import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  LIVE_TAB_ID,
  closeStoredTab,
  openStoredTab,
  parseSavedTabs,
  selectTab,
  serializeTabs,
} from '../lib/sessionTabs.js'

const STORAGE_KEY = 'wiresploit.sessionTabs'

function loadSavedTabs() {
  try {
    return parseSavedTabs(window.localStorage.getItem(STORAGE_KEY))
  } catch {
    // Storage blocked: start with the Live tab only
    return parseSavedTabs(null)
  }
}

/**
 * @returns {{
 *   tabs: {id: string, name: string, startedAt: string|null, eventCount: number|null}[],
 *   activeId: string, isLiveActive: boolean, activeTab: object | null,
 *   open: (session: object) => void, close: (tabId: string) => void,
 *   select: (tabId: string) => void, selectLive: () => void,
 * }}
 */
export function useSessionTabs() {
  const [state, setState] = useState(loadSavedTabs)

  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, serializeTabs(state))
    } catch {
      // Storage full or blocked: the tabs still work, they are just not kept.
    }
  }, [state])

  const open = useCallback((session) => setState((previous) => openStoredTab(previous, session)), [])
  const close = useCallback((tabId) => setState((previous) => closeStoredTab(previous, tabId)), [])
  const select = useCallback((tabId) => setState((previous) => selectTab(previous, tabId)), [])
  const selectLive = useCallback(() => setState((previous) => selectTab(previous, LIVE_TAB_ID)), [])

  return useMemo(() => {
    const isLiveActive = state.activeId === LIVE_TAB_ID
    return {
      tabs: state.tabs,
      activeId: state.activeId,
      isLiveActive,
      activeTab: isLiveActive ? null : state.tabs.find((tab) => tab.id === state.activeId) ?? null,
      open,
      close,
      select,
      selectLive,
    }
  }, [state, open, close, select, selectLive])
}
