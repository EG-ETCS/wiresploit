/**
 * Module: Icons
 * Purpose: The small icons of the home page and the session list: line icons,
 *          and the back arrow from Font Awesome Free 7.3.1 (fontawesome.com,
 *          icons under CC BY 4.0).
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
  sessions: <><rect x="4" y="3" width="16" height="18" rx="2" /><path d="M8 8h8M8 12h8M8 16h5" /></>,
  open: <><path d="M14 4h6v6M20 4l-9 9" /><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></>,
  play: <path d="M7 4.5l12 7.5-12 7.5z" />,
  trash: <path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" />,
  export: <path d="M12 4v11M7 10l5 5 5-5M5 20h14" />,
  chevron: <path d="M9 5l7 7-7 7" />,
}

/** Solid icons (Font Awesome), drawn in a 640 x 640 box and filled. */
const SOLID = {
  back: <path d="M41.4 297.4C28.9 309.9 28.9 330.2 41.4 342.7L169.4 470.7C181.9 483.2 202.2 483.2 214.7 470.7C227.2 458.2 227.2 437.9 214.7 425.4L141.3 352L576 352C593.7 352 608 337.7 608 320C608 302.3 593.7 288 576 288L141.3 288L214.7 214.6C227.2 202.1 227.2 181.8 214.7 169.3C202.2 156.8 181.9 156.8 169.4 169.3L41.4 297.3z" />,
}

/**
 * @param {object} props
 * @param {keyof typeof PATHS | keyof typeof SOLID} props.name
 * @param {number} [props.size=18]
 */
export function Icon({ name, size = 18 }) {
  if (SOLID[name]) {
    return (
      <svg width={size} height={size} viewBox="0 0 640 640" fill="currentColor" aria-hidden="true" className="home-icon">
        {SOLID[name]}
      </svg>
    )
  }
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="home-icon">
      {PATHS[name]}
    </svg>
  )
}
