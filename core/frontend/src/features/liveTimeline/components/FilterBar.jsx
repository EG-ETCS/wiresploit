/**
 * Module: FilterBar
 * Purpose: Search box, event-type filter chips, auto-scroll toggle and the
 *          live/search counters above the packet table. The chips are also
 *          used above a stored session (EventTypeChips).
 * Owner: Full Stack team
 */
import { formatEventType } from '../lib/eventTypes.js'
import { EventTypeSwatch } from './EventTypeTag.jsx'

/**
 * @param {object} props
 * @param {string} props.searchTerm
 * @param {(term: string) => void} props.onSearchTermChange
 * @param {string[]} props.eventTypes The session's event types (one chip each).
 * @param {Map<string, number>} [props.eventTypeCounts] Stored events of each type.
 * @param {Set<string>} props.hiddenEventTypes Event types toggled off.
 * @param {(eventType: string) => void} props.onToggleEventType
 * @param {boolean} props.shouldAutoScroll
 * @param {(value: boolean) => void} props.onAutoScrollChange
 * @param {boolean} props.isSearchMode True while showing search results.
 * @param {boolean} props.isSearching True while a search request is running.
 * @param {number} props.matchCount Rows after filtering.
 * @param {string} [props.countText] Shown instead of the default counter.
 * @param {boolean} props.isConnected Live stream connection state.
 * @param {'lanes' | 'packets'} props.viewMode Current timeline surface.
 * @param {(mode: 'lanes' | 'packets') => void} props.onViewModeChange
 * @param {boolean} props.searchTruncated The result count exceeds the returned-match limit.
 */
export default function FilterBar({
  searchTerm,
  onSearchTermChange,
  eventTypes,
  eventTypeCounts,
  hiddenEventTypes,
  onToggleEventType,
  shouldAutoScroll,
  onAutoScrollChange,
  isSearchMode,
  isSearching,
  matchCount,
  countText,
  isConnected,
  viewMode,
  onViewModeChange,
  searchTruncated,
}) {
  const matchLabel = matchCount === 1 ? 'match' : 'matches'

  return (
    <div className="filterbar">
      <div className="search-box">
        <SearchIcon />
        <input
          value={searchTerm}
          onChange={(event) => onSearchTermChange(event.target.value)}
          placeholder="Search payload or use field:value..."
          aria-label="Search payload or use field:value..."
        />
        {searchTerm && (
          <button className="btn-icon btn" onClick={() => onSearchTermChange('')} aria-label="Clear search">
            ×
          </button>
        )}
      </div>

      <div className="timeline-view-switch" role="group" aria-label="Live timeline view">
        <button
          type="button"
          className={viewMode === 'lanes' ? 'is-selected' : ''}
          aria-pressed={viewMode === 'lanes'}
          onClick={() => onViewModeChange('lanes')}
        >
          Lanes
        </button>
        <button
          type="button"
          className={viewMode === 'packets' ? 'is-selected' : ''}
          aria-pressed={viewMode === 'packets'}
          onClick={() => onViewModeChange('packets')}
        >
          Packets
        </button>
      </div>

      <EventTypeChips
        eventTypes={eventTypes}
        counts={eventTypeCounts}
        hiddenEventTypes={hiddenEventTypes}
        onToggle={onToggleEventType}
      />

      <label className="checkbox-label">
        <input
          type="checkbox"
          checked={shouldAutoScroll}
          onChange={(event) => onAutoScrollChange(event.target.checked)}
        />
        Auto-scroll
      </label>

      <span className="filterbar-count">
        {countText ??
          (isSearchMode
            ? `${isSearching ? '…' : matchCount} ${matchLabel} in Elasticsearch${searchTruncated ? ' · first 100,000 matches shown' : ''}`
            : `${matchCount.toLocaleString()} live`)}
      </span>

      <span className={'stream-state' + (isConnected ? ' is-connected' : '')}>
        <span className="stream-dot" />
        {isConnected ? 'Stream connected' : 'Stream offline'}
      </span>
    </div>
  )
}

/**
 * One chip per event type the session has. Turning a chip off hides that
 * type; the filtering is done in Elasticsearch (C-18).
 * @param {object} props
 * @param {string[]} props.eventTypes
 * @param {Map<string, number>} [props.counts]
 * @param {Set<string>} props.hiddenEventTypes
 * @param {(eventType: string) => void} props.onToggle
 */
export function EventTypeChips({ eventTypes, counts, hiddenEventTypes, onToggle }) {
  return eventTypes.map((eventType) => {
    const isOn = !hiddenEventTypes.has(eventType)
    const count = counts?.get(eventType)
    return (
      <button
        key={eventType}
        type="button"
        className={'chip' + (isOn ? ' is-on' : '')}
        onClick={() => onToggle(eventType)}
        aria-pressed={isOn}
        title={
          (isOn ? 'Shown. Click to hide ' : 'Hidden. Click to show ') +
          formatEventType(eventType) +
          (Number.isInteger(count) ? ` (${count.toLocaleString()} stored)` : '')
        }
      >
        <EventTypeSwatch eventType={eventType} />
        {formatEventType(eventType)}
      </button>
    )
  })
}

function SearchIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <circle cx="11" cy="11" r="7" />
      <path d="M21 21l-4.3-4.3" />
    </svg>
  )
}
