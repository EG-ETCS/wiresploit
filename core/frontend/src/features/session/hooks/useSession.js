/**
 * Module: useSession
 * Purpose: The current session (set up or recording) and every configured
 *          node's state, as the Backend reports them, plus the last DUT and
 *          analyst used so the next setup starts from them. The analyst is
 *          kept in the browser, so it survives a page reload.
 * Owner: Full Stack team
 *
 * Node states (online, ready, recording, error) come from the Backend. Today
 * the Backend sets them from the answers to its own commands; nodes do not
 * report their state yet. The Backend also sends the saved session to nodes
 * that connect later, so this re-reads every few seconds to show that.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { readCurrentSession } from '../api.js'

const REFRESH_MS = 4000
const ANALYST_STORAGE_KEY = 'wiresploit.lastAnalyst'

function loadLastAnalyst() {
  try {
    return window.localStorage.getItem(ANALYST_STORAGE_KEY) || null
  } catch {
    // Storage blocked: the field starts empty
    return null
  }
}

function saveLastAnalyst(analyst) {
  try {
    window.localStorage.setItem(ANALYST_STORAGE_KEY, analyst)
  } catch {
    // Storage full or blocked: only this page load remembers it.
  }
}

/**
 * @returns {{
 *   current: object | null,
 *   nodes: {node_id: string, state: string, session_id: string|null, error: string|null}[],
 *   lastDutId: string | null, lastAnalyst: string | null, loadError: string | null,
 *   hasLoaded: boolean (true once the first read has finished, with an answer or an error),
 *   refresh: () => Promise<object | null>
 * }}
 */
export function useSession() {
  const [current, setCurrent] = useState(null)
  const [nodes, setNodes] = useState([])
  const [lastDutId, setLastDutId] = useState(null)
  const [lastAnalyst, setLastAnalyst] = useState(loadLastAnalyst)
  const [loadError, setLoadError] = useState(null)
  const [hasLoaded, setHasLoaded] = useState(false)
  const latestRead = useRef(0)

  /** Re-read from the Backend. Returns {session, nodes}, or null on error. */
  const refresh = useCallback(async () => {
    const read = ++latestRead.current
    try {
      const data = await readCurrentSession()
      // A newer read was started meanwhile (e.g. right after Start or Stop):
      // its answer is more recent, so this older one must not overwrite it.
      if (read !== latestRead.current) return data
      setCurrent(data.session)
      setNodes(data.nodes)
      if (data.session) {
        setLastDutId(data.session.dut_id)
        if (data.session.analyst) {
          setLastAnalyst(data.session.analyst)
          saveLastAnalyst(data.session.analyst)
        }
      }
      setLoadError(null)
      return data
    } catch (error) {
      if (read === latestRead.current) setLoadError(String(error.message || error))
      return null
    } finally {
      // The first read has settled, either way: the start page can be chosen.
      setHasLoaded(true)
    }
  }, [])

  // Read now, then every few seconds while the tab is visible.
  useEffect(() => {
    refresh()
    const timer = setInterval(() => {
      if (!document.hidden) refresh()
    }, REFRESH_MS)
    return () => clearInterval(timer)
  }, [refresh])

  return { current, nodes, lastDutId, lastAnalyst, loadError, hasLoaded, refresh }
}
