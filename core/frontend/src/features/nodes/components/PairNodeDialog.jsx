/**
 * Module: PairNodeDialog
 * Purpose: Ask for the pairing code on a Node's sticker and pair that Node
 *          with this Core. Shows what Core answered when it refuses.
 * Owner: Full Stack team
 */
import { useEffect, useState } from 'react'
import NodeDialog from './NodeDialog.jsx'
import { isCompleteCode, normalizeCode, pairErrorText } from '../lib/pairingCode.js'

/**
 * @param {object} props
 * @param {{id: string, config: {name: string}}} props.node The not paired Node.
 * @param {(nodeId: string, code: string) => Promise<void>} props.onPair
 *   useNodes().pairNode: throws an Error with `status` when Core refuses.
 * @param {() => void} props.onClose
 */
export default function PairNodeDialog({ node, onPair, onClose }) {
  const [text, setText] = useState('')
  const [error, setError] = useState(null)
  const [isPairing, setIsPairing] = useState(false)
  const name = node.config.name || node.id
  const canPair = isCompleteCode(text) && !isPairing

  // This dialog can sit above the Node settings dialog: Esc closes only this one.
  useEffect(() => {
    const closeOnEscape = (event) => {
      if (event.key !== 'Escape') return
      event.stopPropagation()
      onClose()
    }
    window.addEventListener('keydown', closeOnEscape, true)
    return () => window.removeEventListener('keydown', closeOnEscape, true)
  }, [onClose])

  const submit = async (event) => {
    event.preventDefault()
    if (!canPair) return
    setIsPairing(true)
    setError(null)
    try {
      await onPair(node.id, normalizeCode(text))
      onClose()
    } catch (cause) {
      setError(pairErrorText(cause?.status))
      setIsPairing(false)
    }
  }

  return (
    <NodeDialog
      title={`Pair ${name}`}
      narrow
      onClose={onClose}
      footer={
        <>
          <button type="button" className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" form="pair-node-form" className="btn btn-primary" disabled={!canPair}>
            {isPairing ? 'Pairing…' : 'Pair'}
          </button>
        </>
      }
    >
      <form id="pair-node-form" className="pair-form" onSubmit={submit}>
        <label className="ns-label" htmlFor="pair-code">Pairing code</label>
        <input
          id="pair-code"
          className={'input mono' + (error ? ' is-invalid' : '')}
          type="text"
          autoComplete="off"
          autoCapitalize="characters"
          spellCheck={false}
          placeholder="XXXXX-XXXXX"
          aria-describedby={error ? 'pair-code-error' : 'pair-code-help'}
          aria-invalid={error ? 'true' : undefined}
          value={text}
          disabled={isPairing}
          onChange={(event) => { setText(event.target.value); setError(null) }}
        />
        {error
          ? <p className="pair-error" id="pair-code-error" role="alert">{error}</p>
          : <p className="hint" id="pair-code-help">On the sticker on the Node.</p>}
      </form>
    </NodeDialog>
  )
}
