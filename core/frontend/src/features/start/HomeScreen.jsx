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
import { Icon } from '../../shared/components/Icons.jsx'
import { useResizable } from '../../shared/hooks/useResizable.js'
import AddDutDialog from '../session/components/AddDutDialog.jsx'
import TileGrid from '../../shared/components/TileGrid.jsx'
import { formatRecorded, formatDuration, NO_VALUE } from '../session/lib/storedSessions.js'
import './start.css'

const SECTION = {
  WELCOME: 'welcome',
  NEW_SESSION: 'new-session',
  SESSIONS: 'sessions',
  DUT_DETAILS: 'dut-details',
  NODES: 'nodes',
  DUTS: 'duts',
  ENGINES: 'engines',
  PLUGINS: 'plugins',
  SETTINGS: 'settings',
}

const MENU = [
  { id: SECTION.SESSIONS, label: 'Sessions', icon: 'sessions' },
  { id: SECTION.NODES, label: 'Nodes', icon: 'node' },
  { id: SECTION.DUTS, label: 'DUTs', icon: 'dut' },
  { id: SECTION.ENGINES, label: 'Analysis Engines', icon: 'engine' },
  { id: SECTION.PLUGINS, label: 'Plugins', icon: 'plugin' },
]

// The theme switch starts the app afresh (main.jsx); keep the page the
// analyst was on.
let rememberedSection = SECTION.WELCOME

// The menu is dragged between icons only and a full menu; narrower than the
// compact width it shows icons and the logo mark only.
const MENU_MIN_PX = 64
const MENU_MAX_PX = 320
const MENU_DEFAULT_PX = 232
const MENU_COMPACT_BELOW_PX = 150

/**
 * @param {object} props
 * @param {() => void} props.onEnter Leaves this page for the main page.
 */
export default function HomeScreen({ onEnter }) {
  const { session, sessionTabs, navigation, theme } = useAppContext()
  const [section, setSection] = useState(rememberedSection)
  // The DUT whose details page is open.
  const [selectedDut, setSelectedDut] = useState(null)
  const menuWidth = useResizable({ axis: 'x', min: MENU_MIN_PX, max: MENU_MAX_PX, storageKey: 'wiresploit.home.menuWidth' })
  const isCompact = (menuWidth.size ?? MENU_DEFAULT_PX) < MENU_COMPACT_BELOW_PX
  const show = useCallback((next) => {
    rememberedSection = next
    setSection(next)
  }, [])
  const showWelcome = useCallback(() => show(SECTION.WELCOME), [show])
  // One step back: from a DUT's details to the DUTs, from anything else to the welcome page.
  const goBack = () => (section === SECTION.DUT_DETAILS ? show(SECTION.DUTS) : showWelcome())
  // A session was picked from a DUT's list: open it, then go to the main page.
  const openSession = useCallback((stored) => {
    sessionTabs.open(stored)
    navigation.showView(VIEW_IDS.TIMELINE)
    onEnter()
  }, [sessionTabs, navigation, onEnter])

  // A session was created: go to the main page, on the Live timeline.
  const enterMain = useCallback(() => {
    sessionTabs.selectLive()
    navigation.showView(VIEW_IDS.TIMELINE)
    onEnter()
  }, [sessionTabs, navigation, onEnter])

  return (
    <div className="home">
      <aside className={'home-menu' + (isCompact ? ' is-compact' : '')} aria-label="Menu" ref={menuWidth.targetRef}
        style={menuWidth.size === null ? undefined : { width: `${menuWidth.size}px` }}>
        <button type="button" className="home-logo" onClick={showWelcome} aria-label="Wiresploit home">
          <BrandMark hasWordmark={!isCompact} />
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
      <div {...menuWidth.handleProps} aria-label="Resize menu" />

      <main className="home-main">
        {section !== SECTION.WELCOME && (
          <div className="home-topbar">
            <button type="button" className="btn btn-icon" onClick={goBack} aria-label="Back" title="Back">
              <Icon name="back" size={16} />
            </button>
          </div>
        )}
        {section === SECTION.WELCOME && <Welcome onNew={() => show(SECTION.NEW_SESSION)} onOpen={() => show(SECTION.SESSIONS)} />}
        {section === SECTION.NEW_SESSION && (
          <SessionSetupDialog isEmbedded session={session} onClose={showWelcome} onCreated={enterMain} />
        )}
        {section === SECTION.SESSIONS && (
          <OpenSessionDialog isEmbedded onClose={showWelcome} onLoaded={onEnter}
            onCreate={() => show(SECTION.NEW_SESSION)} />
        )}
        {section === SECTION.NODES && <NodesSidebar asPage />}
        {section === SECTION.DUTS && (
          <DutsPage onSelect={(dut) => { setSelectedDut(dut); show(SECTION.DUT_DETAILS) }} />
        )}
        {section === SECTION.DUT_DETAILS && selectedDut && <DutDetailsPage dut={selectedDut} onOpenSession={openSession} />}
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
      title={item.label} aria-current={isActive ? 'page' : undefined}>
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

/** A page beside the menu: the title at the top, the content centred in the rest (or at the top left). */
function PageFrame({ title, hint, action, isTopLeft = false, children }) {
  return (
    <section className="home-page">
      <header className="home-page-head">
        <div>
          <h2 className="home-page-title">{title}</h2>
          {hint && <p className="hint">{hint}</p>}
        </div>
        {action}
      </header>
      <div className={'home-page-body' + (isTopLeft ? ' is-top-left' : '')}>{children}</div>
    </section>
  )
}

/** The saved DUTs as cards, newest first. A DUT is never edited (C-01). */
function DutsPage({ onSelect }) {
  // Null while loading
  const [duts, setDuts] = useState(null)
  const [error, setError] = useState(null)
  const [isAdding, setIsAdding] = useState(false)
  // Changes after a DUT is added, to load the list again.
  const [reload, setReload] = useState(0)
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
  }, [reload])

  const addButton = (
    <button type="button" className="btn btn-primary page-action" onClick={() => setIsAdding(true)}>
      <Icon name="plus" size={15} />
      Add DUT
    </button>
  )
  return (
    <PageFrame title="DUTs" hint="Devices under test saved on this Core. Click a DUT to see more." action={addButton}>
      {isAdding && (
        <AddDutDialog onClose={() => setIsAdding(false)} onAdded={() => { setIsAdding(false); setReload((count) => count + 1) }} />
      )}
      {error && <div className="error-text" role="alert">Cannot load the DUTs: {error}</div>}
      {duts === null && <div className="empty-hint">Loading DUTs…</div>}
      {duts?.length === 0 && !error && <div className="empty-hint">No DUTs saved yet. They are saved with a session.</div>}
      {duts?.length > 0 && (
        <TileGrid count={duts.length}>
          {duts.map((dut) => (
            <button key={dut.dut_id} type="button" className="tile tile-dut" onClick={() => onSelect(dut)}>
              <span className="tile-title">{dut.name}</span>
              <dl className="tile-facts">
                <div><dt>Model / board</dt><dd>{dut.model || NO_VALUE}</dd></div>
                <div><dt>Voltage</dt><dd className="mono">{dut.voltage_v} V</dd></div>
                <div><dt>ID</dt><dd className="mono">{dut.dut_id}</dd></div>
              </dl>
              <span className="tile-more">See more <Icon name="chevron" size={13} /></span>
            </button>
          ))}
        </TileGrid>
      )}
    </PageFrame>
  )
}

/** One DUT's details and the sessions recorded with it; a click on a session loads it. */
function DutDetailsPage({ dut, onOpenSession }) {
  // Null while loading
  const [sessions, setSessions] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    let isCurrent = true
    listStoredSessions()
      .then((list) => isCurrent && setSessions(list.filter((stored) => stored.dut_id === dut.dut_id)))
      .catch((cause) => {
        if (!isCurrent) return
        setSessions([])
        setError(String(cause.message || cause))
      })
    return () => {
      isCurrent = false
    }
  }, [dut.dut_id])

  // The Backend keeps no description for a DUT yet: shown as a dash.
  const rows = [
    ['DUT name', dut.name],
    ['Model', dut.model || NO_VALUE],
    ['DUT ID', dut.dut_id],
    ['Operating voltages', `${dut.voltage_v} V`],
    ['Description', NO_VALUE],
    ['Notes', dut.notes || NO_VALUE],
  ]
  return (
    <PageFrame title={dut.name}>
      <div className="dut-layout">
        <div className="panel dut-details">
          <dl className="dut-details-rows">
            {rows.map(([label, value]) => (
              <div className="dut-details-row" key={label}>
                <dt>{label}</dt>
                <dd className={value === NO_VALUE ? 'faint' : label === 'DUT ID' ? 'mono' : undefined}>{value}</dd>
              </div>
            ))}
          </dl>
        </div>
        <aside className="panel dut-sessions-panel" aria-label="Sessions related to this DUT">
          <h3 className="home-card-title">Sessions related to this DUT</h3>
          {error && <span className="error-text" role="alert">Cannot load the sessions: {error}</span>}
          {sessions === null && <div className="empty-hint">Loading…</div>}
          {sessions?.length === 0 && !error && <div className="empty-hint">No sessions recorded with this DUT yet.</div>}
          {sessions?.length > 0 && (
            <ul className="dut-sessions">
              {sessions.map((stored) => (
                <li key={stored.session_id}>
                  <button type="button" className="link-button" onClick={() => onOpenSession(stored)}
                    title={`Load ${stored.name}`}>
                    {stored.name}
                  </button>
                  <div className="faint mono">{formatRecorded(stored)} · {formatDuration(stored)}</div>
                </li>
              ))}
            </ul>
          )}
        </aside>
      </div>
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
    <PageFrame title="Settings" isTopLeft>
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
