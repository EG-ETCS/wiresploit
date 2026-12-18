/**
 * Module: HomeScreen
 * Purpose: The first page when the app opens. A menu on the left (Nodes,
 *          DUTs, Analysis Engines, Plugins; Settings and the dark/light
 *          switch at the bottom) stays in place while the rest of the page
 *          shows: the welcome buttons, the session setup (New session), the
 *          recorded sessions (Open session), or the menu page chosen. Every
 *          page but the welcome one has a back arrow to the welcome page.
 * Owner: Full Stack team
 */
import { useCallback, useEffect, useState } from 'react'
import { useAppContext } from '../../app/AppContext.jsx'
import { VIEW_IDS } from '../../app/viewRegistry.js'
import BrandMark from '../../shared/components/BrandMark.jsx'
import SessionSetupDialog from '../session/components/SessionSetupDialog.jsx'
import OpenSessionDialog from '../session/components/OpenSessionDialog.jsx'
import NodesSidebar from '../nodes/components/NodesSidebar.jsx'
import { listDuts, listStoredSessions } from '../session/api.js'
import {
  chooseFolder, clearFolder, folderPermission, isFolderPickerSupported, loadFolder, requestFolderAccess,
  saveSession, readSavedIds,
} from '../session/lib/saveFolder.js'
import AnalysisView from '../analysis/AnalysisView.jsx'
import { Icon } from './icons.jsx'
import './start.css'

const SECTION = {
  WELCOME: 'welcome',
  NEW_SESSION: 'new-session',
  OPEN_SESSION: 'open-session',
  NODES: 'nodes',
  DUTS: 'duts',
  ENGINES: 'engines',
  PLUGINS: 'plugins',
  SETTINGS: 'settings',
}

const MENU = [
  { id: SECTION.NODES, label: 'Nodes', icon: 'node' },
  { id: SECTION.DUTS, label: 'DUTs', icon: 'dut' },
  { id: SECTION.ENGINES, label: 'Analysis Engines', icon: 'engine' },
  { id: SECTION.PLUGINS, label: 'Plugins', icon: 'plugin' },
]

// The theme switch starts the app afresh (main.jsx); keep the page the
// analyst was on.
let rememberedSection = SECTION.WELCOME

/**
 * @param {object} props
 * @param {() => void} props.onEnter Leaves this page for the main page.
 */
export default function HomeScreen({ onEnter }) {
  const { session, sessionTabs, navigation, theme } = useAppContext()
  const [section, setSection] = useState(rememberedSection)
  const show = useCallback((next) => {
    rememberedSection = next
    setSection(next)
  }, [])
  const showWelcome = useCallback(() => show(SECTION.WELCOME), [show])

  // A session was created: go to the main page, on the Live timeline.
  const enterMain = useCallback(() => {
    sessionTabs.selectLive()
    navigation.showView(VIEW_IDS.TIMELINE)
    onEnter()
  }, [sessionTabs, navigation, onEnter])

  return (
    <div className="home">
      <aside className="home-menu" aria-label="Menu">
        <button type="button" className="home-logo" onClick={showWelcome} aria-label="Wiresploit home">
          <BrandMark />
        </button>

        <nav className="home-menu-list">
          {MENU.map((item) => (
            <MenuButton key={item.id} item={item} isActive={section === item.id} onClick={() => show(item.id)} />
          ))}
        </nav>

        <div className="home-menu-bottom">
          <button
            type="button"
            className={'home-theme-button' + (section === SECTION.SETTINGS ? ' is-active' : '')}
            onClick={() => show(SECTION.SETTINGS)}
            aria-label="Settings"
            title="Settings"
          >
            <Icon name="gear" />
          </button>
          <button
            type="button"
            className="home-theme-button"
            onClick={theme.toggle}
            aria-label={theme.mode === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            title={theme.mode === 'dark' ? 'Light mode' : 'Dark mode'}
          >
            <Icon name={theme.mode === 'dark' ? 'moon' : 'sun'} />
          </button>
        </div>
      </aside>

      <main className="home-main">
        {section !== SECTION.WELCOME && (
          <div className="home-topbar">
            <button type="button" className="btn btn-icon" onClick={showWelcome} aria-label="Back to the home page" title="Back">
              ←
            </button>
          </div>
        )}
        {section === SECTION.WELCOME && <Welcome onNew={() => show(SECTION.NEW_SESSION)} onOpen={() => show(SECTION.OPEN_SESSION)} />}
        {section === SECTION.NEW_SESSION && (
          <SessionSetupDialog isEmbedded session={session} onClose={showWelcome} onCreated={enterMain} />
        )}
        {section === SECTION.OPEN_SESSION && (
          <OpenSessionDialog isEmbedded onClose={showWelcome} onLoaded={onEnter} />
        )}
        {section === SECTION.NODES && <NodesSidebar asPage />}
        {section === SECTION.DUTS && <DutsPage />}
        {section === SECTION.ENGINES && <AnalysisView />}
        {section === SECTION.PLUGINS && <PluginsPage />}
        {section === SECTION.SETTINGS && <SettingsPage theme={theme} />}
      </main>
    </div>
  )
}

function MenuButton({ item, isActive, onClick }) {
  return (
    <button type="button" className={'home-menu-item' + (isActive ? ' is-active' : '')} onClick={onClick}
      aria-current={isActive ? 'page' : undefined}>
      <Icon name={item.icon} />
      <span>{item.label}</span>
    </button>
  )
}

function Welcome({ onNew, onOpen }) {
  return (
    <div className="home-welcome">
      <h1 className="home-title">Welcome to Wiresploit</h1>
      <p className="home-text">Start a new session, or open a recorded one.</p>
      <div className="home-actions">
        <button type="button" className="home-action" onClick={onNew}>
          <span className="home-action-icon"><Icon name="plus" size={30} /></span>
          New session
        </button>
        <button type="button" className="home-action" onClick={onOpen}>
          <span className="home-action-icon"><Icon name="folder" size={30} /></span>
          Open session
        </button>
      </div>
    </div>
  )
}

function PageFrame({ title, hint, children }) {
  return (
    <section className="home-page">
      <h2 className="home-page-title">{title}</h2>
      {hint && <p className="hint">{hint}</p>}
      {children}
    </section>
  )
}

/** The saved DUTs, newest first. A DUT is never edited (C-01). */
function DutsPage() {
  // Null while loading
  const [duts, setDuts] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    let isCurrent = true
    listDuts(100)
      .then((list) => isCurrent && setDuts(list))
      .catch((cause) => {
        if (!isCurrent) return
        setDuts([])
        setError(String(cause.message || cause))
      })
    return () => {
      isCurrent = false
    }
  }, [])

  return (
    <PageFrame title="DUTs" hint="Devices under test saved on this Core. A saved DUT is not edited; add a new one in New session.">
      {error && <div className="error-text" role="alert">Cannot load the DUTs: {error}</div>}
      {duts === null && <div className="empty-hint">Loading DUTs…</div>}
      {duts?.length === 0 && !error && <div className="empty-hint">No DUTs saved yet. They are saved with a session.</div>}
      {duts?.length > 0 && (
        <table className="data-table">
          <thead>
            <tr><th>Name</th><th>Model / board</th><th>Voltage</th><th>ID</th></tr>
          </thead>
          <tbody>
            {duts.map((dut) => (
              <tr key={dut.dut_id}>
                <td>{dut.name}</td>
                <td>{dut.model || '—'}</td>
                <td className="mono">{dut.voltage_v} V</td>
                <td className="mono">{dut.dut_id}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </PageFrame>
  )
}

function PluginsPage() {
  return (
    <PageFrame title="Plugins">
      <div className="empty-hint">No plugins installed yet.</div>
    </PageFrame>
  )
}

function SettingsPage({ theme }) {
  return (
    <PageFrame title="Settings">
      <div className="panel home-setting">
        <div>
          <h3 className="home-card-title">Appearance</h3>
          <p className="hint">Dark or light. The choice is kept in this browser.</p>
        </div>
        <div className="home-segment" role="group" aria-label="Appearance">
          {['dark', 'light'].map((mode) => (
            <button key={mode} type="button" className={'home-segment-button' + (theme.mode === mode ? ' is-on' : '')}
              aria-pressed={theme.mode === mode} onClick={() => theme.mode !== mode && theme.toggle()}>
              <Icon name={mode === 'dark' ? 'moon' : 'sun'} size={15} />
              {mode === 'dark' ? 'Dark' : 'Light'}
            </button>
          ))}
        </div>
      </div>
      <SaveFolderSetting />
    </PageFrame>
  )
}

/** Choose the folder each finished session is also saved in. */
function SaveFolderSetting() {
  const { autoSave } = useAppContext()
  const isSupported = isFolderPickerSupported()
  const [folder, setFolder] = useState(null)
  // 'granted' | 'prompt' | 'denied' | null (no folder)
  const [permission, setPermission] = useState(null)
  const [message, setMessage] = useState(null)
  const [isBusy, setIsBusy] = useState(false)

  const refreshFolder = useCallback(async () => {
    const handle = await loadFolder()
    setFolder(handle)
    setPermission(handle ? await folderPermission(handle) : null)
  }, [])
  useEffect(() => {
    refreshFolder()
  }, [refreshFolder, autoSave.lastSaved])

  const run = async (task) => {
    setIsBusy(true)
    setMessage(null)
    try {
      await task()
    } catch (error) {
      setMessage(String(error?.message || error))
    } finally {
      setIsBusy(false)
    }
  }

  const choose = () => run(async () => {
    const handle = await chooseFolder()
    if (handle) setMessage('Folder chosen. Sessions that finish from now on are saved there.')
    await refreshFolder()
  })
  const allowAccess = () => run(async () => {
    await requestFolderAccess(folder)
    await refreshFolder()
    autoSave.checkNow()
  })
  const forget = () => run(async () => {
    await clearFolder()
    await refreshFolder()
  })
  // Sessions recorded before the folder was chosen are not saved by themselves.
  const saveAllNow = () => run(async () => {
    const saved = readSavedIds()
    const stored = (await listStoredSessions()).filter((session) => !saved.has(session.session_id))
    for (const session of stored) await saveSession(folder, session)
    setMessage(stored.length === 0 ? 'Every session is already saved.' : `Saved ${stored.length} session(s).`)
  })

  return (
    <div className="panel home-setting-group">
      <h3 className="home-card-title">Session save folder</h3>
      <p className="hint">
        Each finished session is also saved in this folder, as its own folder with the session details and all its
        packets. The database keeps its copy too.
      </p>

      {!isSupported && (
        <p className="error-text" role="alert">This browser cannot choose a folder. Use Chrome or Edge.</p>
      )}

      {isSupported && (
        <>
          <div className="home-folder-row">
            <div className="home-folder-name">
              <span className="hint">Folder</span>
              <span className="mono">{folder ? folder.name : 'No folder chosen'}</span>
            </div>
            <button type="button" className="btn btn-primary" onClick={choose} disabled={isBusy}>
              {folder ? 'Change folder' : 'Choose folder'}
            </button>
            {folder && (
              <button type="button" className="btn" onClick={forget} disabled={isBusy}>Stop saving</button>
            )}
          </div>

          {folder && permission !== 'granted' && (
            <p className="hint" role="status">
              The browser needs your permission to write to this folder again.{' '}
              <button type="button" className="btn" onClick={allowAccess} disabled={isBusy}>Allow access</button>
            </p>
          )}
          {folder && permission === 'granted' && (
            <p className="hint" role="status">
              Ready. Sessions are saved when they finish, while Wiresploit is open in this browser.{' '}
              <button type="button" className="btn" onClick={saveAllNow} disabled={isBusy}>
                Save earlier sessions now
              </button>
            </p>
          )}
          {autoSave.lastSaved && <p className="hint">Last saved: <span className="mono">{autoSave.lastSaved}</span></p>}
          {(message || autoSave.saveError) && (
            <p className={autoSave.saveError && !message ? 'error-text' : 'hint'} role="status">
              {message || `Could not save: ${autoSave.saveError}`}
            </p>
          )}
        </>
      )}
    </div>
  )
}
