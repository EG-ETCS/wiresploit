/**
 * Module: packetOrder
 * Purpose: "Show now, fix later" ordering for the live timeline. Packets are
 *          shown the moment they arrive; any packet that belongs before one
 *          already shown is inserted at its place. The list is therefore
 *          ALWAYS sorted by (timestamp_ns, node_id), the same order as the
 *          Backend and Elasticsearch, whatever order the stream delivers.
 *          Pure functions (never mutate their inputs), no I/O.
 * Owner: Full Stack team
 */

/**
 * timestamp_ns arrives as a string (nanoseconds do not fit in a JS number),
 * so it is compared as a BigInt.
 * @param {object} packet
 * @returns {bigint} The packet's capture time in nanoseconds (0 if missing).
 */
export function getTimestampNs(packet) {
  try {
    return BigInt(packet.timestamp_ns)
  } catch {
    return 0n
  }
}

/**
 * Sort order: timestamp_ns, then node_id.
 * @returns {number} Negative if `left` sorts first, positive if `right` does, 0 if tied.
 */
export function comparePackets(left, right) {
  const leftNs = getTimestampNs(left)
  const rightNs = getTimestampNs(right)
  if (leftNs !== rightNs) return leftNs < rightNs ? -1 : 1
  const leftNode = String(left.node_id ?? '')
  const rightNode = String(right.node_id ?? '')
  if (leftNode === rightNode) return 0
  return leftNode < rightNode ? -1 : 1
}

/**
 * Index of the first packet that sorts AFTER `packet` (binary search), so
 * tied packets keep their arrival order.
 * @param {object[]} packets Sorted packets.
 * @param {object} packet
 * @returns {number}
 */
function findInsertIndex(packets, packet) {
  let low = 0
  let high = packets.length
  while (low < high) {
    const middle = (low + high) >> 1
    if (comparePackets(packets[middle], packet) <= 0) low = middle + 1
    else high = middle
  }
  return low
}

/**
 * The No. column is the packet's position in the session, in time order
 * (1-based). The list may start after the session's first packets (older
 * ones are dropped, C-19), so the first row's number is given.
 * Renumbers from `startIndex` to the end, copying only rows whose number
 * changed. Mutates the given array (not the packet objects).
 * @param {object[]} packets
 * @param {number} startIndex
 * @param {number} [firstNumber=1] The number of packets[0].
 */
function renumberFrom(packets, startIndex, firstNumber = 1) {
  for (let index = startIndex; index < packets.length; index += 1) {
    const rowNumber = firstNumber + index
    if (packets[index].rowNumber !== rowNumber) {
      packets[index] = { ...packets[index], rowNumber }
    }
  }
}

/**
 * Add a batch of new packets to the sorted list.
 * - A packet that sorts at or after the last shown packet goes at the end.
 * - Otherwise it is inserted at its place and marked late=true (the table
 *   highlights it). This check is done HERE, not trusted from the Backend,
 *   so ordering holds even for packets the Backend did not flag.
 * - When older packets were dropped from the list (its first row is not
 *   No. 1), a packet that sorts before the first row belongs with them: it is
 *   not added (it is in Elasticsearch), and the rows' numbers move up by one.
 * @param {object[]} previous Sorted packets currently shown (not mutated).
 * @param {object[]} incoming New packets, any order.
 * @returns {object[]} A new sorted, renumbered list.
 */
export function mergePackets(previous, incoming) {
  if (incoming.length === 0) return previous
  let firstNumber = previous[0]?.rowNumber ?? 1
  let sortedIncoming = [...incoming].sort(comparePackets)
  if (firstNumber > 1) {
    const kept = sortedIncoming.filter((packet) => comparePackets(packet, previous[0]) >= 0)
    firstNumber += sortedIncoming.length - kept.length
    sortedIncoming = kept
  }
  const nextPackets = [...previous]
  let firstChangedIndex = firstNumber === (previous[0]?.rowNumber ?? 1) ? nextPackets.length : 0

  sortedIncoming.forEach((packet) => {
    const last = nextPackets[nextPackets.length - 1]
    if (!last || comparePackets(last, packet) <= 0) {
      nextPackets.push({ ...packet, late: false })
      return
    }
    const insertIndex = findInsertIndex(nextPackets, packet)
    nextPackets.splice(insertIndex, 0, { ...packet, late: true })
    firstChangedIndex = Math.min(firstChangedIndex, insertIndex)
  })

  renumberFrom(nextPackets, Math.min(firstChangedIndex, previous.length), firstNumber)
  return nextPackets
}

/**
 * Add the newest page of stored packets (read again after a page reload).
 * They were captured before this page opened, so they are neither late nor
 * new (no highlight). Packets already shown (same id) are kept as they are.
 * Rows are numbered from what Elasticsearch counts: `total` packets up to
 * the page's last one.
 * @param {object[]} previous Sorted packets currently shown (not mutated).
 * @param {object[]} page The newest stored packets, in time order.
 * @param {number} total How many packets of the session are stored.
 * @returns {object[]} A new sorted, renumbered list.
 */
export function restoreNewestPage(previous, page, total) {
  if (page.length === 0) return previous
  const shownIds = new Set(previous.map((packet) => String(packet.id)))
  const missing = page.filter((packet) => !shownIds.has(String(packet.id)))
  const nextPackets = [...previous, ...missing.map((packet) => ({ ...packet, late: false, isLive: false }))]
  nextPackets.sort(comparePackets) // stable: ties keep their order
  // Rows before the page's first packet are older than it: count them back.
  const before = nextPackets.findIndex((packet) => comparePackets(packet, page[0]) >= 0)
  const firstNumber = Math.max(1, total - page.length - Math.max(0, before) + 1)
  renumberFrom(nextPackets, 0, firstNumber)
  return nextPackets
}

/**
 * Add stored packets read after the ones shown (the second load after a page
 * reload: packets that were on their way to Elasticsearch during the reload).
 * Like restoreNewestPage, they are neither late nor new. Packets already
 * shown are kept as they are; one that sorts before the first row, when
 * older rows were dropped, is left out. Rows are numbered on from the first.
 * @param {object[]} previous Sorted packets currently shown (not mutated).
 * @param {object[]} page Stored packets, in time order.
 * @returns {object[]} A new sorted, renumbered list.
 */
export function addStoredPackets(previous, page) {
  const shownIds = new Set(previous.map((packet) => String(packet.id)))
  const first = previous[0]
  const firstNumber = first?.rowNumber ?? 1
  const missing = page.filter(
    (packet) =>
      !shownIds.has(String(packet.id)) && (!first || firstNumber === 1 || comparePackets(packet, first) >= 0),
  )
  if (missing.length === 0) return previous
  const nextPackets = [...previous, ...missing.map((packet) => ({ ...packet, late: false, isLive: false }))]
  nextPackets.sort(comparePackets)
  renumberFrom(nextPackets, 0, firstNumber)
  return nextPackets
}

/**
 * Keep only the newest `limit` packets: older ones are dropped from the top
 * (they stay in Elasticsearch). Row numbers do not change.
 * @param {object[]} packets Sorted packets (not mutated).
 * @param {number} limit
 * @returns {object[]}
 */
export function keepNewest(packets, limit) {
  return packets.length > limit ? packets.slice(packets.length - limit) : packets
}

/**
 * Remove one packet by id and renumber the rows after it.
 * @param {object[]} previous Sorted packets (not mutated).
 * @param {string} packetId
 * @returns {object[]}
 */
export function removePacketById(previous, packetId) {
  const key = String(packetId)
  const removedIndex = previous.findIndex((packet) => String(packet.id) === key)
  if (removedIndex === -1) return previous
  const nextPackets = previous.filter((_, index) => index !== removedIndex)
  renumberFrom(nextPackets, removedIndex, previous[0].rowNumber ?? 1)
  return nextPackets
}
