/**
 * Module: AppContext
 * Purpose: Share capture state, the current session, the session tabs and navigation with every view, so a view
 *          needs no props from App and can be added through the registry.
 * Owner: Full Stack team
 */
import { createContext, useContext } from 'react'

const AppContext = createContext(null)

export const AppContextProvider = AppContext.Provider

/**
 * Read the shared app state from any component under App.
 * @returns {{
 *   capture: ReturnType<typeof import('../features/liveTimeline/hooks/useCapture.js').useCapture>,
 *   session: ReturnType<typeof import('../features/session/hooks/useSession.js').useSession>,
 *   sessionTabs: ReturnType<typeof import('../features/session/hooks/useSessionTabs.js').useSessionTabs>,
 *   setIsLiveScrolledUp: (isScrolledUp: boolean) => void,
 *   theme: { mode: 'dark' | 'light', toggle: () => void },
 *   autoSave: { lastSaved: string | null, saveError: string | null, checkNow: () => Promise<void> },
 *   navigation: { activeViewId: string, showView: (viewId: string) => void,
 *                 showPacket: (packetId: string) => void,
 *                 route: {name: string, dutId: string|null},
 *                 go: (route: {name: string, dutId?: string|null}) => void,
 *                 back: () => void, showStart: () => void }
 * }}
 * @throws {Error} If used outside AppContextProvider.
 */
export function useAppContext() {
  const appState = useContext(AppContext)
  if (!appState) throw new Error('useAppContext must be used inside AppContextProvider')
  return appState
}
