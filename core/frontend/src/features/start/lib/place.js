/**
 * Module: place
 * Purpose: Remembers where the analyst was (the home page section, the DUT
 *          whose details are open, and whether the main page was open), so a
 *          page refresh or the dark/light switch brings back the same page.
 *          Kept in sessionStorage: a new tab or browser starts on the welcome
 *          page again. Pure functions over a storage object.
 * Owner: Full Stack team
 */

export const SECTION = {
  WELCOME: 'welcome',
  NEW_SESSION: 'new-session',
  SESSIONS: 'sessions',
  NODES: 'nodes',
  DUTS: 'duts',
  DUT_DETAILS: 'dut-details',
  ENGINES: 'engines',
  PLUGINS: 'plugins',
  SETTINGS: 'settings',
}

const KEY = 'wiresploit.home.place'
const SECTIONS = new Set(Object.values(SECTION))

function defaultStorage() {
  try {
    return window.sessionStorage
  } catch {
    return null
  }
}

/** @returns {{section: string, dut: object | null, isMain: boolean}} */
export function readPlace(storage = defaultStorage()) {
  const place = { section: SECTION.WELCOME, dut: null, isMain: false }
  try {
    const saved = JSON.parse(storage?.getItem(KEY) ?? 'null')
    if (!saved || typeof saved !== 'object') return place
    if (SECTIONS.has(saved.section)) place.section = saved.section
    if (saved.dut && typeof saved.dut === 'object' && typeof saved.dut.dut_id === 'string') place.dut = saved.dut
    place.isMain = saved.isMain === true
  } catch {
    // Unreadable or blocked storage: start on the welcome page.
  }
  // DUT details need their DUT; the DUTs page is the nearest page without it.
  if (place.section === SECTION.DUT_DETAILS && !place.dut) place.section = SECTION.DUTS
  return place
}

/** Keeps the given parts; the rest stay as they were. */
export function writePlace(change, storage = defaultStorage()) {
  try {
    storage?.setItem(KEY, JSON.stringify({ ...readPlace(storage), ...change }))
  } catch {
    // Not saved; the page is remembered until the next reload only.
  }
}
