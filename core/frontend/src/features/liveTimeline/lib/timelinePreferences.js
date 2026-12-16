/**
 * Module: timelinePreferences
 * Purpose: Keep Live timeline filters and column choices in this browser.
 * Owner: Full Stack team
 */

const STORAGE_KEY = 'wiresploit.liveTimeline.preferences'

const DEFAULT_PREFERENCES = {
  viewMode: 'lanes',
  searchTerm: '',
  hiddenEventTypes: [],
  selectedPsfColumns: [],
  shouldAutoScroll: true,
}

/**
 * Read saved Live timeline preferences, falling back safely when storage is unavailable.
 * @returns {object}
 */
export function readTimelinePreferences() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
    if (!saved || typeof saved !== 'object') return { ...DEFAULT_PREFERENCES }
    return {
      viewMode: saved.viewMode === 'packets' ? 'packets' : 'lanes',
      searchTerm: typeof saved.searchTerm === 'string' ? saved.searchTerm : '',
      hiddenEventTypes: stringList(saved.hiddenEventTypes),
      selectedPsfColumns: stringList(saved.selectedPsfColumns),
      shouldAutoScroll: typeof saved.shouldAutoScroll === 'boolean' ? saved.shouldAutoScroll : true,
    }
  } catch {
    return { ...DEFAULT_PREFERENCES }
  }
}

/**
 * Save Live timeline preferences in this browser.
 * @param {object} preferences Preferences to save.
 */
export function writeTimelinePreferences(preferences) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(preferences))
  } catch {
    // Storage can be disabled or full; the view remains usable for this visit.
  }
}

function stringList(value) {
  return Array.isArray(value) ? value.filter((item) => typeof item === 'string') : []
}
