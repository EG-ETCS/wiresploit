/**
 * Module: theme
 * Purpose: Dark or light: which one is on, saving the choice in the browser,
 *          and applying it to the page (CSS tokens, lane colours).
 * Owner: Full Stack team
 */
import { applyLaneColorTokens, setLaneTheme } from './lanes.js'

const STORAGE_KEY = 'wiresploit.theme'

/** @returns {'dark' | 'light'} The saved theme; dark when none is saved. */
export function readSavedTheme() {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === 'light' ? 'light' : 'dark'
  } catch {
    return 'dark'
  }
}

/**
 * Switch the page to a theme and remember it.
 * @param {'dark' | 'light'} theme
 */
export function applyTheme(theme) {
  setLaneTheme(theme)
  document.documentElement.dataset.theme = theme
  applyLaneColorTokens()
  try {
    window.localStorage.setItem(STORAGE_KEY, theme)
  } catch {
    // Not saved; the theme still applies until the page reloads.
  }
}
