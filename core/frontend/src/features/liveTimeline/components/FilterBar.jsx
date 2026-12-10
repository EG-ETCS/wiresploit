/**
 * Module: FilterBar
 * Purpose: Search box, event-type filter chips, auto-scroll toggle and the
 *          live/search counters above the packet table.
 * Owner: Full Stack team
 */
import { LaneSwatch } from '../../../shared/components/LaneTag.jsx'

/**
 * @param {object} props
 * @param {string} props.searchTerm
 * @param {(term: string) => void} props.onSearchTermChange
 * @param {string[]} props.eventTypes Event types present in the current data.
 * @param {Set<string>} props.hiddenEventTypes Event types toggled off.
 * @param {(eventType: string) => void} props.onToggleEventType
 * @param {boolean} props.shouldAutoScroll
 * @param {(value: boolean) => void} props.onAutoScrollChange
 * @param {boolean} props.isSearchMode True while showing search results.
 * @param {boolean} props.isSearching True while a search request is running.
 * @param {number} props.matchCount Rows after filtering.
 * @param {boolean} props.isConnected Live stream connection state.
 * @param {'lanes' | 'packets'} props.viewMode Current timeline surface.
 * @param {(mode: 'lanes' | 'packets') => void} props.onViewModeChange
 * @param {boolean} props.searchTruncated The session exceeds the search scan limit.
 */
export default function FilterBar({
  searchTerm,
  onSearchTermChange,
  eventTypes,
  hiddenEventTypes,
  onToggleEventType,
  shouldAutoScroll,
  onAutoScrollChange,
  isSearchMode,
  isSearching,
  matchCount,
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
          placeholder="Search all event fields"
          aria-label="Search all event fields"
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

      {eventTypes.map((eventType) => {
        const isOn = !hiddenEventTypes.has(eventType)
        return (
          <button
            key={eventType}
            className={'chip' + (isOn ? ' is-on' : '')}
            onClick={() => onToggleEventType(eventType)}
            aria-pressed={isOn}
          >
            <LaneSwatch name={eventType} />
            {eventType}
          </button>
        )
      })}

      <label className="checkbox-label">
        <input
          type="checkbox"
          checked={shouldAutoScroll}
          onChange={(event) => onAutoScrollChange(event.target.checked)}
        />
        Auto-scroll
      </label>

      <span className="filterbar-count">
        {isSearchMode
          ? `${isSearching ? '…' : matchCount} ${matchLabel} in Elasticsearch${searchTruncated ? ' · first 100,000 events searched' : ''}`
          : `${matchCount.toLocaleString()} live`}
      </span>

      <span className={'stream-state' + (isConnected ? ' is-connected' : '')}>
        <span className="stream-dot" />
        {isConnected ? 'Stream connected' : 'Stream offline'}
      </span>
    </div>
  )
}

function SearchIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
      <circle cx="11" cy="11" r="7" />
      <path d="M21 21l-4.3-4.3" />
    </svg>
  )
}
