/**
 * Module: saveFolder
 * Purpose: The folder the analyst chose for saved sessions. The browser's
 *          folder picker gives a handle; it is kept in IndexedDB so the
 *          choice survives a reload. Each finished session is written there
 *          as a folder: session.json (details and DUT) and events.ndjson
 *          (one packet per line).
 * Owner: Full Stack team
 *
 * The browser never tells a page the full path of a folder, only its name.
 * Needs Chrome or Edge (the File System Access API). After a reload the
 * browser may ask again before it lets the page write; that needs a click
 * (see requestFolderAccess).
 */
import { readSessionPacketPage } from '../../liveTimeline/api.js'
import { stringifyEventJson } from '../../../shared/lib/eventJson.js'
import { sessionFolderName } from './sessionFolder.js'

const DB_NAME = 'wiresploit'
const STORE = 'settings'
const FOLDER_KEY = 'saveFolder'
const SAVED_IDS_KEY = 'wiresploit.savedSessionIds'
const SINCE_KEY = 'wiresploit.saveFolderSince'
const PAGE_SIZE = 5000

/** @returns {boolean} Whether this browser can pick and write a folder. */
export function isFolderPickerSupported() {
  return typeof window !== 'undefined' && 'showDirectoryPicker' in window && 'indexedDB' in window
}

function openDb() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1)
    request.onupgradeneeded = () => request.result.createObjectStore(STORE)
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
  })
}

async function dbRun(mode, run) {
  const db = await openDb()
  try {
    return await new Promise((resolve, reject) => {
      const request = run(db.transaction(STORE, mode).objectStore(STORE))
      request.onsuccess = () => resolve(request.result)
      request.onerror = () => reject(request.error)
    })
  } finally {
    db.close()
  }
}

/** @returns {Promise<FileSystemDirectoryHandle | null>} The chosen folder, or null. */
export async function loadFolder() {
  if (!isFolderPickerSupported()) return null
  try {
    return (await dbRun('readonly', (store) => store.get(FOLDER_KEY))) ?? null
  } catch {
    return null
  }
}

/**
 * Let the analyst pick a folder and remember it. Sessions that finish from
 * now on are saved there. Call it from a click.
 * @returns {Promise<FileSystemDirectoryHandle | null>} null if they cancelled.
 */
export async function chooseFolder() {
  let handle
  try {
    handle = await window.showDirectoryPicker({ id: 'wiresploit-sessions', mode: 'readwrite' })
  } catch (error) {
    if (error?.name === 'AbortError') return null
    throw error
  }
  await dbRun('readwrite', (store) => store.put(handle, FOLDER_KEY))
  writeLocal(SINCE_KEY, new Date().toISOString())
  return handle
}

/** Forget the folder: nothing is saved to it any more (its files stay). */
export async function clearFolder() {
  await dbRun('readwrite', (store) => store.delete(FOLDER_KEY))
}

/**
 * @param {FileSystemDirectoryHandle} handle
 * @returns {Promise<'granted'|'prompt'|'denied'>} Whether the page may write there now.
 */
export async function folderPermission(handle) {
  try {
    return await handle.queryPermission({ mode: 'readwrite' })
  } catch {
    return 'denied'
  }
}

/** Ask the browser to allow writing again. Call it from a click. */
export async function requestFolderAccess(handle) {
  try {
    return await handle.requestPermission({ mode: 'readwrite' })
  } catch {
    return 'denied'
  }
}

// --- Which sessions are already saved ---------------------------------------

function readLocal(key) {
  try {
    return window.localStorage.getItem(key)
  } catch {
    return null
  }
}

function writeLocal(key, value) {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    // Not remembered: a session may be saved again after a reload.
  }
}

/** @returns {Set<string>} IDs of the sessions already written to the folder. */
export function readSavedIds() {
  try {
    return new Set(JSON.parse(readLocal(SAVED_IDS_KEY) || '[]'))
  } catch {
    return new Set()
  }
}

function rememberSaved(sessionId) {
  const ids = readSavedIds()
  ids.add(sessionId)
  writeLocal(SAVED_IDS_KEY, JSON.stringify([...ids]))
}

/**
 * The finished sessions that should be saved by themselves: those that ended
 * after the folder was chosen and are not saved yet.
 * @param {object[]} storedSessions From the Backend's session list.
 * @returns {object[]}
 */
export function sessionsToAutoSave(storedSessions) {
  const since = Date.parse(readLocal(SINCE_KEY) || '')
  const saved = readSavedIds()
  return storedSessions.filter((session) => {
    if (saved.has(session.session_id)) return false
    const endedMs = Date.parse(String(session.ended_at || '').replace(/(\.\d{3})\d+/, '$1'))
    return Number.isNaN(since) ? false : endedMs >= since
  })
}

// --- Writing ----------------------------------------------------------------

async function writeFile(directory, name, parts) {
  const file = await directory.getFileHandle(name, { create: true })
  const writable = await file.createWritable()
  try {
    for (const part of parts) await writable.write(part)
  } finally {
    await writable.close()
  }
}

/**
 * Save one session as a folder inside the chosen folder.
 * @param {FileSystemDirectoryHandle} folder
 * @param {object} session A stored session from the Backend (with its DUT).
 * @returns {Promise<{folderName: string, packets: number}>}
 */
export async function saveSession(folder, session) {
  const folderName = sessionFolderName(session)
  const directory = await folder.getDirectoryHandle(folderName, { create: true })

  await writeFile(directory, 'session.json', [JSON.stringify(session, null, 2)])

  const file = await directory.getFileHandle('events.ndjson', { create: true })
  const writable = await file.createWritable()
  let packets = 0
  try {
    let cursor = null
    do {
      const page = await readSessionPacketPage(session.session_id, { after: cursor, size: PAGE_SIZE })
      // The row id is added by the page reader for the table; it is not stored data.
      const lines = page.packets.map(({ id, ...packet }) => stringifyEventJson(packet) + '\n')
      if (lines.length > 0) await writable.write(lines.join(''))
      packets += page.packets.length
      cursor = page.next
    } while (cursor)
  } finally {
    await writable.close()
  }
  rememberSaved(session.session_id)
  return { folderName, packets }
}
