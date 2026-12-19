/**
 * Module: main
 * Purpose: Entry point: load the theme, publish lane colours as CSS
 *          variables, and mount the app.
 * Owner: Full Stack team
 */
import React, { useCallback, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './shared/theme/index.js'
import { applyTheme, readSavedTheme, saveTheme } from './shared/theme/theme.js'
import App from './App.jsx'

applyTheme(readSavedTheme())

// Views read lane colours while drawing and list theme.mode as a dependency,
// so they redraw when the theme changes and the app keeps its state.
function Root() {
  const [mode, setMode] = useState(readSavedTheme)
  const toggleTheme = useCallback(() => {
    const next = mode === 'dark' ? 'light' : 'dark'
    applyTheme(next)
    saveTheme(next)
    setMode(next)
  }, [mode])
  return <App theme={{ mode, toggle: toggleTheme }} />
}

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>,
)
