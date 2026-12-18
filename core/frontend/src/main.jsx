/**
 * Module: main
 * Purpose: Entry point: load the theme, publish lane colours as CSS
 *          variables, and mount the app.
 * Owner: Full Stack team
 */
import React, { useCallback, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './shared/theme/index.js'
import { applyTheme, readSavedTheme } from './shared/theme/theme.js'
import App from './App.jsx'

applyTheme(readSavedTheme())

// Colours are read while drawing, so the app starts afresh when the theme
// changes (the key). The theme is changed on the home page, where nothing is
// recording.
function Root() {
  const [mode, setMode] = useState(readSavedTheme)
  const toggleTheme = useCallback(() => {
    const next = mode === 'dark' ? 'light' : 'dark'
    applyTheme(next)
    setMode(next)
  }, [mode])
  return <App key={mode} theme={{ mode, toggle: toggleTheme }} />
}

createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>,
)
