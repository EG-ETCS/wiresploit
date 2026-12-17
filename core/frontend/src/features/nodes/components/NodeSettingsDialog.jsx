/**
 * Module: NodeSettingsDialog
 * Purpose: One dialog for everything about a Node: the Node list on the left
 *          (Paired, Not paired) and the selected Node on the right with the
 *          Overview, Settings and Capture tabs. Save stores the role and the
 *          config of one Node in Core; the Node gets its capture part when a
 *          session starts (D-33, D-34, D-37).
 * Owner: Full Stack team
 *
 * Edits live in a draft per Node. The list reloads every 3 s, so a draft is
 * filled once, the first time its Node is selected, and never reset from the
 * props; only Save (from the saved Node Core returns) and Discard replace it.
 */
import { useEffect, useMemo, useRef, useState } from 'react'
import NodeDialog from './NodeDialog.jsx'
import CapabilitiesTab from './CapabilitiesTab.jsx'
import NodeSettingsTab from './NodeSettingsTab.jsx'
import CaptureChannels from './CaptureChannels.jsx'
import TabBar from '../../../shared/components/TabBar.jsx'
import { captureProblems, decoderCatalog, onboardLimits } from '../lib/captureConfig.js'
import { DESCRIPTION_MAX_CHARS, NODE_ROLES, NODE_STATUS, validateConfig } from '../lib/nodeConfig.js'
import {
  dirtyNodeIds, draftOf, draftsAfterSave, firstProblem, footerNote, groupNodes, isDirty, isPaired, listSummary, pickSelected, stateLabel, stateTone,
} from '../lib/nodeList.js'

const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'settings', label: 'Settings' },
  { id: 'capture', label: 'Capture' },
  { id: 'capabilities', label: 'Capabilities' },
]
const ROLE_LABELS = { [NODE_ROLES.CAPTURE]: 'Capture', [NODE_ROLES.SNAPSHOT]: 'Snapshot' }
const EMPTY_TEXT = "No Nodes have reported to this Core yet. Set CORE_URL and NODE_TOKEN in each Pi's node.conf."

const nameOf = (node) => node.config.name || node.id
// A Node that left the list is named from its draft.
const nameOfId = (id, nodes, drafts) => {
  const node = nodes.find((entry) => entry.id === id)
  return node ? nameOf(node) : drafts[id]?.config?.name || id
}

function NodeRow({ node, isSelected, onSelect }) {
  const isGone = node.status === NODE_STATUS.UNREACHABLE
  const tone = stateTone(node)
  return (
    <button
      type="button"
      className={'ns-row' + (isSelected ? ' is-selected' : '') + (isGone ? ' is-gone' : '') + (isPaired(node) ? '' : ' is-unpaired')}
      style={{ '--node-color': node.config.color }}
      aria-current={isSelected ? 'true' : undefined}
      onClick={() => onSelect(node.id)}
    >
      <span className="ns-row-bar" aria-hidden="true" />
      <span className="ns-row-name">{nameOf(node)}</span>
      <span className="ns-row-state">
        <span className={`ns-light is-${tone}`} aria-hidden="true" />
        {stateLabel(node)}
      </span>
    </button>
  )
}

function Facts({ node, withPairing }) {
  return (
    <dl className="ns-facts">
      {withPairing && <div><dt>Pairing</dt><dd>Automatic</dd></div>}
      <div><dt>Address</dt><dd className="mono">{node.address || node.port}</dd></div>
      <div><dt>Firmware</dt><dd className="mono">{node.firmware}</dd></div>
    </dl>
  )
}

/**
 * @param {object} props
 * @param {object[]} props.nodes UI nodes from useNodes().
 * @param {string | null} props.initialId The Node to open on; null for the first one.
 * @param {boolean} props.isScanning
 * @param {boolean} props.isSessionRunning True while any Node records; locks editing.
 * @param {() => void} props.onRescan
 * @param {(nodeId: string, draft: {role: string, config: object}) => Promise<object>} props.onSave
 *   useNodes().saveNode: resolves with the saved UI node, throws with Core's message.
 * @param {(nodeId: string) => void} props.onIdentify Show the Node's colour on its LED.
 * @param {(node: object) => void} props.onPair Open the pairing dialog for a not paired Node.
 * @param {(nodeId: string) => Promise<object>} props.onForget useNodes().forgetNode.
 * @param {{nodeId: string, text: string} | null} [props.identifyNote] Message about the last Identify; shown with its Node.
 * @param {() => void} props.onClose
 */
export default function NodeSettingsDialog({ nodes, initialId, isScanning, isSessionRunning = false, onRescan, onSave, onIdentify, onPair, onForget, identifyNote = null, onClose }) {
  const [selectedId, setSelectedId] = useState(() => pickSelected(nodes, initialId))
  const [drafts, setDrafts] = useState({})
  // What Save last stored per Node. A list poll started before the save can
  // carry the old values for up to 3 s; the draft is clean if it matches either.
  const [lastSaved, setLastSaved] = useState({})
  const [tabId, setTabId] = useState('overview')
  const [pendingSwitch, setPendingSwitch] = useState(null)
  const [saveError, setSaveError] = useState(null)
  const [isSaving, setIsSaving] = useState(false)
  // Forget: false, 'confirm' (asking) or 'working' (request sent).
  const [forgetStep, setForgetStep] = useState(false)
  const [forgetError, setForgetError] = useState(null)

  const pendingRef = useRef(null)

  // selectedId is the user's choice. While that Node is missing from the list
  // (Core restarting) another one shows, and the choice is kept for its return.
  const activeId = pickSelected(nodes, selectedId)
  const node = nodes.find((entry) => entry.id === activeId) ?? null

  // Fill a Node's draft the first time it is selected; never again from props.
  // lastSaved also gets the Node's values then, so a draft whose Node later
  // leaves the list can still be compared with something.
  useEffect(() => {
    if (!node || drafts[node.id]) return
    setDrafts((previous) => previous[node.id] ? previous : { ...previous, [node.id]: draftOf(node) })
    setLastSaved((previous) => previous[node.id] ? previous : { ...previous, [node.id]: draftOf(node) })
  }, [node, drafts])

  const draft = node ? (drafts[node.id] ?? draftOf(node)) : null
  const paired = node ? isPaired(node) : false
  const isLocked = isSessionRunning || node?.status === NODE_STATUS.RUNNING
  const errors = useMemo(() => (draft ? validateConfig(draft.config) : {}), [draft])
  const catalog = useMemo(() => decoderCatalog(node?.capabilities), [node?.capabilities])
  const problems = useMemo(() => (draft ? captureProblems(draft.config.capture, catalog) : []), [draft, catalog])
  const problem = firstProblem(errors, problems)
  const dirty = Boolean(node && paired && isDirty(node, draft) && (!lastSaved[node.id] || isDirty(lastSaved[node.id], draft)))
  const name = node ? nameOf(node) : ''
  const canSave = Boolean(node && paired && dirty && !problem && !isLocked && !isSaving)
  const { paired: pairedNodes, notPaired } = groupNodes(nodes)
  const dirtyIds = dirtyNodeIds(nodes, drafts, lastSaved)

  // The Nodes the unsaved bar speaks about: every dirty Node when closing,
  // only the selected one when switching to another Node.
  const barIds = pendingSwitch === 'close' ? dirtyIds : pendingSwitch && dirty ? [activeId] : []
  const barText = barIds.length === 1
    ? `${nameOfId(barIds[0], nodes, drafts)} has unsaved changes.`
    : `${barIds.length} Nodes have unsaved changes.`
  const isBarOpen = barIds.length > 0
  pendingRef.current = pendingSwitch

  // Drop a pending switch that no longer makes sense: its target left the
  // list, or nothing is unsaved any more.
  useEffect(() => {
    if (pendingSwitch && (!isBarOpen || (pendingSwitch !== 'close' && !nodes.some((entry) => entry.id === pendingSwitch)))) {
      setPendingSwitch(null)
    }
  }, [pendingSwitch, isBarOpen, nodes])

  // Focus the first usable button when the bar appears.
  const barRef = useRef(null)
  const wasBarOpen = useRef(false)
  useEffect(() => {
    if (isBarOpen && !wasBarOpen.current) barRef.current?.querySelector('button:not(:disabled)')?.focus()
    wasBarOpen.current = isBarOpen
  }, [isBarOpen])

  const updateDraft = (patch) => {
    setSaveError(null)
    setDrafts((previous) => {
      const current = previous[node.id] ?? draftOf(node)
      return { ...previous, [node.id]: { ...current, ...patch } }
    })
  }
  const updateConfig = (patch) => {
    setSaveError(null)
    setDrafts((previous) => {
      const current = previous[node.id] ?? draftOf(node)
      return { ...previous, [node.id]: { ...current, config: { ...current.config, ...patch } } }
    })
  }

  const go = (target) => {
    setPendingSwitch(null)
    setSaveError(null)
    setForgetStep(false)
    setForgetError(null)
    if (target === 'close') onClose()
    else setSelectedId(target)
  }
  // Leaving a Node with unsaved changes asks first (the bar above the footer).
  // Closing asks when any Node has edits, including one that left the list.
  const requestSwitch = (nodeId) => {
    if (nodeId === activeId) return
    if (dirty) setPendingSwitch(nodeId)
    else go(nodeId)
  }
  const requestClose = () => (dirtyIds.length > 0 ? setPendingSwitch('close') : go('close'))
  // While the bar is open, Esc and the backdrop act as "Keep editing".
  const onDialogClose = () => (pendingRef.current ? setPendingSwitch(null) : requestClose())

  /** Save the selected Node. Resolves true when Core stored it. */
  const save = async () => {
    if (!canSave) return false
    const nodeId = node.id
    setIsSaving(true)
    setSaveError(null)
    const sent = drafts[nodeId] ?? draft
    try {
      const saved = await onSave(nodeId, sent)
      // Edits typed while the save was in flight stay in the draft (unsaved).
      setDrafts((previous) => draftsAfterSave(previous, nodeId, sent, saved))
      setLastSaved((previous) => ({ ...previous, [nodeId]: draftOf(saved) }))
      return true
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : String(error))
      return false
    } finally {
      setIsSaving(false)
    }
  }
  // Saves the selected Node only; a Node that left the list is never saved.
  // Closing waits while another Node still has edits (the bar names it).
  const saveThenGo = async () => {
    const target = pendingSwitch
    if (!(await save())) return
    if (target === 'close' && dirtyIds.some((id) => id !== activeId)) return
    go(target)
  }
  /** Forget the selected Node. Its draft goes too: it is a different Node once it pairs again. */
  const forget = async () => {
    const nodeId = node.id
    setForgetStep('working')
    setForgetError(null)
    try {
      await onForget(nodeId)
      setDrafts((previous) => {
        const next = { ...previous }
        delete next[nodeId]
        return next
      })
      setLastSaved((previous) => {
        const next = { ...previous }
        delete next[nodeId]
        return next
      })
      setForgetStep(false)
    } catch (error) {
      setForgetError(error instanceof Error ? error.message : String(error))
      setForgetStep('confirm')
    }
  }
  const discardThenGo = () => {
    const target = pendingSwitch
    setDrafts((previous) => {
      const next = { ...previous }
      for (const id of barIds) {
        const listed = nodes.find((entry) => entry.id === id)
        if (listed) next[id] = draftOf(listed)
        else delete next[id]
      }
      return next
    })
    setLastSaved((previous) => {
      const next = { ...previous }
      for (const id of barIds) {
        const listed = nodes.find((entry) => entry.id === id)
        if (listed) next[id] = draftOf(listed)
        else delete next[id]
      }
      return next
    })
    go(target)
  }

  const note = node
    ? footerNote({ name, isPaired: paired, saveError, problem, isLocked, isDirty: dirty })
    : ''

  return (
    <NodeDialog
      title="Node settings"
      subtitle={listSummary(nodes)}
      onClose={onDialogClose}
      footer={
        <>
          <span className="modal-note">{note}</span>
          <button type="button" className="btn btn-ghost" onClick={requestClose}>Close</button>
          {node && paired && (
            <button type="button" className="btn btn-primary" onClick={save} disabled={!canSave}>
              {isSaving ? 'Saving…' : `Save ${name}`}
            </button>
          )}
        </>
      }
    >
      <div className="ns-body">
        <nav className="ns-list" aria-label="Nodes">
          <div className="ns-list-top">
            <button type="button" className="btn ns-rescan" onClick={onRescan} disabled={isScanning || isSessionRunning}>
              {isScanning ? 'Scanning…' : 'Rescan'}
            </button>
          </div>
          <h3 className="ns-group">Paired <span className="mono">{pairedNodes.length}</span></h3>
          {pairedNodes.map((entry) => (
            <NodeRow key={entry.id} node={entry} isSelected={entry.id === activeId} onSelect={requestSwitch} />
          ))}
          {notPaired.length > 0 && (
            <>
              <h3 className="ns-group">Not paired <span className="mono">{notPaired.length}</span></h3>
              {notPaired.map((entry) => (
                <NodeRow key={entry.id} node={entry} isSelected={entry.id === activeId} onSelect={requestSwitch} />
              ))}
            </>
          )}
        </nav>

        <section className="ns-detail" aria-label={node ? name : 'No Node selected'}>
          {!node && <p className="ns-empty">{EMPTY_TEXT}</p>}

          {node && (
            <>
              <header className="ns-head">
                <h3 className="ns-title">
                  <span className="ns-swatch" style={{ background: paired ? draft.config.color : 'var(--text-faint)' }} aria-hidden="true" />
                  {name}
                </h3>
                <div className="ns-head-line">
                  {paired
                    ? <span className="ns-chip is-paired">Paired</span>
                    : <span className="ns-chip is-unpaired">Not paired</span>}
                  <span>{stateLabel(node)}</span>
                </div>
              </header>

              {node.status === NODE_STATUS.UNREACHABLE && (
                <div className="ns-alert" role="alert">
                  <span className="ns-alert-icon" aria-hidden="true">!</span>
                  <h4>Core cannot reach {name}</h4>
                  <p>Check that the Pi is on, on the network, and that its agent is running.</p>
                  {node.statusNote && <p className="ns-alert-note">{node.statusNote}</p>}
                </div>
              )}

              {!paired && (
                <>
                  <p className="ns-text">
                    This Node is on the network but not paired with this Core, so it cannot get a role, settings,
                    a capture setup or a session until it is paired.
                  </p>
                  <Facts node={node} withPairing={false} />
                  <div className="node-actions">
                    <button type="button" className="btn" onClick={() => onIdentify(node.id)}>Identify</button>
                    <button type="button" className="btn btn-primary" onClick={() => onPair(node)}>Pair</button>
                  </div>
                  {identifyNote?.nodeId === node.id && <p className="hint" role="status">{identifyNote.text}</p>}
                </>
              )}

              {paired && (
                <>
                  <TabBar variant="secondary" tabs={TABS} activeId={tabId} onSelect={setTabId} />
                  {isLocked && <p className="hint" role="status">
                    A session is running. Node settings and configuration are locked until the session stops.
                  </p>}

                  {tabId === 'overview' && (
                    <div className="ns-pane">
                      <div className="ns-form">
                        <span className="ns-label" id="ns-role-label">Role</span>
                        <div className="segmented" role="group" aria-labelledby="ns-role-label">
                          {[NODE_ROLES.CAPTURE, NODE_ROLES.SNAPSHOT].map((role) => (
                            <button
                              key={role}
                              type="button"
                              className={draft.role === role ? 'is-active' : ''}
                              aria-pressed={draft.role === role}
                              disabled={isLocked}
                              onClick={() => updateDraft({ role: draft.role === role ? NODE_ROLES.NONE : role })}
                            >
                              {ROLE_LABELS[role]}
                            </button>
                          ))}
                        </div>
                        <label className="ns-label" htmlFor="ns-description">Description</label>
                        <div className="ns-description">
                          <input
                            id="ns-description"
                            className="input"
                            type="text"
                            maxLength={DESCRIPTION_MAX_CHARS}
                            disabled={isLocked}
                            placeholder="What this node does, e.g. taps the debug UART on header J4"
                            value={draft.config.description}
                            onChange={(event) => updateConfig({ description: event.target.value })}
                          />
                          <span className="hint mono">{draft.config.description.length}/{DESCRIPTION_MAX_CHARS}</span>
                        </div>
                      </div>
                      <Facts node={node} withPairing />
                    </div>
                  )}

                  {tabId === 'settings' && (
                    <NodeSettingsTab node={node} config={draft.config} errors={errors} onChange={updateConfig} disabled={isLocked} />
                  )}

                  {tabId === 'capture' && (
                    <div className="ns-pane">
                      <CaptureChannels key={node.id} capture={draft.config.capture} onChange={(capture) => updateConfig({ capture })} disabled={isLocked}
                        limits={onboardLimits(node.capabilities)} catalog={catalog} />
                    </div>
                  )}

                  {tabId === 'capabilities' && <CapabilitiesTab node={node} />}

                  <div className="ns-forget">
                    {forgetStep === false ? (
                      <button type="button" className="btn btn-danger" disabled={isLocked} onClick={() => setForgetStep('confirm')}>
                        Forget Node
                      </button>
                    ) : (
                      <div className="ns-forget-confirm" role="alertdialog" aria-label={`Forget ${name}`}>
                        <p>{`Forget ${name}? It goes back to Not paired and needs its sticker code to pair again.`}</p>
                        <div className="node-actions">
                          <button type="button" className="btn btn-danger" onClick={forget} disabled={forgetStep === 'working'}>
                            {forgetStep === 'working' ? 'Forgetting…' : 'Forget Node'}
                          </button>
                          <button type="button" className="btn btn-ghost" onClick={() => { setForgetStep(false); setForgetError(null) }}
                            disabled={forgetStep === 'working'}>
                            Cancel
                          </button>
                        </div>
                      </div>
                    )}
                    {forgetError && <p className="pair-error" role="alert">{forgetError}</p>}
                  </div>
                </>
              )}
            </>
          )}
        </section>
      </div>

      {isBarOpen && (
        <div className="ns-pending" role="alert" ref={barRef}>
          <span>{barText}</span>
          <button type="button" className="btn" onClick={saveThenGo} disabled={!canSave}>
            {isSaving ? 'Saving…' : 'Save'}
          </button>
          <button type="button" className="btn" onClick={discardThenGo} disabled={isSaving}>Discard</button>
          <button type="button" className="btn btn-ghost" onClick={() => setPendingSwitch(null)}>Keep editing</button>
        </div>
      )}
    </NodeDialog>
  )
}
