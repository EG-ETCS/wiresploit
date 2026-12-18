/**
 * Module: useAutoSave
 * Purpose: Saves each finished session to the folder chosen in Settings.
 *          Every few seconds it looks for sessions that ended after the
 *          folder was chosen and are not saved yet, and writes them.
 * Owner: Full Stack team
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { listStoredSessions } from '../api.js'
import {
  folderPermission, isFolderPickerSupported, loadFolder, saveSession, sessionsToAutoSave,
} from '../lib/saveFolder.js'

const CHECK_MS = 10000

/**
 * @returns {{lastSaved: string | null, saveError: string | null,
 *   checkNow: () => Promise<void>}}
 *   lastSaved: the folder name of the latest session saved by this hook.
 */
export function useAutoSave() {
  const [lastSaved, setLastSaved] = useState(null)
  const [saveError, setSaveError] = useState(null)
  const isBusy = useRef(false)

  const checkNow = useCallback(async () => {
    if (isBusy.current || !isFolderPickerSupported()) return
    isBusy.current = true
    try {
      const folder = await loadFolder()
      // Without permission the page cannot write; Settings shows a button for it.
      if (!folder || (await folderPermission(folder)) !== 'granted') return
      const pending = sessionsToAutoSave(await listStoredSessions())
      for (const session of pending) {
        const result = await saveSession(folder, session)
        setLastSaved(result.folderName)
      }
      setSaveError(null)
    } catch (error) {
      setSaveError(String(error?.message || error))
    } finally {
      isBusy.current = false
    }
  }, [])

  useEffect(() => {
    checkNow()
    const timer = setInterval(checkNow, CHECK_MS)
    return () => clearInterval(timer)
  }, [checkNow])

  return { lastSaved, saveError, checkNow }
}
