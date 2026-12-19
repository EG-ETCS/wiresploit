/**
 * Module: useHashRoute
 * Purpose: The current route, read from the URL hash (see homeRoute.js), and
 *          the functions to change it. The browser's back and forward
 *          buttons work because every page has its own hash.
 * Owner: Full Stack team
 *
 * Back: each history entry this hook adds carries an index in history.state
 * ({ wsIndex }): go() pushes the entry with the current index plus 1. An
 * entry without one (the page was opened by a link or a reload of the first
 * entry) counts as index 0. back() calls history.back() only when the
 * current index is above 0, so it always lands on a page of this app. At
 * index 0 it goes to the parent page instead, replacing the entry. The
 * browser's own back and forward buttons and reloads keep the index right,
 * because it lives in the entry itself.
 */
import { useCallback, useEffect, useState } from 'react'
import { parentRoute, parseRoute, routeHash } from './homeRoute.js'

/** The index of the current history entry: 0 when it has none. */
function currentIndex() {
  const index = window.history.state?.wsIndex
  return Number.isInteger(index) && index > 0 ? index : 0
}

/**
 * @returns {{
 *   route: {name: string, dutId: string|null},
 *   go: (route: {name: string, dutId?: string|null}, options?: {replace?: boolean}) => void,
 *   back: () => void
 * }} go opens a page (replace: true replaces the current history entry
 *   instead of adding one). back goes one page back.
 */
export function useHashRoute() {
  const [route, setRoute] = useState(() => parseRoute(window.location.hash))

  // The browser's own back and forward buttons, or a hash typed by hand.
  useEffect(() => {
    const handleHashChange = () => setRoute(parseRoute(window.location.hash))
    window.addEventListener('hashchange', handleHashChange)
    return () => window.removeEventListener('hashchange', handleHashChange)
  }, [])

  const go = useCallback((next, { replace = false } = {}) => {
    const hash = routeHash(next)
    if (window.location.hash === hash || (hash === '#/' && !window.location.hash)) return
    const index = currentIndex()
    // pushState and replaceState do not fire hashchange: update the route here.
    if (replace) window.history.replaceState({ wsIndex: index }, '', hash)
    else window.history.pushState({ wsIndex: index + 1 }, '', hash)
    setRoute(parseRoute(hash))
  }, [])

  const back = useCallback(() => {
    if (currentIndex() > 0) {
      window.history.back()
      return
    }
    go(parentRoute(parseRoute(window.location.hash)), { replace: true })
  }, [go])

  return { route, go, back }
}
