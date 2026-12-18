/**
 * Module: icons
 * Purpose: The small line icons of the home page menu.
 * Owner: Full Stack team
 */
const PATHS = {
  node: <><rect x="4" y="5" width="16" height="10" rx="2" /><path d="M8 19h8M12 15v4" /></>,
  dut: <><rect x="5" y="4" width="14" height="16" rx="2" /><path d="M9 9h6M9 13h6M2 8h3M2 12h3M2 16h3M19 8h3M19 12h3M19 16h3" /></>,
  engine: <path d="M4 19V9M10 19V5M16 19v-7M22 19H2" />,
  plugin: <path d="M9 3v4M15 3v4M6 7h12v5a6 6 0 0 1-12 0V7zM12 18v3" />,
  gear: <><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" /></>,
  moon: <path d="M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z" />,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></>,
  plus: <path d="M12 5v14M5 12h14" />,
  folder: <path d="M3 6h6l2 2h10v11H3z" />,
}

/**
 * @param {object} props
 * @param {keyof typeof PATHS} props.name
 * @param {number} [props.size=18]
 */
export function Icon({ name, size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="home-icon">
      {PATHS[name]}
    </svg>
  )
}
