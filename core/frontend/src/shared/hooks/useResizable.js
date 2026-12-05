/**
 * Module: useResizable
 * Purpose: Drag-to-resize for one element along one axis, with a handle that
 *          also works from the keyboard. Used by the Nodes side panel and the
 *          Live timeline panes.
 * Owner: Full Stack team
 */
import { useCallback, useEffect, useRef, useState } from 'react'

const KEY_STEP_PX = 16

function readStoredSize(storageKey) {
  if (!storageKey) return null
  try {
    const value = Number(localStorage.getItem(storageKey))
    return Number.isFinite(value) && value > 0 ? value : null
  } catch {
    return null
  }
}

function writeStoredSize(storageKey, size) {
  if (!storageKey) return
  try {
    if (size === null) localStorage.removeItem(storageKey)
    else localStorage.setItem(storageKey, String(Math.round(size)))
  } catch {
    // Storage can be blocked; the size then lasts until the page reloads.
  }
}

/**
 * @param {object} options
 * @param {'x' | 'y'} options.axis x = width, y = height.
 * @param {number} options.min Smallest size in px.
 * @param {number | (() => number)} options.max Largest size in px (a function is read at drag time).
 * @param {boolean} [options.invert=false] True when the element sits after the handle
 *   (dragging up or left makes it bigger).
 * @param {string} [options.storageKey] localStorage key that keeps the size between visits.
 * @returns {{
 *   size: number | null, targetRef: import('react').RefObject<HTMLElement>, isDragging: boolean,
 *   handleProps: object, reset: () => void,
 * }} size is null until the user resizes; then give the element that many px.
 */
export function useResizable({ axis, min, max, invert = false, storageKey }) {
  const [size, setSize] = useState(() => readStoredSize(storageKey))
  const [isDragging, setIsDragging] = useState(false)
  const targetRef = useRef(null)
  const dragRef = useRef(null)

  const clamp = useCallback(
    (value) => {
      const upper = typeof max === 'function' ? max() : max
      return Math.min(Math.max(value, min), Math.max(min, upper))
    },
    [min, max],
  )

  const currentSize = () => {
    const rect = targetRef.current?.getBoundingClientRect()
    return rect ? (axis === 'x' ? rect.width : rect.height) : min
  }

  const commit = useCallback(
    (value) => {
      const next = clamp(value)
      setSize(next)
      writeStoredSize(storageKey, next)
    },
    [clamp, storageKey],
  )

  const onPointerDown = (event) => {
    if (event.button !== undefined && event.button !== 0) return
    event.preventDefault()
    event.currentTarget.setPointerCapture?.(event.pointerId)
    dragRef.current = { start: axis === 'x' ? event.clientX : event.clientY, startSize: currentSize() }
    setIsDragging(true)
  }

  const onPointerMove = (event) => {
    const drag = dragRef.current
    if (!drag) return
    const delta = (axis === 'x' ? event.clientX : event.clientY) - drag.start
    commit(drag.startSize + (invert ? -delta : delta))
  }

  const endDrag = () => {
    dragRef.current = null
    setIsDragging(false)
  }

  const onKeyDown = (event) => {
    const grow = axis === 'x' ? 'ArrowRight' : 'ArrowDown'
    const shrink = axis === 'x' ? 'ArrowLeft' : 'ArrowUp'
    if (event.key !== grow && event.key !== shrink) return
    event.preventDefault()
    const direction = (event.key === grow ? 1 : -1) * (invert ? -1 : 1)
    commit(currentSize() + direction * KEY_STEP_PX)
  }

  const reset = useCallback(() => {
    setSize(null)
    writeStoredSize(storageKey, null)
  }, [storageKey])

  // While dragging, stop text selection and keep the resize cursor everywhere.
  useEffect(() => {
    if (!isDragging) return undefined
    document.body.classList.add('is-resizing', `is-resizing-${axis}`)
    return () => document.body.classList.remove('is-resizing', `is-resizing-${axis}`)
  }, [isDragging, axis])

  const handleProps = {
    role: 'separator',
    tabIndex: 0,
    'aria-orientation': axis === 'x' ? 'vertical' : 'horizontal',
    'aria-label': 'Resize',
    className: `resize-handle resize-handle-${axis}` + (isDragging ? ' is-dragging' : ''),
    onPointerDown,
    onPointerMove,
    onPointerUp: endDrag,
    onPointerCancel: endDrag,
    onKeyDown,
    onDoubleClick: reset,
    title: 'Drag to resize, double-click to reset',
  }

  return { size, targetRef, isDragging, handleProps, reset }
}
