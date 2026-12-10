/**
 * Module: useEventTypes
 * Purpose: The event types a session has, for the filter chips: read from
 *          Elasticsearch, plus any type the live stream brings that is not
 *          stored yet (C-18). Only types that are there get a chip.
 * Owner: Full Stack team
 */
import { useEffect, useMemo, useState } from 'react'
import { readSessionEventTypes } from '../api.js'
import { orderEventTypes, pickAnswerForSession } from '../lib/eventFilter.js'

const NO_PACKETS = []

/**
 * @param {string | null} sessionId null: only the types of livePackets.
 * @param {object[]} [livePackets] Packets held in the browser (Live tab only).
 * @returns {{eventTypes: string[], counts: Map<string, number>, error: string|null}}
 *   counts: events of each type stored when Elasticsearch was asked.
 */
export function useEventTypes(sessionId, livePackets = NO_PACKETS) {
  // The answer, with the session it is for: just after a tab switch the
  // previous session's types are not shown for this one.
  const [answer, setAnswer] = useState({ sessionId: null, types: NO_PACKETS, error: null })
  const { types: stored, error } = pickAnswerForSession(answer, sessionId)

  useEffect(() => {
    if (!sessionId) return undefined
    let isCurrent = true
    readSessionEventTypes(sessionId)
      .then((types) => isCurrent && setAnswer({ sessionId, types, error: null }))
      .catch(
        (reason) => isCurrent && setAnswer({ sessionId, types: NO_PACKETS, error: String(reason.message || reason) }),
      )
    return () => {
      isCurrent = false
    }
  }, [sessionId])

  const liveTypes = useMemo(() => {
    const seen = new Set()
    for (const packet of livePackets) if (packet.event_type) seen.add(packet.event_type)
    return [...seen]
  }, [livePackets])

  return useMemo(
    () => ({
      eventTypes: orderEventTypes([...stored.map((item) => item.event_type), ...liveTypes]),
      counts: new Map(stored.map((item) => [item.event_type, item.count])),
      error,
    }),
    [stored, liveTypes, error],
  )
}
