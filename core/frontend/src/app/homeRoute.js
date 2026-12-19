/**
 * Module: homeRoute
 * Purpose: The hash addresses of the home pages and the session screen, so
 *          each page has its own URL and the browser's back and forward
 *          buttons work. Pure functions (never mutate their inputs), no I/O,
 *          so the rules are tested without React.
 * Owner: Full Stack team
 *
 * A route is { name, dutId }. name is one of ROUTE; dutId is set only for
 * ROUTE.DUT_DETAILS. Addresses look like '#/nodes', '#/duts/DUT-80b1' or
 * '#/session'. The welcome page is '#/'.
 */

export const ROUTE = {
  WELCOME: 'welcome',
  SESSIONS: 'sessions',
  NEW_SESSION: 'new-session',
  NODES: 'nodes',
  DUTS: 'duts',
  DUT_DETAILS: 'dut-details',
  ENGINES: 'engines',
  PLUGINS: 'plugins',
  SETTINGS: 'settings',
  SESSION: 'session',
}

// A DUT ID uses the Backend's ID rule, as in sessionTabs.js.
const DUT_ID = /^[A-Za-z0-9_-]{1,64}$/

// The first path segment of each page that has an address of its own.
const TOP_LEVEL = [
  ROUTE.SESSIONS,
  ROUTE.NEW_SESSION,
  ROUTE.NODES,
  ROUTE.DUTS,
  ROUTE.ENGINES,
  ROUTE.PLUGINS,
  ROUTE.SETTINGS,
  ROUTE.SESSION,
]

/**
 * The address of a route.
 * @param {{name: string, dutId?: string|null}} route
 * @returns {string} For example '#/nodes' or '#/duts/DUT-80b1'.
 */
export function routeHash(route) {
  if (route.name === ROUTE.WELCOME) return '#/'
  if (route.name === ROUTE.DUT_DETAILS && route.dutId) {
    return `#/${ROUTE.DUTS}/${route.dutId}`
  }
  if (route.name === ROUTE.DUT_DETAILS) return `#/${ROUTE.DUTS}`
  return `#/${route.name}`
}

/**
 * The route an address points to. An unknown address opens the welcome
 * page. A DUT address with a bad DUT ID opens the DUTs page.
 * @param {string} hash For example '#/duts/DUT-80b1' or '' (empty).
 * @returns {{name: string, dutId: string|null}}
 */
export function parseRoute(hash) {
  const home = { name: ROUTE.WELCOME, dutId: null }
  const path = String(hash ?? '').replace(/^#/, '').replace(/^\/+/, '')
  const [first, second] = path.split('/')
  if (!first) return home
  if (first === ROUTE.DUTS) {
    if (second && DUT_ID.test(second)) return { name: ROUTE.DUT_DETAILS, dutId: second }
    return { name: ROUTE.DUTS, dutId: null }
  }
  if (TOP_LEVEL.includes(first)) return { name: first, dutId: null }
  return home
}

/**
 * The page one level up. A DUT page goes to the DUTs page. NEW_SESSION
 * goes to the welcome page like the others: the "opened from Sessions" case
 * is handled by browser history.
 * @param {{name: string, dutId?: string|null}} route
 * @returns {{name: string, dutId: null}}
 */
export function parentRoute(route) {
  if (route.name === ROUTE.DUT_DETAILS) return { name: ROUTE.DUTS, dutId: null }
  return { name: ROUTE.WELCOME, dutId: null }
}

/**
 * The page to show when the app starts or a stored address is opened.
 * While a recording runs the session screen is always shown. The session
 * screen with nothing to show (no open session and no stored tab) falls
 * back to the welcome page.
 * @param {{name: string, dutId?: string|null}} route The requested route.
 * @param {{isRecording: boolean, hasOpenSession: boolean, hasStoredTab: boolean}} state
 * @returns {{name: string, dutId: string|null}}
 */
export function resolveStartRoute(route, { isRecording, hasOpenSession, hasStoredTab }) {
  if (isRecording) return { name: ROUTE.SESSION, dutId: null }
  if (route.name === ROUTE.SESSION && !hasOpenSession && !hasStoredTab) {
    return { name: ROUTE.WELCOME, dutId: null }
  }
  return { name: route.name, dutId: route.dutId ?? null }
}
