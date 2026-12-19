/**
 * Module: useHashRoute
 * Purpose: The current route, read from the URL hash (see homeRoute.js), and
 *          the functions to change it. The browser's back and forward
 *          buttons work because every page has its own hash.
 * Owner: Full Stack team
 *
 * Back: when the previous history entry is a page of this app, back() goes
 * there with history.back(). Otherwise (the page was opened by a link or a
 * reload with nothing before it) it goes to the parent page. To know which,
 * a depth counter is kept in sessionStorage ('wiresploit.navDepth'): go()
 * adds 1, and a hashchange caused by back() takes 1 away. Moves made with
 * the browser's own buttons are not counted, so the counter can be too high
 * after them; back() then still lands on a page of this app or the browser
 * history's edge, never on a wrong page of the app.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { parentRoute, parseRoute, routeHash } from './homeRoute.js'

const DEPTH_KEY = 'wiresploit.navDepth'

function readDepth() {
  try {
    const depth = Number.parseInt(window.sessionStorage.getItem(DEPTH_KEY) ?? '0', 10)
    return Number.isFinite(depth) && depth > 0 ? depth : 0
  } catch {
    // Storage blocked: back() always goes to the parent page.
    return 0
  }
}

function writeDepth(depth) {
  try {
    window.sessionStorage.setItem(DEPTH_KEY, String(Math.max(0, depth)))
  } catch {
    // Storage blocked: nothing to keep.
  }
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
  // Set by back() just before history.back(), so the hashchange it causes
  // lowers the depth instead of being counted as a forward move.
  const isGoingBack = useRef(false)

  useEffect(() => {
    const handleHashChange = () => {
      if (isGoingBack.current) {
        isGoingBack.current = false
        writeDepth(readDepth() - 1)
      }
      setRoute(parseRoute(window.location.hash))
    }
    window.addEventListener('hashchange', handleHashChange)
    return () => window.removeEventListener('hashchange', handleHashChange)
  }, [])

  const go = useCallback((next, { replace = false } = {}) => {
    const hash = routeHash(next)
    if (window.location.hash === hash || (hash === '#/' && !window.location.hash)) return
    if (replace) {
      window.location.replace(hash)
      return
    }
    writeDepth(readDepth() + 1)
    window.location.hash = hash
  }, [])

  const back = useCallback(() => {
    if (readDepth() > 0) {
      isGoingBack.current = true
      window.history.back()
      return
    }
    go(parentRoute(parseRoute(window.location.hash)), { replace: true })
  }, [go])

  return { route, go, back }
}
