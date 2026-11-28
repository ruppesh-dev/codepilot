import { useEffect, useRef } from 'react'
import { useTheme } from '@/hooks/useTheme'
import { monaco, resolveLanguage } from './monacoSetup'
import './CodeEditor.css'

// Backstops for paste paths that slip past the event guards (IME, browser extensions, OS-level drag, autofill).
// Real typing is slow: even key-repeat is ~30 characters/second, i.e. ~3 edits per 100 ms. Injected text arrives as
// hundreds of edits within a few ms (browsers deliver it character by character), or as one huge edit.
const LARGE_INSERT_CHARS = 150 // one edit inserting more than this cannot be typing
const BURST_WINDOW_MS = 100
const BURST_EDITS = 10 // this many inserting edits inside the window = injected text
const LOCK_MS = 300 // after a burst, keep reverting whatever is still arriving from it...
const INJECT_GAP_MS = 15 // ...as long as edits keep arriving faster than any human (key-repeat is ~33 ms apart)

const OPTIONS = {
  fontFamily: "ui-monospace, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace",
  fontSize: 13,
  lineHeight: 21,
  tabSize: 4,
  insertSpaces: true,
  detectIndentation: false,
  minimap: { enabled: false },
  scrollBeyondLastLine: false,
  automaticLayout: true,
  padding: { top: 12, bottom: 12 },
  renderLineHighlight: 'line',
  smoothScrolling: true,
  cursorSmoothCaretAnimation: 'on',
  bracketPairColorization: { enabled: true },
  guides: { indentation: true, bracketPairs: false },
  autoClosingBrackets: 'always',
  autoClosingQuotes: 'always',
  autoIndent: 'full',
  // Strict assessment: nothing that touches the clipboard, and no help beyond the metered AI assistant.
  quickSuggestions: false,
  suggestOnTriggerCharacters: false,
  acceptSuggestionOnEnter: 'off',
  tabCompletion: 'off',
  wordBasedSuggestions: 'off',
  parameterHints: { enabled: false },
  hover: { enabled: false },
  inlineSuggest: { enabled: false },
  links: false,
  contextmenu: false,
  dragAndDrop: false,
  dropIntoEditor: { enabled: false },
  pasteAs: { enabled: false },
  copyWithSyntaxHighlighting: false,
  emptySelectionClipboard: false,
}

/**
 * Monaco-based code editor (VS Code's editor engine) with clipboard fully locked down.
 *   value/onChange   controlled text
 *   language         any language name Monaco knows (python, java, go, rust, sql, ...) - falls back to plain text
 *   onViolation(type, meta)  called for every blocked copy / cut / paste / drop / context-menu attempt
 */
function CodeEditor({ value, onChange, language, filename, readOnly = false, onViolation, label = 'Code editor' }) {
  const hostRef = useRef(null)
  const editorRef = useRef(null)
  const { theme } = useTheme()
  const initial = useRef({ value, language, filename, readOnly, theme })
  const latest = useRef({ onChange, onViolation })

  useEffect(() => {
    latest.current = { onChange, onViolation }
  })

  // Create the editor once.
  useEffect(() => {
    const init = initial.current
    const host = hostRef.current
    const model = monaco.editor.createModel(init.value, resolveLanguage(init.language, init.filename))
    const editor = monaco.editor.create(host, {
      ...OPTIONS,
      model,
      theme: init.theme === 'dark' ? 'aca-dark' : 'aca-light',
      readOnly: init.readOnly,
      ariaLabel: label,
    })
    editorRef.current = editor
    const report = (type, meta = {}) => latest.current.onViolation?.(type, { where: 'editor', ...meta })

    // 1) DOM level, capture phase on the editor host: Monaco never sees these events.
    const cleanups = []
    const block = (evt, type) => {
      const handler = (e) => {
        e.preventDefault()
        e.stopPropagation()
        if (type) report(type)
      }
      host.addEventListener(evt, handler, true)
      cleanups.push(() => host.removeEventListener(evt, handler, true))
    }
    block('copy', 'COPY')
    block('cut', 'CUT')
    block('paste', 'PASTE')
    block('contextmenu', 'CONTEXT_MENU')
    block('dragstart', 'DRAG')
    block('drop', 'DRAG')
    block('dragover', null)

    // 2) Editor level: neutralise the clipboard key bindings (and F1) even if a DOM event slipped through.
    const { KeyMod, KeyCode } = monaco
    const trap = (keybinding, type) => editor.addCommand(keybinding, () => report(type))
    trap(KeyMod.CtrlCmd | KeyCode.KeyC, 'COPY')
    trap(KeyMod.CtrlCmd | KeyCode.KeyX, 'CUT')
    trap(KeyMod.CtrlCmd | KeyCode.KeyV, 'PASTE')
    trap(KeyMod.CtrlCmd | KeyCode.Insert, 'COPY')
    trap(KeyMod.Shift | KeyCode.Insert, 'PASTE')
    trap(KeyMod.Shift | KeyCode.Delete, 'CUT')
    trap(KeyCode.F1, 'SHORTCUT')

    // 3) Content changes: forward typing; revert (and report) anything that is paste-sized or paste-fast.
    let prevValue = model.getValue()
    let recent = [] // inserting edits inside the sliding window: { t, before, offset }
    let lock = { until: 0, base: '', offset: 0 }
    let reverting = false
    let lastEditT = 0
    const revert = (base, offset) => {
      reverting = true
      editor.executeEdits('guard', [{ range: model.getFullModelRange(), text: base }])
      editor.pushUndoStop()
      editor.setPosition(model.getPositionAt(Math.min(offset, base.length)))
      reverting = false
      prevValue = base
      latest.current.onChange?.(base)
    }
    const sub = model.onDidChangeContent((e) => {
      if (e.isFlush) {
        // programmatic replace from the parent (Apply to editor, language switch, bug injection): trusted
        prevValue = model.getValue()
        recent = []
        return
      }
      if (reverting) return
      const now = performance.now()
      const inserted = e.changes.reduce((n, c) => n + c.text.length, 0)
      const offset = e.changes[0]?.rangeOffset ?? 0
      if (inserted > 0 && !e.isUndoing && !e.isRedoing) {
        const gap = now - lastEditT
        lastEditT = now
        if (now < lock.until) {
          if (gap < INJECT_GAP_MS) {
            lock.until = now + LOCK_MS // still the injected stream: keep reverting it
            revert(lock.base, lock.offset)
            return
          }
          lock.until = 0 // human-speed typing ends the lockout immediately
        }
        recent = [...recent.filter((r) => now - r.t <= BURST_WINDOW_MS), { t: now, before: prevValue, offset }]
        if (recent.length >= BURST_EDITS) {
          lock = { until: now + LOCK_MS, base: recent[0].before, offset: recent[0].offset }
          report('PASTE', { chars: model.getValue().length - lock.base.length, via: 'speed-check' })
          recent = []
          revert(lock.base, lock.offset)
          return
        }
        if (e.changes.length === 1 && inserted > LARGE_INSERT_CHARS) {
          report('PASTE', { chars: inserted, via: 'size-check' })
          revert(prevValue, offset)
          return
        }
      }
      prevValue = model.getValue()
      latest.current.onChange?.(prevValue)
    })

    return () => {
      sub.dispose()
      cleanups.forEach((fn) => fn())
      editor.dispose()
      model.dispose()
      editorRef.current = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- created once; later changes are applied by the effects below
  }, [])

  // Parent-driven value changes (not typing).
  useEffect(() => {
    const model = editorRef.current?.getModel()
    if (model && model.getValue() !== value) model.setValue(value)
  }, [value])

  useEffect(() => {
    const model = editorRef.current?.getModel()
    if (model) monaco.editor.setModelLanguage(model, resolveLanguage(language, filename))
  }, [language, filename])

  useEffect(() => {
    monaco.editor.setTheme(theme === 'dark' ? 'aca-dark' : 'aca-light')
  }, [theme])

  useEffect(() => {
    editorRef.current?.updateOptions({ readOnly })
  }, [readOnly])

  return (
    <div className="code-editor">
      <div ref={hostRef} className="code-editor__host" />
    </div>
  )
}

export default CodeEditor
