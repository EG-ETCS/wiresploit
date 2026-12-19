/**
 * Module: theme
 * Purpose: Dark or light: which one is on, saving the choice in the browser,
 *          and applying it to the page (CSS tokens, lane colours).
 * Owner: Full Stack team
 */
import { applyLaneColorTokens, setLaneTheme } from './lanes.js'

const STORAGE_KEY = 'wiresploit.theme'

/**
 * Choose the theme to start with.
 * @param {string | null} saved The analyst's saved choice, if any.
 * @param {boolean} prefersDark Whether the system asks for a dark colour scheme.
 * @returns {'dark' | 'light'} The saved choice when valid, else the system setting.
 */
export function initialTheme(saved, prefersDark) {
  if (saved === 'dark' || saved === 'light') return saved
  return prefersDark ? 'dark' : 'light'
}

/** @returns {'dark' | 'light'} The saved theme; on a first visit, the system setting. */
export function readSavedTheme() {
  let saved = null
  let prefersDark = false
  try {
    saved = window.localStorage.getItem(STORAGE_KEY)
  } catch {
    // No saved choice; the system setting decides.
  }
  try {
    prefersDark = window.matchMedia('(prefers-color-scheme: dark)').matches
  } catch {
    // No system setting; light.
  }
  return initialTheme(saved, prefersDark)
}

/**
 * Switch the page to a theme (CSS tokens and lane colours). Does not save it.
 * @param {'dark' | 'light'} theme
 */
export function applyTheme(theme) {
  setLaneTheme(theme)
  document.documentElement.dataset.theme = theme
  applyLaneColorTokens()
}

/**
 * Remember the analyst's choice, so the system setting stops deciding.
 * @param {'dark' | 'light'} theme
 */
export function saveTheme(theme) {
  try {
    window.localStorage.setItem(STORAGE_KEY, theme)
  } catch {
    // Not saved; the theme still applies until the page reloads.
  }
}
