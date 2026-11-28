import { useEffect, useRef } from 'react'

// Elements where the user is legitimately typing: text selection and caret must keep working there.
const EDITABLE = 'input, textarea, .monaco-editor'

function isEditable(target) {
  const el = target instanceof Element ? target : target?.parentElement
  return !!el?.closest(EDITABLE)
}

/** Which keyboard shortcut (if any) is a clipboard / print / save / inspect attempt. Returns an integrity event type. */
function blockedShortcut(e) {
  const mod = e.ctrlKey || e.metaKey
  const k = (e.key || '').toLowerCase()
  if (mod && k === 'c') return 'COPY'
  if (mod && k === 'x') return 'CUT'
  if (mod && k === 'v') return 'PASTE'
  if (mod && k === 'insert') return 'COPY'
  if (e.shiftKey && k === 'insert') return 'PASTE'
  if (e.shiftKey && k === 'delete') return 'CUT'
  if (mod && k === 'p') return 'PRINT'
  if (mod && (k === 's' || k === 'u')) return 'SHORTCUT'
  if (k === 'f12' || (mod && e.shiftKey && ['i', 'j', 'c', 'k'].includes(k))) return 'SHORTCUT'
  if (mod && k === 'a' && !isEditable(e.target)) return 'SHORTCUT'
  return null
}

/**
 * Locks down the assessment page while `enabled`: no copy / cut / paste, no right-click menu, no drag and drop,
 * no text selection outside the editor and prompt box, no print / save / view-source / devtools shortcuts.
 * `onViolation(type, meta)` is called for every attempt (type = integrity event type).
 *
 * This is a deterrent plus an audit trail, not an unbreakable seal: a browser cannot stop screenshots, a second
 * device, or someone who disables JavaScript. Attempts are logged for the evaluator.
 */
export function useAssessmentGuard(enabled, onViolation) {
  const cb = useRef(onViolation)
  useEffect(() => {
    cb.current = onViolation
  })

  useEffect(() => {
    if (!enabled) return undefined
    const fire = (type, meta = {}) => cb.current?.(type, meta)
    const block = (type) => (e) => {
      e.preventDefault()
      e.stopPropagation()
      fire(type, { where: isEditable(e.target) ? 'input' : 'page' })
    }

    const onKeyDown = (e) => {
      const type = blockedShortcut(e)
      if (!type) return
      e.preventDefault()
      e.stopPropagation()
      fire(type, { key: e.key, where: isEditable(e.target) ? 'input' : 'page' })
    }
    const onKeyUp = (e) => {
      if (e.key !== 'PrintScreen') return
      // Cannot be prevented; wipe the clipboard (best effort) and record it.
      navigator.clipboard?.writeText('').catch(() => {})
      fire('SHORTCUT', { key: 'PrintScreen' })
    }
    const onSelectStart = (e) => {
      if (!isEditable(e.target)) e.preventDefault()
    }

    const handlers = [
      ['copy', block('COPY')],
      ['cut', block('CUT')],
      ['paste', block('PASTE')],
      ['contextmenu', block('CONTEXT_MENU')],
      ['dragstart', block('DRAG')],
      ['drop', block('DRAG')],
      ['dragover', (e) => e.preventDefault()],
      ['selectstart', onSelectStart],
      ['keydown', onKeyDown],
      ['keyup', onKeyUp],
    ]
    handlers.forEach(([evt, fn]) => document.addEventListener(evt, fn, true))
    const onBeforePrint = () => fire('PRINT', {})
    window.addEventListener('beforeprint', onBeforePrint)

    // Heuristic: a docked inspector shrinks the viewport relative to the window. Reported once per opening.
    let inspectorOpen = false
    const timer = setInterval(() => {
      const open = window.outerWidth - window.innerWidth > 200 || window.outerHeight - window.innerHeight > 200
      if (open && !inspectorOpen) fire('DEVTOOLS', { dw: window.outerWidth - window.innerWidth, dh: window.outerHeight - window.innerHeight })
      inspectorOpen = open
    }, 1500)

    return () => {
      handlers.forEach(([evt, fn]) => document.removeEventListener(evt, fn, true))
      window.removeEventListener('beforeprint', onBeforePrint)
      clearInterval(timer)
    }
  }, [enabled])
}
