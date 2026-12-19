/**
 * Module: UnpairDialog
 * Purpose: Asks before a paired Node is unpaired, then calls Core. A failure
 *          is shown in the dialog and the Node stays paired.
 * Owner: Full Stack team
 */
import { useEffect, useState } from 'react'

/**
 * @param {object} props
 * @param {string} props.name The Node's name.
 * @param {() => Promise<unknown>} props.onConfirm Unpairs the Node.
 * @param {() => void} props.onClose
 */
export default function UnpairDialog({ name, onConfirm, onClose }) {
  const [isWorking, setIsWorking] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    const onEscape = (event) => event.key === 'Escape' && !isWorking && onClose()
    window.addEventListener('keydown', onEscape)
    return () => window.removeEventListener('keydown', onEscape)
  }, [isWorking, onClose])

  const confirm = async () => {
    setIsWorking(true)
    setError(null)
    try {
      await onConfirm()
      onClose()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause))
      setIsWorking(false)
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && !isWorking && onClose()}>
      <div className="modal panel" role="dialog" aria-modal="true" aria-labelledby="unpair-title">
        <div className="modal-header">
          <h2 id="unpair-title" className="close-dialog-title">Unpair Node</h2>
        </div>
        <p>{`Unpair ${name}? It needs its pairing code to pair again.`}</p>
        {error && <div className="error-text" role="alert">{error}</div>}
        <div className="button-row modal-actions">
          <button type="button" className="btn" onClick={onClose} disabled={isWorking}>Cancel</button>
          <button type="button" className="btn btn-danger" onClick={confirm} disabled={isWorking}>
            {isWorking ? 'Unpairing…' : 'Unpair'}
          </button>
        </div>
      </div>
    </div>
  )
}
