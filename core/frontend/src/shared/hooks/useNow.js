/**
 * Module: useNow
 * Purpose: The current time, refreshed on a fixed interval, so text such as
 *          "2 s ago" counts up on screen.
 * Owner: Full Stack team
 */
import { useEffect, useState } from 'react'

/**
 * @param {number} intervalMs How often to refresh, in milliseconds.
 * @returns {number} Date.now() as of the last tick.
 */
export function useNow(intervalMs) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), intervalMs)
    return () => window.clearInterval(timer)
  }, [intervalMs])
  return now
}

export default useNow
