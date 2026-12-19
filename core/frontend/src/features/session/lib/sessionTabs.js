/**
 * Module: sessionTabs
 * Purpose: The session tabs along the bottom of the Live timeline: the Live
 *          tab (the session recording now) first, then one tab per stored
 *          session the analyst opened from File > Open session. Pure
 *          functions (never mutate their inputs), no I/O, so the rules are
 *          tested without React.
 * Owner: Full Stack team
 *
 * State: { tabs: [{ id, name, startedAt, eventCount, dutName, dutVoltage }], activeId }. tabs
 * holds only the stored sessions; the Live tab is always there and is not in
 * the list.
 * activeId is LIVE_TAB_ID or the id (session_id) of an open stored tab.
 */

export const LIVE_TAB_ID = 'live'

// The Backend's session ID rule (app/ids.py ID_PATTERN).
const SESSION_ID = /^[A-Za-z0-9_-]{1,64}$/

/** @returns {{tabs: object[], activeId: string}} Only the Live tab. */
export function initialTabsState() {
  return { tabs: [], activeId: LIVE_TAB_ID }
}

/**
 * Open a stored session in a tab and select it. A session already open is
 * only selected, never opened twice.
 * @param {{tabs: object[], activeId: string}} state
 * @param {{session_id: string, name: string, started_at?: string|null, event_count?: number|null}} session
 */
export function openStoredTab(state, session) {
  if (state.tabs.some((tab) => tab.id === session.session_id)) {
    return { ...state, activeId: session.session_id }
  }
  const tab = {
    id: session.session_id,
    name: session.name,
    startedAt: session.started_at ?? null,
    eventCount: session.event_count ?? null,
    dutName: session.dut?.name ?? null,
    dutVoltage: session.dut?.voltage_v ?? null,
  }
  return { tabs: [...state.tabs, tab], activeId: tab.id }
}

/**
 * Close a stored tab. If it was selected, the tab to its left is selected
 * (the Live tab when it was the first).
 * @param {{tabs: object[], activeId: string}} state
 * @param {string} tabId
 */
export function closeStoredTab(state, tabId) {
  const index = state.tabs.findIndex((tab) => tab.id === tabId)
  if (index === -1) return state
  const tabs = state.tabs.filter((tab) => tab.id !== tabId)
  if (state.activeId !== tabId) return { ...state, tabs }
  const activeId = index > 0 ? tabs[index - 1].id : LIVE_TAB_ID
  return { tabs, activeId }
}

/**
 * Select a tab. An id that is neither the Live tab nor an open tab is ignored.
 * @param {{tabs: object[], activeId: string}} state
 * @param {string} tabId
 */
export function selectTab(state, tabId) {
  if (state.activeId === tabId) return state
  if (tabId !== LIVE_TAB_ID && !state.tabs.some((tab) => tab.id === tabId)) return state
  return { ...state, activeId: tabId }
}

/** @returns {string} What is kept in the browser, so the tabs survive a page reload. */
export function serializeTabs(state) {
  return JSON.stringify({ tabs: state.tabs, activeId: state.activeId })
}

/**
 * Read the tabs kept in the browser. Anything unreadable gives only the Live
 * tab; entries that are not valid tabs are dropped, and so are repeats.
 * @param {string | null} text
 * @returns {{tabs: object[], activeId: string}}
 */
export function parseSavedTabs(text) {
  let saved
  try {
    saved = JSON.parse(text)
  } catch {
    return initialTabsState()
  }
  if (!saved || !Array.isArray(saved.tabs)) return initialTabsState()
  const tabs = []
  for (const tab of saved.tabs) {
    if (!tab || typeof tab.id !== 'string' || !SESSION_ID.test(tab.id)) continue
    if (tabs.some((kept) => kept.id === tab.id)) continue
    tabs.push({
      id: tab.id,
      name: typeof tab.name === 'string' && tab.name ? tab.name : tab.id,
      startedAt: typeof tab.startedAt === 'string' ? tab.startedAt : null,
      eventCount: Number.isInteger(tab.eventCount) && tab.eventCount >= 0 ? tab.eventCount : null,
      dutName: typeof tab.dutName === 'string' && tab.dutName ? tab.dutName : null,
      dutVoltage: typeof tab.dutVoltage === 'number' ? tab.dutVoltage : null,
    })
  }
  const activeId = tabs.some((tab) => tab.id === saved.activeId) ? saved.activeId : LIVE_TAB_ID
  return { tabs, activeId }
}
